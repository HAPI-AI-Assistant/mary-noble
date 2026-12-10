"""Capability registry: load + validate capability folders (spec/07 §3.1) and own probation state (spec/02 §4.4)."""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from kernel import face_schemas as fs

AREAS = ("builtin", "generated", "mcp")
DEFAULT_PROBATION_USES = 5  # DAT-025 default [ASSUMPTION in spec]


@dataclass
class Capability:
    manifest: dict[str, Any]
    root: Path
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    _input: Draft202012Validator = field(repr=False, default=None)  # type: ignore[assignment]
    _output: Draft202012Validator = field(repr=False, default=None)  # type: ignore[assignment]
    function: str = "run"

    def __post_init__(self) -> None:
        self._input = Draft202012Validator(self.input_schema)
        self._output = Draft202012Validator(self.output_schema)

    id = property(lambda self: self.manifest["id"])
    version = property(lambda self: self.manifest["version"])
    risk = property(lambda self: self.manifest["risk"])
    origin = property(lambda self: self.manifest["origin"])
    network = property(lambda self: list(self.manifest["network"]))
    supports_dry_run = property(lambda self: bool(self.manifest.get("supports_dry_run", False)))
    timeout_s = property(lambda self: float(self.manifest.get("timeout_s", 30)))
    output_trust = property(lambda self: self.manifest.get("output_trust", "own_memory"))
    output_sensitivity = property(lambda self: self.manifest.get("output_sensitivity", "personal"))
    entrypoint = property(lambda self: self.root / self.manifest.get("entrypoint", "run.py"))
    fs_write = property(lambda self: list(self.manifest.get("fs", {}).get("write", [])))
    fs_read = property(lambda self: list(self.manifest.get("fs", {}).get("read", [])))
    services = property(lambda self: list(self.manifest.get("services", [])))

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def input_errors(self, args: Any) -> list[str]:
        return [f"/{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in self._input.iter_errors(args)]

    def output_errors(self, output: Any) -> list[str]:
        return [f"/{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in self._output.iter_errors(output)]

    def redact(self, args: Any) -> Any:
        """DAT-032: argument paths marked `x-redact: true` in the input schema are stored as a hash prefix."""
        return _redact(self.input_schema, args)

    # --- probation (kernel-owned .state.json) --------------------------------------------------------------------

    @property
    def state_path(self) -> Path:
        return self.root / ".state.json"

    def state(self) -> dict[str, Any]:
        if self.origin != "generated":
            return {}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Missing or unreadable state for a generated capability fails safe: full probation.
            return {"uses_remaining": int(self.manifest.get("probation_uses", DEFAULT_PROBATION_USES))}

    @property
    def in_probation(self) -> bool:
        if self.origin != "generated" or self.function == "undo":
            return False
        st = self.state()
        return not st.get("graduated_at") and int(st.get("uses_remaining", 1)) > 0

    def record_execution(self, now: str) -> bool:
        """Decrement probation on an executed call. Returns True if this call graduated the capability."""
        if not self.in_probation:
            return False
        st = self.state()
        st["uses_remaining"] = max(0, int(st.get("uses_remaining", 1)) - 1)
        graduated = st["uses_remaining"] == 0
        if graduated:
            st["graduated_at"] = now
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)
        return graduated

    def undo_view(self) -> Capability | None:
        """`<id>.undo` (CAP-020): same folder, sandbox and tier; runs undo.py with the receipt data as its input."""
        if self.function != "run" or not self.manifest["reversible"] or not (self.root / "undo.py").is_file():
            return None
        manifest = {**self.manifest, "id": f"{self.id}.undo", "entrypoint": "undo.py", "supports_dry_run": False}
        return Capability(manifest, self.root, {"type": "object"}, {"type": "object"}, function="undo")

    def describe(self) -> dict[str, Any]:
        return {
            "manifest": self.manifest,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "probation": self.in_probation,
        }


def _redact(schema: Any, value: Any) -> Any:
    if not isinstance(schema, dict):
        return value
    if schema.get("x-redact") is True:
        digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]
        return f"[redacted:{digest}]"
    if isinstance(value, dict):
        props = schema.get("properties", {})
        return {k: _redact(props.get(k), v) for k, v in value.items()}
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return [_redact(schema["items"], v) for v in value]
    return value


class Registry:
    def __init__(self, caps: dict[str, Capability], errors: list[str]) -> None:
        self._caps = caps
        self.errors = errors

    def get(self, capability_id: str) -> Capability | None:
        return self._caps.get(capability_id)

    def all(self) -> list[Capability]:
        return [self._caps[k] for k in sorted(self._caps)]

    @classmethod
    def load(cls, root: Path) -> Registry:
        caps: dict[str, Capability] = {}
        errors: list[str] = []
        for area in AREAS:
            for folder in sorted((root / area).glob("*/")) if (root / area).is_dir() else []:
                if not (folder / "capability.toml").is_file():
                    continue
                try:
                    cap = load_capability(folder, area)
                except (OSError, ValueError, SchemaError, fs.SchemaValidationError) as e:
                    errors.append(f"{folder}: {e}")
                    continue
                if cap.id in caps:
                    errors.append(f"{folder}: duplicate capability id {cap.id}")
                    continue
                caps[cap.id] = cap
        return cls(caps, errors)


def load_capability(folder: Path, area: str) -> Capability:
    manifest = tomllib.loads((folder / "capability.toml").read_text(encoding="utf-8"))
    fs.validate("capability_manifest", manifest)
    if manifest["origin"] != area:
        raise ValueError(f"origin {manifest['origin']!r} does not match folder area {area!r}")
    schemas = {}
    for name in ("input", "output"):
        s = json.loads((folder / "schema" / f"{name}.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(s)
        schemas[name] = s
    entry = folder / manifest.get("entrypoint", "run.py")
    if not entry.is_file():
        raise ValueError(f"entrypoint {entry.name} missing")
    return Capability(manifest, folder.resolve(), schemas["input"], schemas["output"])
