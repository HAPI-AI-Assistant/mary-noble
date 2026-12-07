"""Generated pydantic models agree with the normative JSON Schemas on the spec examples."""

import json
import tomllib

import pytest
from pydantic import ValidationError
from spec_blocks import blocks_of

from kernel import face_schemas as fs
from kernel.face_schemas.models.common import ContextItem, Mood, Sensitivity
from kernel.face_schemas.models.turn_output import TurnOutput

INSTANCES = [(f"example:{n}", n, json.loads(b.body)) for n, b in blocks_of("example").items()] + [
    (f"toml:{n}", n, tomllib.loads(b.body)) for n, b in blocks_of("toml").items()
]


def test_every_object_schema_has_a_model_named_by_title():
    for name in fs.SCHEMA_NAMES:
        if name == "common":
            continue
        cls = fs.model_class(name)
        assert cls.__name__ == fs.load_schema(name)["title"]


@pytest.mark.parametrize(("label", "name", "instance"), INSTANCES, ids=[i[0] for i in INSTANCES])
def test_spec_instances_parse_and_round_trip(label, name, instance):
    model = fs.parse(name, instance)
    dumped = fs.dump(model)
    assert dumped == instance
    fs.validate(name, dumped)


def test_models_forbid_unknown_fields():
    data = json.loads(blocks_of("example")["turn_output"].body)
    data["confidence"] = 0.99
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        TurnOutput.model_validate(data)
    assert not fs.is_valid("turn_output", data)


def test_models_reject_unknown_enum_values():
    data = json.loads(blocks_of("example")["turn_output"].body)
    data["mood"] = "excited"
    with pytest.raises(ValidationError):
        TurnOutput.model_validate(data)
    assert [m.value for m in Mood] == ["neutral", "happy", "angry", "sad", "fear", "disgust", "love", "sleep"]
    assert [s.value for s in Sensitivity] == ["secret", "personal", "public"]


def test_parse_runs_schema_invariants_pydantic_cannot_express():
    data = json.loads(blocks_of("example")["turn_output"].body)
    data["role"] = "talker"  # talker turns must have no actions
    TurnOutput.model_validate(data)  # structurally fine for pydantic
    with pytest.raises(fs.SchemaValidationError, match="actions"):
        fs.parse("turn_output", data)


def test_context_item_model_pattern_constraints():
    item = {
        "id": "ctx1",
        "trust": "external",
        "sensitivity": "public",
        "source": {"kind": "web", "ref": "https://example.invalid/"},
        "ts": "2026-12-03T14:05:00.000Z",
        "text": "hello",
    }
    ContextItem.model_validate(item)
    with pytest.raises(ValidationError):
        ContextItem.model_validate({**item, "ts": "2026-12-03T14:05:00Z"})
