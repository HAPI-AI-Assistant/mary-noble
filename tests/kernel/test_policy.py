"""Policy loading pipeline (spec/02 §4.1, KER-030/031) and fallbacks."""

from __future__ import annotations

import tomllib

import pytest

from kernel.policy import MANDATORY_EXCLUDED_PATHS, PolicyError, load_policy, parse_policy_toml
from tests.kernel.helpers import SPEC_POLICY


def _mut(old: str, new: str) -> str:
    assert old in SPEC_POLICY
    return SPEC_POLICY.replace(old, new, 1)


def test_spec_example_policy_loads():
    p = parse_policy_toml(SPEC_POLICY)
    assert p.version == "pol_01M9C414H6K1GF6PB5SKNPPSM6"
    assert p.domain_for("calendar.create_event")["name"] == "calendar"
    assert p.domain_for("finance.pay")["enabled"] is False
    shell = p.domain_for("shell.hud")
    assert shell == {"name": "shell", "capabilities": ["shell.*"], "enabled": True, "max_tier": "T1"}
    assert p.approval_expiry_s("T1") == 600 and p.approval_expiry_s("T3") == 86400
    assert p.rate_limit_for("calendar.create_event") == {"max": 5, "per_s": 60}


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        ("touch_id_for_t3   = false", "touch_id_for_t3   = false\ntouch_id = true", "Additional properties"),
        ("send_personal   = false", "send_personal   = true", "send_personal"),
        ('capabilities = ["notes.*"]', 'capabilities = ["notes.*", "calendar.create_event"]', "overlap"),
        ('capabilities = ["notes.*"]', 'capabilities = ["no*tes"]', "glob"),
        ('default_route            = "local"', 'default_route            = "nowhere"', "names no route"),
        ('T2 = "ask"', 'T2 = "auto"', "T2"),
    ],
)
def test_invalid_policies_are_rejected(old, new, needle):
    with pytest.raises(PolicyError) as e:
        parse_policy_toml(_mut(old, new))
    assert needle in str(e.value)


def test_mandatory_auto_merge_exclusions_are_enforced_even_if_omitted():
    full = '["kernel/**", "helpers/macos/**", "**/*.sb", "shell/approval/**", "**/policy/**"]'
    text = _mut(f"excluded_paths       = {full}", "excluded_paths       = []")
    p = parse_policy_toml(text)
    assert set(MANDATORY_EXCLUDED_PATHS) <= set(p.doc["autonomy"]["auto_merge"]["excluded_paths"])
    assert any("mandatory" in w for w in p.warnings)


def test_empty_denylist_warns():
    doc = tomllib.loads(SPEC_POLICY)
    doc["senses"]["denylist_apps"] = []
    from kernel.policy import validate_policy_doc

    assert any("denylist_apps" in w for w in validate_policy_doc(doc).warnings)


def test_invalid_policy_falls_back_to_newest_valid_history(tmp_path):
    (tmp_path / "policy.history").mkdir()
    (tmp_path / "policy.toml").write_text("not = [valid")
    older = _mut("pol_01M9C414H6K1GF6PB5SKNPPSM6", "pol_01JEXAMPXE000000000000000A")
    (tmp_path / "policy.history" / "pol_01JEXAMPXE000000000000000A.toml").write_text(older)
    (tmp_path / "policy.history" / "pol_01M9C414H6K1GF6PB5SKNPPSM6.toml").write_text(SPEC_POLICY)
    (tmp_path / "policy.history" / "pol_01M9C414H6K1GF6PB5SKNPPSMZ.toml").write_text("broken")
    res = load_policy(tmp_path)
    assert not res.safe_mode
    assert res.policy.version == "pol_01M9C414H6K1GF6PB5SKNPPSM6"
    assert len(res.errors) == 2  # current file + newest (broken) history entry


def test_no_valid_policy_means_deny_all_and_safe_mode(tmp_path):
    (tmp_path / "policy.toml").write_text("[meta]\nschema_version = 1\n")
    res = load_policy(tmp_path)
    assert res.safe_mode and res.policy.deny_all
    assert all(not d["enabled"] for d in res.policy.doc["domain"])
    assert set(res.policy.doc["tiers"].values()) == {"deny"}


def test_policy_is_immutable_in_memory():
    p = parse_policy_toml(SPEC_POLICY)
    view = p.effective_doc()
    view["domain"][0]["enabled"] = False
    assert p.domain_for("calendar.create_event")["enabled"] is True
    with pytest.raises(AttributeError):
        p.doc = {}  # type: ignore[misc]
