"""Policy engine: TOML → validated, immutable `Policy` (spec/02 §4.1). Matchers live in `matchers.py`."""

from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kernel import face_schemas as fs
from kernel.policy.matchers import glob_match, globs_overlap, is_valid_glob

TIER_ORDER = ("T0", "T1", "T2", "T3")

# DAT-055: these paths are excluded from the auto-merge lane even if the policy file omits them.
MANDATORY_EXCLUDED_PATHS = ("kernel/**", "helpers/macos/**", "**/*.sb", "shell/approval/**", "**/policy/**")


def tier_rank(tier: str) -> int:
    return TIER_ORDER.index(tier)


class PolicyError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class Policy:
    """Immutable view over a validated PolicyFile document (KER-031)."""

    doc: dict[str, Any]
    source: str
    warnings: tuple[str, ...] = field(default=())
    deny_all: bool = False

    @property
    def version(self) -> str:
        return self.doc["meta"]["version"]

    def domain_for(self, capability_id: str) -> dict[str, Any] | None:
        """The single domain whose globs match the id (overlaps are rejected at load), or None."""
        for d in self.doc["domain"]:
            if any(glob_match(g, capability_id) for g in d["capabilities"]):
                return d
        return None

    def tier_mode(self, tier: str) -> str:
        return self.doc["tiers"][tier]

    def rate_limit_for(self, capability_id: str) -> dict[str, int] | None:
        return self.doc.get("rate_limits", {}).get(capability_id)

    def approval_expiry_s(self, tier: str) -> int:
        a = self.doc["approval"]
        if tier == "T3":
            return int(a["expiry_hours_t3"]) * 3600
        return int(a["expiry_minutes_t2" if tier == "T2" else "expiry_minutes_t1"]) * 60

    def effective_doc(self) -> dict[str, Any]:
        return copy.deepcopy(self.doc)


def validate_policy_doc(doc: dict[str, Any], source: str = "<memory>") -> Policy:
    """Schema validation (DAT-052: unknown keys are errors) plus the KER-030 cross-checks."""
    try:
        fs.validate("policy", doc)
    except fs.SchemaValidationError as e:
        raise PolicyError([str(e)]) from e
    doc = copy.deepcopy(doc)
    errors: list[str] = []
    warnings: list[str] = []

    globs: list[tuple[str, str]] = []
    for d in doc["domain"]:
        for g in d["capabilities"]:
            if not is_valid_glob(g):
                errors.append(f"domain {d['name']}: glob {g!r} must be exact or end with '.*'")
            globs.append((d["name"], g))
    for i, (da, ga) in enumerate(globs):
        for db, gb in globs[i + 1 :]:
            if da != db and globs_overlap(ga, gb):
                errors.append(f"domains {da} and {db} overlap ({ga!r} vs {gb!r})")

    names = [d["name"] for d in doc["domain"]]
    if len(names) != len(set(names)):
        errors.append("duplicate domain names")

    routes = {r["name"] for r in doc["egress"].get("route", [])}
    if doc["egress"]["default_route"] not in routes:
        errors.append(f"egress.default_route {doc['egress']['default_route']!r} names no route")

    am = doc["autonomy"]["auto_merge"]
    missing = [p for p in MANDATORY_EXCLUDED_PATHS if p not in am["excluded_paths"]]
    if missing:
        warnings.append(f"auto_merge.excluded_paths missing mandatory {missing}; enforced anyway")
        am["excluded_paths"] = list(am["excluded_paths"]) + missing

    if not doc["senses"].get("denylist_apps"):
        warnings.append("senses.denylist_apps is empty")

    if errors:
        raise PolicyError(errors)
    return Policy(doc=doc, source=source, warnings=tuple(warnings))


def parse_policy_toml(text: str, source: str = "<memory>") -> Policy:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise PolicyError([f"TOML: {e}"]) from e
    return validate_policy_doc(doc, source)


def deny_all_policy() -> Policy:
    """Built-in safe-mode policy: every domain disabled, every tier denied (spec/02 §3.2 step 3)."""
    doc = {
        "meta": {"schema_version": 1, "version": "pol_00000000000000000000000000", "updated_at": fs.now_ts()},
        "approval": {
            "surface": "A",
            "expiry_minutes_t1": 10,
            "expiry_minutes_t2": 10,
            "expiry_hours_t3": 24,
            "touch_id_for_t3": False,
        },
        "tiers": {"T0": "deny", "T1": "deny", "T2": "deny", "T3": "deny"},
        "taint": {"confirm_t1_plus_when_external": True},
        "domain": [{"name": "none", "capabilities": ["none.*"], "enabled": False, "max_tier": "T0"}],
        "egress": {
            "default_route": "local",
            "personal_cloud_sources": [],
            "monthly_budget_usd": 0.0,
            "route": [{"name": "local", "kind": "local", "models": ["none"], "max_sensitivity": "public"}],
        },
        "senses": {
            "s0_context": False,
            "s1_screen_text": False,
            "s2_screenshot": False,
            "s3_mic": "off",
            "wake_word": "hey mary",
            "s1_min_pause_s": 3,
            "s1_throttle_s": 20,
            "raw_retention_days": 14,
            "denylist_apps": ["com.apple.keychainaccess"],
            "denylist_url_patterns": [],
            "call_apps_mute": [],
        },
        "autonomy": {
            "auto_merge": {
                "enabled": False,
                "min_prior_approvals": 5,
                "max_changed_lines": 40,
                "max_per_day": 3,
                "zones": [],
                "excluded_paths": list(MANDATORY_EXCLUDED_PATHS),
            }
        },
        "telegram": {
            "enabled": False,
            "allowed_user_id": 0,
            "allow_tiers": [],
            "send_personal": False,
        },
    }
    p = validate_policy_doc(doc, "<built-in deny-all>")
    return Policy(doc=p.doc, source=p.source, warnings=p.warnings, deny_all=True)


@dataclass(frozen=True)
class LoadResult:
    policy: Policy
    safe_mode: bool
    errors: tuple[str, ...]


def load_policy(policy_dir: Path) -> LoadResult:
    """`policy.toml` → newest valid `policy.history/*.toml` → built-in deny-all + safe mode."""
    errors: list[str] = []
    candidates = [policy_dir / "policy.toml"]
    hist = policy_dir / "policy.history"
    if hist.is_dir():
        candidates += sorted(hist.glob("pol_*.toml"), reverse=True)  # pol_ ULIDs sort by time
    for path in candidates:
        if not path.is_file():
            if path.name == "policy.toml":
                errors.append(f"{path}: missing")
            continue
        try:
            return LoadResult(parse_policy_toml(path.read_text(encoding="utf-8"), str(path)), False, tuple(errors))
        except PolicyError as e:
            errors.append(f"{path}: {e}")
    return LoadResult(deny_all_policy(), True, tuple(errors))
