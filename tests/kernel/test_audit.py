"""Hash-chained append-only audit (spec/01 §13.1, KER-050/051)."""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from kernel import face_schemas as fs
from kernel.audit import ZERO_HASH, AuditLog
from kernel.jcs import canonical


def _approval(i: int) -> dict:
    return {"approval_id": fs.new_id("apr"), "ts": fs.now_ts(), "subject": f"act_{'0' * 25}{i}"}


def test_chain_links_and_uses_jcs(tmp_path):
    log = AuditLog(tmp_path / "audit.db")
    rows = [log.append("approval_expired", _approval(i)) for i in range(3)]
    raw = list(
        sqlite3.connect(tmp_path / "audit.db").execute(
            "SELECT record_json, prev_hash, hash FROM audit_log ORDER BY seq"
        )
    )
    prev = ZERO_HASH
    for (rj, ph, h), row in zip(raw, rows, strict=True):
        assert ph == prev
        assert rj.encode() == canonical(row.record)
        assert h == hashlib.sha256(prev.encode() + rj.encode()).hexdigest()
        prev = h
    assert log.verify().ok and log.verify().rows == 3


def test_rows_are_append_only(tmp_path):
    log = AuditLog(tmp_path / "audit.db")
    log.append("approval_expired", _approval(1))
    con = sqlite3.connect(tmp_path / "audit.db")
    for stmt in ("UPDATE audit_log SET ts = ts", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(stmt)


@pytest.mark.parametrize("field", ["record_json", "prev_hash", "hash"])
def test_tampering_breaks_verify(tmp_path, field):
    log = AuditLog(tmp_path / "audit.db")
    for i in range(3):
        log.append("approval_expired", _approval(i))
    con = sqlite3.connect(tmp_path / "audit.db", isolation_level=None)
    con.execute("DROP TRIGGER audit_log_no_update")  # an attacker with file access, not the kernel
    if field == "record_json":
        rec = json.loads(con.execute("SELECT record_json FROM audit_log WHERE seq = 2").fetchone()[0])
        rec["subject"] = "act_" + "1" * 26
        con.execute("UPDATE audit_log SET record_json = ? WHERE seq = 2", (canonical(rec).decode(),))
    else:
        con.execute(f"UPDATE audit_log SET {field} = ? WHERE seq = 2", ("a" * 64,))
    res = log.verify()
    assert not res.ok and res.broken_at_seq in (2, 3)
    assert log.integrity_ok is False


def test_non_canonical_record_json_breaks_verify(tmp_path):
    log = AuditLog(tmp_path / "audit.db")
    log.append("approval_expired", _approval(1))
    con = sqlite3.connect(tmp_path / "audit.db", isolation_level=None)
    con.execute("DROP TRIGGER audit_log_no_update")
    rj = con.execute("SELECT record_json FROM audit_log WHERE seq = 1").fetchone()[0]
    pretty = json.dumps(json.loads(rj), indent=1)
    h = hashlib.sha256(ZERO_HASH.encode() + pretty.encode()).hexdigest()
    con.execute("UPDATE audit_log SET record_json = ?, hash = ? WHERE seq = 1", (pretty, h))
    assert log.verify().reason == "record_json is not in canonical form"


def test_schema_invalid_record_is_kept_as_system_record(tmp_path):
    log = AuditLog(tmp_path / "audit.db")
    row = log.append("action", {"id": "act_bad"})
    assert row.kind == "system"
    assert row.record["original_kind"] == "action" and row.record["error"]["code"] == "schema.invalid"
    assert log.verify().ok


def test_unknown_kind_is_a_programming_error(tmp_path):
    with pytest.raises(ValueError):
        AuditLog(tmp_path / "audit.db").append("nonsense", {})


def test_audit_survives_reopen(tmp_path):
    AuditLog(tmp_path / "audit.db").append("approval_expired", _approval(1))
    log = AuditLog(tmp_path / "audit.db")
    log.append("approval_expired", _approval(2))
    assert log.verify().rows == 2 and log.verify().ok
