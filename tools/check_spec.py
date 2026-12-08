"""Spec self-check (spec/01-data-model.md §16, DAT-099).

1. every `schema:NAME` block is a valid 2020-12 schema, registered under its `$id`
2. every `example:NAME` validates against schema NAME
3. `toml:policy` validates against PolicyFile; `toml:capability_manifest` against CapabilityManifest
4. every `ddl:*` block executes on in-memory SQLite (sqlite-vec loaded for `ddl:index`),
   then audit smoke tests: two chained rows append, UPDATE/DELETE raise, views return rows
5. exit non-zero on any failure
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_blocks import blocks_of

ZERO_HASH = "0" * 64


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def canonical(record: dict) -> bytes:
    # Equal to RFC 8785 JCS for the ASCII string/int-only records used here; the kernel's
    # audit writer (P0.2) uses a full JCS implementation.
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def chain_hash(prev_hash: str, record: dict) -> str:
    return hashlib.sha256(prev_hash.encode() + canonical(record)).hexdigest()


def load_schemas() -> tuple[dict[str, dict], Registry]:
    docs: dict[str, dict] = {}
    reg: Registry = Registry()
    for name, block in blocks_of("schema").items():
        doc = json.loads(block.body)
        Draft202012Validator.check_schema(doc)
        docs[name] = doc
        reg = reg.with_resource(doc["$id"], Resource.from_contents(doc))
    return docs, reg.crawl()


def check_instances(docs: dict[str, dict], reg: Registry) -> list[str]:
    errors = []
    cases = [(f"example:{n}", n, json.loads(b.body)) for n, b in blocks_of("example").items()]
    cases += [(f"toml:{n}", n, tomllib.loads(b.body)) for n, b in blocks_of("toml").items()]
    for label, schema_name, instance in cases:
        if schema_name not in docs:
            errors.append(f"{label}: no schema:{schema_name}")
            continue
        for e in Draft202012Validator(docs[schema_name], registry=reg).iter_errors(instance):
            errors.append(f"{label}: /{'/'.join(map(str, e.absolute_path))}: {e.message}")
    return errors


def connect(load_vec: bool = False) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    if load_vec:
        import sqlite_vec

        con.enable_load_extension(True)
        sqlite_vec.load(con)
        con.enable_load_extension(False)
    return con


def audit_append(con: sqlite3.Connection, rid: str, kind: str, record: dict) -> str:
    row = con.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    prev = row[0] if row else ZERO_HASH
    h = chain_hash(prev, record)
    con.execute(
        "INSERT INTO audit_log (id, record_kind, ts, record_json, prev_hash, hash) VALUES (?,?,?,?,?,?)",
        (rid, kind, record.get("ts", _ts(datetime.now(UTC))), json.dumps(record), prev, h),
    )
    return h


def audit_smoke(con: sqlite3.Connection) -> list[str]:
    errors = []
    now = datetime.now(UTC)
    future, past = _ts(now + timedelta(hours=1)), _ts(now - timedelta(hours=1))
    apr = "apr_01JZ0000000000000000000001"
    so = "so_01JZ0000000000000000000002"
    h1 = audit_append(con, apr, "approval_request", {"id": apr, "ts": _ts(now), "expires_at": future})
    h2 = audit_append(con, so, "standing_order", {"id": so, "ts": _ts(now), "expires_at": future})
    prev2 = con.execute("SELECT prev_hash FROM audit_log WHERE seq = 2").fetchone()[0]
    if prev2 != h1 or h1 == h2:
        errors.append("audit: second row is not chained to the first")
    for stmt in ("UPDATE audit_log SET ts = ts", "DELETE FROM audit_log"):
        try:
            con.execute(stmt)
            errors.append(f"audit: {stmt!r} did not raise")
        except sqlite3.DatabaseError as e:
            if "append-only" not in str(e):
                errors.append(f"audit: {stmt!r} raised unexpected {e}")
    if con.execute("SELECT approval_id FROM approval_pending").fetchall() != [(apr,)]:
        errors.append("audit: approval_pending does not list the open request")
    if con.execute("SELECT so_id FROM standing_order_active").fetchall() != [(so,)]:
        errors.append("audit: standing_order_active does not list the order")
    expired = "apr_01JZ0000000000000000000003"
    audit_append(con, expired, "approval_request", {"id": expired, "ts": _ts(now), "expires_at": past})
    if con.execute("SELECT approval_id FROM approval_pending").fetchall() != [(apr,)]:
        errors.append("audit: approval_pending lists an expired request")
    return errors


def check_ddl() -> list[str]:
    errors = []
    for name, block in blocks_of("ddl").items():
        con = connect(load_vec=(name == "index"))
        try:
            con.executescript(block.body)
            if name == "audit":
                errors += audit_smoke(con)
        except sqlite3.Error as e:
            errors.append(f"ddl:{name}: {e}")
        finally:
            con.close()
    return errors


def main() -> int:
    try:
        docs, reg = load_schemas()
    except Exception as e:  # schema parse/meta-schema failure
        print(f"schema: {e}", file=sys.stderr)
        return 1
    errors = check_instances(docs, reg) + check_ddl()
    for e in errors:
        print(e, file=sys.stderr)
    print(f"check_spec: {len(docs)} schemas, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
