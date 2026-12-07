"""P0.4 / U12: both Keychain candidates against a throwaway keychain, and the kernel's secret custody."""

from __future__ import annotations

import asyncio
import io
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from kernel import secrets as ks
from kernel.cli import amain
from kernel.rpc import RpcClientError
from tests.kernel.helpers import booted, needs_sandbox, short_tmp

BROKER_PKG = Path(__file__).resolve().parents[2] / "helpers" / "macos" / "keychain-broker"
CANARY = "FAKE-canary-token-0123456789"
needs_keychain = pytest.mark.skipif(not Path(ks.SECURITY).exists(), reason="needs macOS /usr/bin/security")
needs_swift = pytest.mark.skipif(shutil.which("swift") is None, reason="needs the Swift toolchain")


@pytest.fixture
def keychain():
    d = short_tmp()
    kc = (d / "t.keychain-db").resolve()
    for argv in (
        ["create-keychain", "-p", "t", str(kc)],
        ["unlock-keychain", "-p", "t", str(kc)],
        ["set-keychain-settings", str(kc)],
    ):
        subprocess.run([ks.SECURITY, *argv], check=True, capture_output=True)
    yield kc
    subprocess.run([ks.SECURITY, "delete-keychain", str(kc)], capture_output=True)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def broker() -> Path:
    subprocess.run(["swift", "build", "--package-path", str(BROKER_PKG)], check=True, capture_output=True, timeout=600)
    out = subprocess.run(
        ["swift", "build", "--package-path", str(BROKER_PKG), "--show-bin-path"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(out.stdout.strip()) / "face-keychain-broker"


def trusted_apps(kc: Path, name: str) -> str:
    dump = subprocess.run([ks.SECURITY, "dump-keychain", "-a", str(kc)], capture_output=True, text=True).stdout
    item = dump.split(f'"svce"<blob>="{ks.SERVICE_PREFIX}{name}"', 1)[1].split("keychain:", 1)[0]
    return next(e for e in re.split(r"entry \d+:", item) if "decrypt" in e)  # the ACL entry that may read it


def roundtrip(store: ks.SecretStore) -> None:
    assert store.get("u12_test") is None
    store.set("u12_test", CANARY)
    assert store.get("u12_test") == CANARY
    store.set("u12_test", CANARY + "x")  # update in place
    assert store.get("u12_test") == CANARY + "x"
    assert "u12_test" in store.list()
    assert store.delete("u12_test") is True and store.delete("u12_test") is False
    assert store.get("u12_test") is None
    with pytest.raises(ks.SecretError):
        store.set("Bad-Name", CANARY)


@needs_keychain
def test_candidate_a_security_cli_roundtrip_value_never_in_argv(keychain, monkeypatch):
    seen: list[list[str]] = []
    real = subprocess.run

    def spy(argv, *a, **kw):
        seen.append(list(argv))
        return real(argv, *a, **kw)

    monkeypatch.setattr(ks.subprocess, "run", spy)
    store = ks.SecurityCliStore(keychain)
    roundtrip(store)
    assert seen and not any(CANARY in arg for argv in seen for arg in argv)
    store.set("acl_probe", CANARY)
    assert "/usr/bin/security" in trusted_apps(keychain, "acl_probe")  # finding 1: anyone running security
    with pytest.raises(ks.SecretError):
        store.set("quoted", 'has"quote')


@needs_keychain
@needs_swift
def test_candidate_b_swift_broker_roundtrip_and_self_only_acl(keychain, broker):
    store = ks.HelperBrokerStore(broker, keychain)
    try:
        roundtrip(store)
        store.set("acl_probe", 'any "value" ✓')
        assert store.get("acl_probe") == 'any "value" ✓'
        apps = trusted_apps(keychain, "acl_probe")
        assert "face-keychain-broker" in apps and "/usr/bin/security" not in apps
        ks.SecurityCliStore(keychain).set("cli_item", CANARY)
        with pytest.raises(ks.SecretError):  # the broker may not read an item it does not own; no prompt
            store.get("cli_item")
        assert store.call("broker.probe_data_protection")["add_status"] == -34018  # finding 4
    finally:
        store.close()


def test_scrub_replaces_known_values_only():
    out = ks.scrub({"a": f"x {CANARY} y", "b": [CANARY], "c": 3, "d": "short"}, [CANARY, "short"])
    assert out == {"a": "x [secret] y", "b": ["[secret]"], "c": 3, "d": "short"}  # < 8 chars: not scrubbed


# --- kernel custody ----------------------------------------------------------------------------------------------


class DictStore:
    def __init__(self) -> None:
        self.d: dict[str, str] = {}
        self.gets: list[str] = []

    def get(self, name: str) -> str | None:
        self.gets.append(name)
        return self.d.get(name)

    def set(self, name: str, value: str) -> None:
        self.d[ks.check_name(name)] = value

    def delete(self, name: str) -> bool:
        return self.d.pop(name, None) is not None

    def list(self) -> list[str]:
        return sorted(self.d)


@needs_sandbox
def test_kernel_injects_only_declared_secret_and_scrubs_it():
    store = DictStore()
    store.d["unrelated_key"] = "FAKE-unrelated-9999999999"

    async def body():
        async with booted(secret_store=store) as b:
            res = await b.execute("notes.fixture_secret", {})
            assert res["status"] == "error" and res["error"]["code"] == "cap.failed"  # not set: fail closed

            out = io.StringIO()
            code = await amain(
                ["--kernel-dir", str(b.paths.root), "secret", "set", "fixture_token"], out, read_secret=lambda q: CANARY
            )
            assert code == 0 and CANARY not in out.getvalue()
            res = await b.execute("notes.fixture_secret", {"echo": True})
            assert res["status"] == "ok"
            assert res["output"]["other_secrets"] == ["fixture_token"]  # never unrelated_key
            assert res["output"]["length"] == len(CANARY)
            assert res["output"]["leak"] == "token=[secret]"
            rec = b.kernel.audit.get(res["action_id"])[-1].record
            assert "secret fixture_token used" in rec["policy"]["reasons"]
            assert "unrelated_key" not in store.gets

            names = (await b.ui.call("secret.list"))["names"]
            assert names == ["fixture_token", "unrelated_key"]
            with pytest.raises(RpcClientError) as e:
                await b.core.call("secret.set", {"name": "x", "value": CANARY})
            assert e.value.code == "policy.denied"  # KUI only
            events = [r.record for r in b.kernel.audit.rows("system") if r.record["event"] == "secret.set"]
            assert events == [{"event": "secret.set", "ts": events[0]["ts"], "name": "fixture_token"}]
            con = sqlite3.connect(b.paths.audit_db)
            dump = "\n".join(con.iterdump())
            con.close()
            assert CANARY not in dump

    asyncio.run(body())


@needs_sandbox
def test_no_broker_configured_fails_closed():
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_secret", {})
            assert res["error"]["code"] == "cap.failed"
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("secret.list")
            assert e.value.code == "kernel.unavailable"

    asyncio.run(body())
