"""Hash-chained, append-only audit log (spec/01 §13.1, spec/02 §3.5, KER-050/051). The kernel is the only writer."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kernel import face_schemas as fs
from kernel.jcs import canonical

ZERO_HASH = "0" * 64
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations" / "audit"

# record_kind → 01 schema used to validate it before append (None = no schema in 01).
RECORD_SCHEMAS: dict[str, str | None] = {
    "action": "action_record",
    "approval_request": "approval_request",
    "approval_decision": "approval_decision",
    "approval_expired": None,
    "standing_order": "standing_order",
    "standing_order_revoked": None,
    "policy_version": None,
    "model_call": "model_call_record",
    "selfedit": "self_edit_record",
    "workshop_stage": None,
    "sense_toggle": None,
    "egress": None,
    "service_call": None,
    "system": None,
    "checkpoint": None,
}


def chain_hash(prev_hash: str, record_canonical: bytes) -> str:
    return hashlib.sha256(prev_hash.encode("ascii") + record_canonical).hexdigest()


@dataclass(frozen=True)
class Row:
    seq: int
    id: str
    kind: str
    ts: str
    record: dict[str, Any]


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    rows: int
    broken_at_seq: int | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"ok": self.ok, "rows": self.rows}
        if not self.ok:
            d.update(broken_at_seq=self.broken_at_seq, reason=self.reason)
        return d


class AuditLog:
    def __init__(self, path: Path, *, clock: Callable[[], str] = fs.now_ts) -> None:
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self._con.execute("PRAGMA journal_mode = WAL")
        self._migrate()
        self.integrity_ok = True
        self.last_verify: VerifyResult | None = None

    def close(self) -> None:
        self._con.close()

    def _migrate(self) -> None:
        current = self._con.execute("PRAGMA user_version").fetchone()[0]
        for mig in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = int(mig.name.split("_", 1)[0])
            if version > current:
                self._con.executescript(f"BEGIN;\n{mig.read_text(encoding='utf-8')}\nCOMMIT;")

    # --- writing -------------------------------------------------------------------------------------------------

    def append(self, kind: str, record: dict[str, Any], *, rid: str | None = None) -> Row:
        """Validate → canonicalize → chain → insert in one transaction (KER-050).

        A record that fails its schema is a kernel bug: it is written as `system` with the error, never dropped.
        """
        if kind not in RECORD_SCHEMAS:
            raise ValueError(f"unknown record kind {kind!r}")
        schema = RECORD_SCHEMAS[kind]
        if schema is not None:
            try:
                fs.validate(schema, record)
            except fs.SchemaValidationError as e:
                record = {
                    "event": "kernel.invalid_record",
                    "original_kind": kind,
                    "error": {"code": "schema.invalid", "message": str(e)[:500], "retryable": False},
                    "record": record,
                }
                kind = "system"
        rid = rid or record.get("id") or record.get("approval_id") or fs.new_id("sys")
        ts = record.get("ts") or record.get("created_at") or record.get("decided_at") or self.clock()
        body = canonical(record)
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                last = self._con.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
                prev = last[0] if last else ZERO_HASH
                h = chain_hash(prev, body)
                cur = self._con.execute(
                    "INSERT INTO audit_log (id, record_kind, ts, record_json, prev_hash, hash) VALUES (?,?,?,?,?,?)",
                    (rid, kind, ts, body.decode("utf-8"), prev, h),
                )
                self._con.execute("COMMIT")
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
        return Row(cur.lastrowid, rid, kind, ts, json.loads(body))

    # --- verification --------------------------------------------------------------------------------------------

    def verify(self) -> VerifyResult:
        """Recompute the chain from genesis (KER-051). Sets `integrity_ok`; a broken chain stays broken until fixed."""
        prev = ZERO_HASH
        n = 0
        result = VerifyResult(True, 0)
        for seq, record_json, prev_hash, h in self._con.execute(
            "SELECT seq, record_json, prev_hash, hash FROM audit_log ORDER BY seq"
        ):
            n += 1
            body = record_json.encode("utf-8")
            try:
                canonical_ok = canonical(json.loads(record_json)) == body
            except (ValueError, TypeError):
                canonical_ok = False
            if prev_hash != prev:
                result = VerifyResult(False, n, seq, "prev_hash does not link to the previous row")
            elif not canonical_ok:
                result = VerifyResult(False, n, seq, "record_json is not in canonical form")
            elif chain_hash(prev, body) != h:
                result = VerifyResult(False, n, seq, "hash does not match record content")
            if not result.ok:
                break
            prev = h
        else:
            result = VerifyResult(True, n)
        self.integrity_ok = result.ok
        self.last_verify = result
        return result

    # --- reading (always allowed, even when integrity is broken) -------------------------------------------------

    def rows(self, kind: str | None = None, rid: str | None = None) -> Iterator[Row]:
        sql = "SELECT seq, id, record_kind, ts, record_json FROM audit_log"
        clauses, params = [], []
        if kind:
            clauses.append("record_kind = ?")
            params.append(kind)
        if rid:
            clauses.append("id = ?")
            params.append(rid)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        for seq, i, k, ts, rj in self._con.execute(sql + " ORDER BY seq", params):
            yield Row(seq, i, k, ts, json.loads(rj))

    def get(self, rid: str) -> list[Row]:
        return list(self.rows(rid=rid))

    def approval_state(self, approval_id: str) -> tuple[dict[str, Any] | None, Row | None]:
        """(request, terminal row) — terminal is the decision or expiry record, if any. Status is derived (DAT-063)."""
        request = next((r.record for r in self.rows("approval_request", approval_id)), None)
        terminal = None
        for kind in ("approval_decision", "approval_expired"):
            for r in self.rows(kind):
                if r.record.get("approval_id") == approval_id and (terminal is None or r.seq < terminal.seq):
                    terminal = r
        return request, terminal

    def pending_approvals(self, now: str | None = None) -> list[dict[str, Any]]:
        now = now or self.clock()
        decided = {r.record.get("approval_id") for k in ("approval_decision", "approval_expired") for r in self.rows(k)}
        return [r.record for r in self.rows("approval_request") if r.id not in decided and r.record["expires_at"] > now]

    def active_standing_orders(self, now: str | None = None) -> list[dict[str, Any]]:
        now = now or self.clock()
        revoked = {r.record.get("subject") for r in self.rows("standing_order_revoked")}
        return [
            r.record
            for r in self.rows("standing_order")
            if r.id not in revoked and r.record["expires_at"] > now and "revoked_at" not in r.record
        ]

    def standing_order_uses(self, so_id: str) -> int:
        n = 0
        for r in self.rows("action"):
            a = r.record
            if a["result"]["status"] == "started" and a["approval"]["mode"] == "standing_order":
                n += a["approval"].get("ref") == so_id
        return n

    def interrupted_actions(self) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for r in self.rows("action"):
            latest[r.id] = r.record
        return [a for a in latest.values() if a["result"]["status"] == "started"]
