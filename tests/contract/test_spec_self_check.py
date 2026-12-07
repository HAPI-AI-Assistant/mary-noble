"""spec/01 §16 (DAT-099): schemas, examples, TOML and DDL in the spec are mutually consistent."""

import json
import sqlite3
import tomllib

import check_spec
import pytest
from jsonschema import Draft202012Validator
from spec_blocks import blocks_of

EXPECTED_SCHEMAS = {
    "common", "event_envelope", "hello", "health", "turn_output", "capability_manifest",
    "call_request", "call_result", "receipt", "action_record", "standing_order", "policy",
    "approval_request", "approval_decision", "model_call_record", "activity_event", "doer_task",
    "suggestion", "memory_frontmatter", "workshop_proposal", "self_edit_record",
}  # fmt: skip


def test_every_schema_block_present_and_valid_2020_12():
    schemas = blocks_of("schema")
    assert set(schemas) == EXPECTED_SCHEMAS
    for name, block in schemas.items():
        doc = json.loads(block.body)
        assert doc["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert doc["$id"] == f"https://face.local/schema/{name}.json", name
        Draft202012Validator.check_schema(doc)


def test_examples_and_toml_validate_against_their_schemas():
    docs, reg = check_spec.load_schemas()
    assert set(blocks_of("example")) == {"turn_output", "action_record", "standing_order", "memory_frontmatter"}
    assert set(blocks_of("toml")) == {"policy", "capability_manifest"}
    assert check_spec.check_instances(docs, reg) == []


def test_check_instances_reports_an_invalid_example():
    docs, reg = check_spec.load_schemas()
    bad = tomllib.loads(blocks_of("toml")["policy"].body)
    bad["telegram"]["send_personal"] = True
    errs = list(Draft202012Validator(docs["policy"], registry=reg).iter_errors(bad))
    assert errs and any("send_personal" in "/".join(map(str, e.absolute_path)) for e in errs)


@pytest.mark.parametrize("db", ["audit", "timeline", "index"])
def test_ddl_executes(db):
    con = check_spec.connect(load_vec=(db == "index"))
    con.executescript(blocks_of("ddl")[db].body)
    assert con.execute("PRAGMA user_version").fetchone() == (1,)


def test_index_ddl_needs_sqlite_vec():
    con = check_spec.connect(load_vec=False)
    with pytest.raises(sqlite3.OperationalError, match="vec0"):
        con.executescript(blocks_of("ddl")["index"].body)


def test_audit_smoke_chain_append_only_and_views():
    con = check_spec.connect()
    con.executescript(blocks_of("ddl")["audit"].body)
    assert check_spec.audit_smoke(con) == []
    rows = con.execute("SELECT prev_hash, hash, record_json FROM audit_log ORDER BY seq").fetchall()
    prev = check_spec.ZERO_HASH
    for prev_hash, h, rec in rows:
        assert prev_hash == prev
        assert h == check_spec.chain_hash(prev, json.loads(rec))
        prev = h


def test_check_spec_main_exits_zero(capsys):
    assert check_spec.main() == 0
    assert "21 schemas, 0 errors" in capsys.readouterr().out
