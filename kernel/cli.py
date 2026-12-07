"""`face` — the user-facing CLI (spec/12 §3.6). A KUI client: it can only do what the kernel allows on KUI.

Commands not built yet say so and exit 2; nothing is faked.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

import yaml

from kernel import face_schemas as fs
from kernel.rpc import RpcClient, RpcClientError

PAST = {"approve": "approved", "reject": "rejected"}
DEFAULT_KERNEL_DIR = Path.home() / "Library" / "Application Support" / "FACE-Kernel"
LATER = {
    "wipe": "P1.6 (memory core)",
    "replay": "P0.12 (eval harness)",
    "reindex": "P1.6 (memory core)",
    "purge": "KER-052 (audit purge)",
}


class Cli:
    def __init__(
        self,
        client: RpcClient,
        out: TextIO,
        confirm: Callable[[str], bool],
        as_json: bool,
        read_secret: Callable[[str], str] | None = None,
    ) -> None:
        self.c, self.out, self.confirm, self.as_json = client, out, confirm, as_json
        # stdin only, never argv (KER-061): hidden prompt on a terminal, else one line from the pipe
        self.read_secret = read_secret or (
            lambda q: getpass.getpass(q) if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        )

    def p(self, text: str = "") -> None:
        print(text, file=self.out)

    def dump(self, obj: Any) -> None:
        self.p(json.dumps(obj, indent=2, ensure_ascii=False))

    # --- status / audit ---------------------------------------------------------------------------------------

    async def status(self, a: argparse.Namespace) -> int:
        st = await self.c.call("kernel.status")
        if self.as_json:
            self.dump(st)
            return 0
        self.p(
            f"kernel {st['kernel_version']}  policy {st['policy_version']}" + ("  (DENY-ALL)" * st["policy_deny_all"])
        )
        self.p(f"safe mode: {'ON' if st['safe_mode'] else 'off'}")
        for r in st["safe_mode_reasons"]:
            self.p(f"  - {r}")
        self.p(f"audit chain: {'ok' if st['audit_integrity_ok'] else 'BROKEN — T1+ actions refused'}")
        self.p(f"pending approvals: {st['pending_approvals']}   capabilities: {st['capabilities']}")
        for e in st["registry_errors"]:
            self.p(f"  registry: {e}")
        for pr in st["probes"]:
            self.p(f"sandbox probe {pr['profile']}: {'ok' if pr['ok'] else 'FAILED: ' + '; '.join(pr['failures'])}")
        return 0

    async def audit(self, a: argparse.Namespace) -> int:
        if a.sub == "verify":
            res = await self.c.call("audit.verify")
            if self.as_json:
                self.dump(res)
            elif res["ok"]:
                self.p(f"audit chain ok ({res['rows']} rows)")
            else:
                self.p(f"audit chain BROKEN at seq {res['broken_at_seq']}: {res['reason']}")
            return 0 if res["ok"] else 1
        if a.sub == "purge":
            return self.later("purge")
        params: dict[str, Any] = {"limit": a.limit}
        if a.since:
            params["since"] = a.since
        if a.cap:
            params["capability"] = a.cap
        recs = (await self.c.call("audit.query", params))["records"]
        if self.as_json:
            self.dump(recs)
            return 0
        if not recs:
            self.p("no actions recorded")
        for r in recs:
            res = r["result"]
            mode = r["approval"]["mode"]
            self.p(
                f"{r['id']}  {r['ts']}  {r['capability']:<40} {r.get('effective_risk', r['risk'])}  "
                f"{res['status']:<8} {mode}"
            )
            self.p(f"    why: {r['why']}")
        return 0

    async def explain(self, a: argparse.Namespace) -> int:
        ex = await self.c.call("audit.explain", {"id": a.action_id})
        if self.as_json:
            self.dump(ex)
            return 0 if ex["found"] else 1
        if not ex["found"]:
            self.p(f"I have no record of {a.action_id}.")
            return 1
        acts = ex["actions"]
        if acts:
            last = acts[-1]
            self.p(f"{last['id']}: {last['capability']} — {last['result']['status']}")
            self.p(f"  why (as given by {last['actor']['role']}): {last['why']}")
            self.p(f"  args: {json.dumps(last['args'], ensure_ascii=False)}")
            self.p(
                f"  tier: {last['risk']} → effective {last.get('effective_risk', last['risk'])}"
                + ("  [external context: tainted]" if last.get("taint") else "")
            )
            ap = last["approval"]
            human = "rejected" if last["result"].get("error_code") == "approval.rejected" else "approved"
            who = {
                "auto_t0": "ran automatically (T0, read-only)",
                "standing_order": f"allowed by standing order {ap.get('ref')}",
                "human": f"{human} by {ap.get('by')} via {ap.get('channel')} ({ap.get('ref')})",
                "none_denied": "not allowed",
            }[ap["mode"]]
            self.p(f"  decision: {who}")
            self.p(f"  policy {last['policy']['version']}: {'; '.join(last['policy']['reasons']) or '-'}")
            if ex.get("context_refs"):
                self.p(f"  context: {', '.join(ex['context_refs'])}")
            for rec in acts:
                self.p(
                    f"  · {rec['ts']} {rec['result']['status']}"
                    + (f" ({rec['result']['error_code']})" if rec["result"].get("error_code") else "")
                )
            if ex.get("standing_order"):
                so = ex["standing_order"]
                self.p(
                    f"  standing order {so['id']}: {so['rationale']} (approved {so['approval_ref']}, "
                    f"expires {so['expires_at']})"
                )
            if ex.get("receipt"):
                rc = ex["receipt"]
                can = (rc.get("undo") or {}).get("available")
                self.p(
                    f"  receipt {rc['id']}: undo {'available' if can else 'not available'}"
                    + (f" — undone by {ex['undone_by']}" if ex.get("undone_by") else "")
                )
        for ap in ex["approvals"]:
            rq, outcome = ap["request"], ap["outcome"]
            self.p(f"  approval {rq['id']} ({rq['tier']}, asked {rq['created_at']}): {rq['summary_plain']}")
            if outcome is None:
                self.p("    still waiting for a decision")
            elif outcome["kind"] == "approval_expired":
                self.p(f"    expired at {outcome['record']['ts']}")
            else:
                d = outcome["record"]
                self.p(
                    f"    {PAST.get(d['decision'], d['decision'])} by {d.get('decided_by', '?')}"
                    f" via {d['channel']} at {d['decided_at']}" + (f": {d['reason']}" if d.get("reason") else "")
                )
        self.p("  model calls: none recorded (model gateway arrives in P0.6)" if not ex["model_calls"] else "")
        return 0

    # --- approvals --------------------------------------------------------------------------------------------

    def card(self, rq: dict[str, Any]) -> None:
        self.p(
            f"{rq['id']}  [{rq['tier']}{' · HIGH ATTENTION' if rq.get('high_attention') else ''}]  "
            f"expires {rq['expires_at']}"
        )
        self.p(f"  {rq['summary_plain']}")
        for f in rq["facts"]:
            self.p(f"    {f['label']}: {f['value']}")
        if rq.get("mary_says"):
            self.p(f"  Mary says (not checked by the kernel): {rq['mary_says']}")

    async def approvals(self, a: argparse.Namespace) -> int:
        pending = (await self.c.call("approval.list_pending"))["pending"]
        if self.as_json:
            self.dump(pending)
            return 0
        if not pending:
            self.p("nothing is waiting for you")
        for rq in pending:
            self.card(rq)
        return 0

    async def decide(self, a: argparse.Namespace) -> int:
        pending = {r["id"]: r for r in (await self.c.call("approval.list_pending"))["pending"]}
        rq = pending.get(a.approval_id)
        if rq is None:
            self.p(f"{a.approval_id} is not waiting for a decision (decided, expired or unknown)")
            return 1
        self.card(rq)
        verb = "approve" if a.cmd == "approve" else "reject"
        if not a.yes and not self.confirm(f"{verb} {rq['id']}? [y/N] "):
            self.p("left undecided")
            return 1
        decision = {
            "schema_version": 1,
            "approval_id": rq["id"],
            "nonce": rq["nonce"],
            "payload_hash": rq["payload_hash"],
            "decision": verb,
            "channel": "cli",
            "decided_by": a.decided_by[:40],
            "decided_at": fs.now_ts(),
        }
        if a.reason:
            decision["reason"] = a.reason[:1000]
        res = await self.c.call("approval.respond", decision)
        if self.as_json:
            self.dump(res)
            return 0
        result = res.get("result")
        if result is not None:
            self.p(
                f"{verb}d; {result['action_id']}: {result['status']}"
                + (f" ({result['error']['code']})" if result.get("error") else "")
            )
        elif "active" in res:
            self.p(f"{verb}d; standing order {'active' if res['active'] else 'not activated'}")
        else:
            self.p(f"{verb}d; nothing ran (the original call could not be restored — see `face explain`)")
        return 0

    async def secret(self, a: argparse.Namespace) -> int:
        if a.sub == "list":
            names = (await self.c.call("secret.list"))["names"]
            self.p("\n".join(names) if names else "no secrets stored")
            return 0
        if not a.name:
            self.p(f"face secret {a.sub} needs a name")
            return 2
        if a.sub == "delete":
            res = await self.c.call("secret.delete", {"name": a.name})
            self.p(f"{a.name}: {'deleted' if res['deleted'] else 'was not set'}")
            return 0
        value = self.read_secret(f"value for {a.name} (input hidden): ")
        if not value:
            self.p("nothing stored (empty input)")
            return 1
        await self.c.call("secret.set", {"name": a.name, "value": value})
        self.p(f"{a.name}: stored in the Keychain")
        return 0

    async def undo(self, a: argparse.Namespace) -> int:
        res = await self.c.call("capability.undo", {"action_id": a.action_id})
        if res["status"] == "pending_approval":
            # Undo of a T1/T2 action is itself a T1/T2 call (CAP-020): show its card and ask like any other.
            pending = {r["id"]: r for r in (await self.c.call("approval.list_pending"))["pending"]}
            ns = argparse.Namespace(
                cmd="approve", approval_id=res["approval_id"], yes=a.yes, reason=None, decided_by=a.decided_by
            )
            if res["approval_id"] not in pending:
                self.p(f"undo is waiting for approval {res['approval_id']}")
                return 1
            return await self.decide(ns)
        if self.as_json:
            self.dump(res)
        else:
            self.p(
                f"undo {res['action_id']}: {res['status']}"
                + (f" ({res['error']['code']}: {res['error']['message']})" if res.get("error") else "")
            )
        return 0 if res["status"] == "ok" else 1

    def later(self, name: str) -> int:
        self.p(f"`face {name}` is not available yet — it arrives with {LATER[name]}.")
        return 2


# --- memory (read directly from the vault; Adam's own files) -------------------------------------------------


def read_memory(vault: Path) -> tuple[list[dict[str, Any]], list[str]]:
    items, problems = [], []
    for f in sorted((vault / "memory").rglob("*.md")) if (vault / "memory").is_dir() else []:
        text = f.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---" not in text[4:]:
            problems.append(f"{f.relative_to(vault)}: no frontmatter")
            continue
        head, _, body = text[4:].partition("\n---")
        try:
            meta = yaml.safe_load(head)
            fs.validate("memory_frontmatter", meta)
        except (yaml.YAMLError, fs.SchemaValidationError) as e:
            problems.append(f"{f.relative_to(vault)}: {str(e).splitlines()[0][:160]}")
            continue
        items.append({"path": str(f.relative_to(vault)), "meta": meta, "body": body.strip()})
    return items, problems


def what_do_you_know(vault: Path | None, out: TextIO, as_json: bool) -> int:
    if vault is None:
        print("which vault? pass --vault or set FACE_VAULT", file=out)
        return 2
    items, problems = read_memory(vault)
    if as_json:
        print(json.dumps({"items": items, "problems": problems}, indent=2, default=str), file=out)
        return 0
    active = [i for i in items if i["meta"]["status"] == "active"]
    print(f"I know {len(active)} thing(s) ({len(items) - len(active)} superseded/rejected not shown).", file=out)
    for i in active:
        m = i["meta"]
        print(
            f"- {m['title']}  [{m['kind']}, {m['sensitivity']}, by {m['updated_by']}"
            + (", you confirmed" if m.get("user_confirmed") else "")
            + f"]  {i['path']}",
            file=out,
        )
        for pv in m["provenance"]:
            conf = f" confidence {pv['confidence']}" if "confidence" in pv else ""
            basis = f" ({pv['confidence_basis']})" if pv.get("confidence_basis") else ""
            print(f"    from {pv['source_kind']} {', '.join(pv.get('refs', []))}{conf}{basis}", file=out)
    for p in problems:
        print(f"! could not read {p}", file=out)
    return 0


# --- entry point ---------------------------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="face", description="Inspect, approve and undo what Mary does.")
    ap.add_argument("--kernel-dir", type=Path, default=Path(os.environ.get("FACE_KERNEL_DIR", DEFAULT_KERNEL_DIR)))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("status")
    au = sp.add_parser("audit")
    au.add_argument("sub", nargs="?", choices=["verify", "purge"])
    au.add_argument("--since")
    au.add_argument("--cap")
    au.add_argument("--limit", type=int, default=50)
    sp.add_parser("explain").add_argument("action_id")
    sp.add_parser("approvals")
    for name in ("approve", "reject", "undo"):
        c = sp.add_parser(name)
        c.add_argument("approval_id" if name != "undo" else "action_id")
        c.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
        c.add_argument("--as", dest="decided_by", default=getpass.getuser())
        if name != "undo":
            c.add_argument("--reason")
    se = sp.add_parser("secret", help="store a key in the Keychain; the value is read from stdin, never argv")
    se.add_argument("sub", choices=["set", "list", "delete"])
    se.add_argument("name", nargs="?")
    wk = sp.add_parser("what-do-you-know")
    wk.add_argument(
        "--vault", type=Path, default=Path(os.environ["FACE_VAULT"]) if "FACE_VAULT" in os.environ else None
    )
    for name in LATER:
        sp.add_parser(name).add_argument("rest", nargs="*")
    return ap


async def amain(
    argv: list[str],
    out: TextIO = sys.stdout,
    confirm: Callable[[str], bool] | None = None,
    read_secret: Callable[[str], str] | None = None,
) -> int:
    a = parser().parse_args(argv)
    if a.cmd == "what-do-you-know":
        return what_do_you_know(a.vault, out, a.json)
    if a.cmd in LATER:
        print(f"`face {a.cmd}` is not available yet — it arrives with {LATER[a.cmd]}.", file=out)
        return 2
    run = a.kernel_dir / "run"
    try:
        token = (run / "ui.token").read_text().strip()
        reader, writer = await asyncio.open_unix_connection(str(run / "kernel-ui.sock"))
    except OSError as e:
        print(f"the kernel is not reachable at {run} ({e.strerror or e})", file=out)
        return 3
    client = RpcClient(reader, writer)
    cli = Cli(client, out, confirm or (lambda q: input(q).strip().lower() in ("y", "yes")), a.json, read_secret)
    try:
        await client.call("session.hello", {"token": token})
        handler = {
            "status": cli.status,
            "audit": cli.audit,
            "explain": cli.explain,
            "approvals": cli.approvals,
            "approve": cli.decide,
            "secret": cli.secret,
            "reject": cli.decide,
            "undo": cli.undo,
        }[a.cmd]
        return await handler(a)
    except RpcClientError as e:
        data = e.error.get("data") or {}
        print(f"refused: {data.get('code', 'error')}: {data.get('user_message') or e.error.get('message')}", file=out)
        return 1
    finally:
        await client.close()


def main() -> None:
    sys.exit(asyncio.run(amain(sys.argv[1:])))


if __name__ == "__main__":
    main()
