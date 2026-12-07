"""Negative cases for the schema-level rules stated in spec/01 (DAT-0xx)."""

import copy
import json
import tomllib

import pytest
from jsonschema import Draft202012Validator
from spec_blocks import blocks_of

from kernel import face_schemas as fs

COMMON = "https://face.local/schema/common.json"


def example(name):
    return json.loads(blocks_of("example")[name].body)


def toml(name):
    return tomllib.loads(blocks_of("toml")[name].body)


def common_validator(defn):
    return Draft202012Validator({"$ref": f"{COMMON}#/$defs/{defn}"}, registry=fs.registry())


@pytest.mark.parametrize(
    ("defn", "good", "bad"),
    [
        ("Ulid", ["01JEXAMPXE000000000000000D", "7ZZZZZZZZZZZZZZZZZZZZZZZZZ"],
         ["01JEXAMPXE000000000000000", "01jexampxe000000000000000d", "01JEXAMPXI000000000000000D",
          "01JEXAMPXL000000000000000D", "01JEXAMPXO000000000000000D", "01JEXAMPXU000000000000000D"]),
        ("PrefixedId", ["so_01JEXAMPXE000000000000000D", "conv_01JEXAMPXE000000000000000B"],
         ["SO_01JEXAMPXE000000000000000D", "s_01JEXAMPXE000000000000000D", "toolong_01JEXAMPXE000000000000000D",
          "so-01JEXAMPXE000000000000000D"]),
        ("Ts", ["2026-12-03T13:00:00.000Z"],
         ["2026-12-03T13:00:00Z", "2026-12-03T13:00:00.000+00:00", "2026-12-03T13:00:00.0000Z",
          "2026-12-03 13:00:00.000Z"]),
        ("Sha256", ["0" * 64], ["0" * 63, "A" * 64]),
        ("Semver", ["1.2.0", "0.1.0-alpha.1"], ["1.2", "v1.2.0"]),
        ("CapabilityId", ["calendar.create_event"], ["calendar", "Calendar.create", "a." + "b" * 80]),
        ("CapTier", ["T0", "T1", "T2"], ["T3"]),
    ],
)  # fmt: skip
def test_common_patterns(defn, good, bad):
    v = common_validator(defn)
    for value in good:
        assert v.is_valid(value), value
    for value in bad:
        assert not v.is_valid(value), value


def test_context_item_requires_text_or_text_ref():
    v = common_validator("ContextItem")
    base = {"id": "c1", "trust": "user", "sensitivity": "personal", "source": {"kind": "user_input", "ref": "mic"},
            "ts": "2026-12-03T13:00:00.000Z"}  # fmt: skip
    assert not v.is_valid(base)
    assert v.is_valid({**base, "text": "hi"})
    assert v.is_valid({**base, "text_ref": "blob:1"})


def test_turn_output_talker_has_no_actions_and_doer_no_handoff():  # DAT-010..
    t = example("turn_output")
    assert fs.is_valid("turn_output", t)
    talker = {**t, "role": "talker"}
    assert not fs.is_valid("turn_output", talker)
    assert fs.is_valid("turn_output", {**talker, "actions": []})
    doer_handoff = {**t, "handoff": {"request": "do the thing"}}
    assert not fs.is_valid("turn_output", doer_handoff)
    assert fs.is_valid("turn_output", {**doer_handoff, "role": "talker", "actions": []})
    no_unc = {k: v for k, v in t.items() if k != "uncertainty"}
    assert not fs.is_valid("turn_output", no_unc)


def test_bus_envelope_variants_and_secret_events_excluded():
    evt = {"v": 1, "kind": "event", "id": "evt_01JEXAMPXE000000000000000D", "seq": 0,
           "ts": "2026-12-03T13:00:00.000Z", "topic": "conv.turn", "data": {}}  # fmt: skip
    assert fs.is_valid("event_envelope", evt)
    assert not fs.is_valid("event_envelope", {**evt, "sens": "secret"})
    assert not fs.is_valid("event_envelope", {**evt, "v": 2})
    cmd = {"v": 1, "kind": "command", "id": "cmd_01JEXAMPXE000000000000000D", "name": "sync", "data": {}}
    assert fs.is_valid("event_envelope", cmd)
    assert not fs.is_valid("event_envelope", {**cmd, "id": "evt_01JEXAMPXE000000000000000D"})
    ack = {"v": 1, "kind": "ack", "cmd": "cmd_01JEXAMPXE000000000000000D"}
    assert fs.is_valid("event_envelope", ack)


def test_manifest_rules():  # DAT-020, DAT-021, DAT-024
    m = toml("capability_manifest")
    assert fs.is_valid("capability_manifest", m)
    assert not fs.is_valid("capability_manifest", {**m, "risk": "T3"})
    assert not fs.is_valid("capability_manifest", {**m, "reversible": False})
    assert fs.is_valid("capability_manifest", {**m, "reversible": False, "risk": "T2"})
    assert not fs.is_valid("capability_manifest", {**m, "origin": "generated"})
    mcp = {**m, "origin": "mcp"}
    assert not fs.is_valid("capability_manifest", mcp)


def test_policy_invariants():  # DAT-054
    p = toml("policy")
    assert fs.is_valid("policy", p)

    def mutated(fn):
        q = copy.deepcopy(p)
        fn(q)
        return fs.is_valid("policy", q)

    assert not mutated(lambda q: q["telegram"].__setitem__("send_personal", True))
    assert not mutated(lambda q: q["taint"].__setitem__("confirm_t1_plus_when_external", False))
    assert not mutated(lambda q: q["autonomy"]["auto_merge"].__setitem__("zones", [0, 1]))
    assert not mutated(lambda q: q.__setitem__("unknown_section", {}))


def test_policy_t2_t3_never_auto():  # DAT-054
    p = toml("policy")
    for tier in ("T2", "T3"):
        q = copy.deepcopy(p)
        q["tiers"][tier] = "auto"
        assert not fs.is_valid("policy", q), tier
    q = copy.deepcopy(p)
    q["tiers"]["T1"] = "standing_order"
    assert fs.is_valid("policy", q)


def test_action_record_human_approval_needs_ref_by_channel():  # DAT-033
    a = example("action_record")
    assert fs.is_valid("action_record", a)
    a2 = copy.deepcopy(a)
    a2["approval"] = {"mode": "human"}
    assert not fs.is_valid("action_record", a2)


def test_memory_trait_requires_user_confirmation():  # DAT-081
    m = example("memory_frontmatter")
    assert fs.is_valid("memory_frontmatter", m)
    assert not fs.is_valid("memory_frontmatter", {**m, "trait_class": "personality"})


def test_validate_reports_paths():
    with pytest.raises(fs.SchemaValidationError) as ei:
        fs.validate("turn_output", {**example("turn_output"), "mood": "excited"})
    assert ei.value.name == "turn_output"
    assert any(e.startswith("/mood:") for e in ei.value.errors)
