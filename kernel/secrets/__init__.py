"""Secrets (spec/02 §7): Keychain custody, two candidate brokers for the U12 spike.

- `SecurityCliStore` — candidate A: the kernel drives `/usr/bin/security` (KER-061 fallback).
- `HelperBrokerStore` — candidate B: a signed Swift binary (`helpers/macos/keychain-broker`) owns the items.

Which one runs is Adam's decision (docs/spikes/u12-keychain-broker.md); the kernel takes either. Values never go in
argv, env of other processes, files or the audit log; a missing secret fails the call, never falls back (§11).
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import threading
from pathlib import Path
from typing import Protocol

SERVICE_PREFIX = "ai.face.secrets."
ACCOUNT = "face"
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
SECURITY = "/usr/bin/security"
_NOT_FOUND = 44  # `security` exit status for errSecItemNotFound


class SecretError(Exception):
    pass


def check_name(name: str) -> str:
    if not isinstance(name, str) or not NAME.match(name):
        raise SecretError("secret name must match ^[a-z][a-z0-9_]*$")
    return name


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> bool: ...
    def list(self) -> list[str]: ...


class SecurityCliStore:
    """Candidate A. Items are created by `security`, so their ACL trusts `/usr/bin/security`: any process that may
    exec it reads them without a prompt. core.sb and worker.sb deny that exec; other user processes are not
    stopped. The value goes to `security -i` on stdin (never argv), which limits it to printable ASCII without
    `"` or `\\`."""

    def __init__(self, keychain: Path | None = None, *, security: str = SECURITY, timeout_s: float = 15.0) -> None:
        self.keychain, self.security, self.timeout_s = keychain, security, timeout_s

    def _kc(self) -> list[str]:
        return [str(self.keychain)] if self.keychain else []

    def _run(self, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.security, *argv], input=stdin, capture_output=True, text=True, timeout=self.timeout_s, check=False
        )

    def set(self, name: str, value: str) -> None:
        check_name(name)
        if not value or not all(32 <= ord(c) < 127 for c in value) or '"' in value or "\\" in value:
            raise SecretError('the security-CLI path only stores printable ASCII without " or \\ (stdin quoting)')
        kc = f' "{self.keychain}"' if self.keychain else ""
        cmd = f'add-generic-password -U -s "{SERVICE_PREFIX}{name}" -a "{ACCOUNT}" -w "{value}"{kc}\n'
        p = self._run(["-i"], stdin=cmd)
        if p.returncode != 0 or p.stderr.strip():
            raise SecretError(f"security add-generic-password failed: {p.stderr.strip()[:200]}")

    def get(self, name: str) -> str | None:
        p = self._run(
            ["find-generic-password", "-s", SERVICE_PREFIX + check_name(name), "-a", ACCOUNT, "-w", *self._kc()]
        )
        if p.returncode == _NOT_FOUND:
            return None
        if p.returncode != 0:
            raise SecretError(f"security find-generic-password failed ({p.returncode}): {p.stderr.strip()[:200]}")
        return p.stdout.removesuffix("\n")

    def delete(self, name: str) -> bool:
        p = self._run(["delete-generic-password", "-s", SERVICE_PREFIX + check_name(name), "-a", ACCOUNT, *self._kc()])
        if p.returncode == _NOT_FOUND:
            return False
        if p.returncode != 0:
            raise SecretError(f"security delete-generic-password failed: {p.stderr.strip()[:200]}")
        return True

    def list(self) -> list[str]:
        p = self._run(["dump-keychain", *self._kc()])  # attributes only; no -d, so no secret data
        if p.returncode != 0:
            raise SecretError(f"security dump-keychain failed: {p.stderr.strip()[:200]}")
        found = re.findall(r'"svce"<blob>="' + re.escape(SERVICE_PREFIX) + r'([a-z][a-z0-9_]*)"', p.stdout)
        return sorted(set(found))


class HelperBrokerStore:
    """Candidate B. A long-lived `face-keychain-broker` child; framed JSON-RPC over its stdin/stdout."""

    def __init__(self, binary: Path, keychain: Path | None = None, *, timeout_s: float = 15.0) -> None:
        self.binary, self.keychain, self.timeout_s = binary, keychain, timeout_s
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._ids = 0

    def _start(self) -> subprocess.Popen[bytes]:
        if self._proc is None or self._proc.poll() is not None:
            argv = [str(self.binary)] + (["--keychain", str(self.keychain)] if self.keychain else [])
            self._proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={})
        return self._proc

    def call(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            proc = self._start()
            assert proc.stdin and proc.stdout
            self._ids += 1
            body = json.dumps({"jsonrpc": "2.0", "id": self._ids, "method": method, "params": params or {}}).encode()
            proc.stdin.write(struct.pack(">I", len(body)) + body)
            proc.stdin.flush()
            header = proc.stdout.read(4)
            if len(header) != 4:
                self.close()
                raise SecretError("keychain broker exited")
            msg = json.loads(proc.stdout.read(struct.unpack(">I", header)[0]))
        if "error" in msg:
            raise SecretError(
                f"{msg['error']['message']} (OSStatus {(msg['error'].get('data') or {}).get('osstatus')})"
            )
        return msg["result"]

    def get(self, name: str) -> str | None:
        res = self.call("secret.get", {"name": check_name(name)})
        return res["value"] if res["found"] else None

    def set(self, name: str, value: str) -> None:
        if not value:
            raise SecretError("empty secret")
        self.call("secret.set", {"name": check_name(name), "value": value})

    def delete(self, name: str) -> bool:
        return bool(self.call("secret.delete", {"name": check_name(name)})["deleted"])

    def list(self) -> list[str]:
        return list(self.call("secret.list")["names"])

    def close(self) -> None:
        if self._proc is not None:
            if self._proc.stdin:
                self._proc.stdin.close()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None


def scrub(obj: object, values: list[str]) -> object:
    """KER-062: replace any known secret value inside strings with `[secret]` before it reaches the audit log."""
    vals = [v for v in values if len(v) >= 8]
    if not vals:
        return obj
    if isinstance(obj, str):
        for v in vals:
            obj = obj.replace(v, "[secret]")
        return obj
    if isinstance(obj, list):
        return [scrub(x, vals) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub(v, vals) for k, v in obj.items()}
    return obj
