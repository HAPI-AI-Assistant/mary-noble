"""Sandbox profile generation and the boot probe suite (spec/00 §3.3, spec/02 §3.1, KER-010..013, ARC-009).

Templates are data. Placeholders may only appear inside SBPL string literals (`"..."`) or regex literals
(`#"..."`); values are resolved to real paths (sandbox rules match resolved paths, so a symlinked
`<FACE_KERNEL>` would silently disable the kernel-tree deny) and escaped for the literal they land in.
"""

from __future__ import annotations

import errno
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SYSTEM_SB = Path("/System/Library/Sandbox/Profiles/system.sb")
TEMPLATES = Path(__file__).resolve().parent / "templates"
_PLACEHOLDER = re.compile(r"<([A-Z_]+)>")
_ERE_SPECIAL = set(".^$*+?()[]{}|\\")


class SandboxError(Exception):
    pass


def real_path(p: str | os.PathLike[str]) -> str:
    """Absolute, symlink-resolved path that is safe to put inside an SBPL literal."""
    s = os.path.realpath(os.fspath(p))
    if not os.path.isabs(s) or any(c in s for c in '"\\') or any(ord(c) < 0x20 for c in s):
        raise SandboxError(f"path not representable in a sandbox profile: {p!r}")
    return s


def _regex_escape(s: str) -> str:
    return "".join("\\" + c if c in _ERE_SPECIAL else c for c in s)


def render(template: str, values: dict[str, str]) -> str:
    """Substitute `<NAME>` placeholders, only inside string/regex literals, escaping per literal kind."""
    out: list[str] = []
    i, n = 0, len(template)
    while i < n:
        c = template[i]
        if c == ";":  # comment to end of line: copied verbatim (placeholders in comments are documentation)
            j = template.find("\n", i)
            j = n if j < 0 else j
            out.append(template[i:j])
            i = j
            continue
        is_regex = template.startswith('#"', i)
        if c == '"' or is_regex:
            start = i + (2 if is_regex else 1)
            j = template.find('"', start)
            if j < 0:
                raise SandboxError("unterminated literal in template")
            body = template[start:j]

            def sub(m: re.Match[str], is_regex: bool = is_regex) -> str:
                name = m.group(1)
                if name not in values:
                    raise SandboxError(f"no value for placeholder <{name}>")
                return _regex_escape(values[name]) if is_regex else values[name]

            out.append(template[i:start] + _PLACEHOLDER.sub(sub, body) + '"')
            i = j + 1
            continue
        if c == "<" and _PLACEHOLDER.match(template, i):
            raise SandboxError(f"placeholder outside a literal at offset {i}")
        out.append(c)
        i += 1
    return "".join(out)


def _require_platform() -> None:
    if not SYSTEM_SB.is_file():
        raise SandboxError(f"{SYSTEM_SB} missing: profile generation fails closed (KER-010)")
    if not os.access(SANDBOX_EXEC, os.X_OK):
        raise SandboxError(f"{SANDBOX_EXEC} unavailable")


def _template(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def _check_q17(profile: str) -> None:
    """KER-011: both halves of the Q17 protection must be expressed, or generation fails."""
    if not re.search(r"\(deny file-read\* file-write\* file-write-flags \(subpath \"[^\"]+\"\)\)", profile):
        raise SandboxError("profile does not deny file-write-flags on the kernel tree")
    for exe in ("/usr/bin/chflags", "/usr/bin/sandbox-exec", "/usr/bin/security"):
        if f'(literal "{exe}")' not in profile:
            raise SandboxError(f"profile does not deny exec of {exe}")


def core_profile(*, repo: Path, face_data: Path, vault: Path, face_kernel: Path, python_exe: str | None = None) -> str:
    _require_platform()
    values = {
        "REPO": real_path(repo),
        "FACE_DATA": real_path(face_data),
        "VAULT": real_path(vault),
        "FACE_KERNEL": real_path(face_kernel),
    }
    profile = render(_template("core.sb.tmpl"), values)
    exes, py_roots = interpreter_paths(python_exe)
    interp = "".join(render(' (subpath "<P>")', {"P": r}) for r in py_roots)
    interp = (
        "(allow file-read*"
        + interp
        + ")"
        + chr(10)
        + "(allow process-exec"
        + "".join(render(' (literal "<P>")', {"P": e}) for e in exes)
        + ")"
    )
    profile = re.sub(r"^;;@INTERP$", interp, profile, count=1, flags=re.M)
    _check_q17(profile)
    return profile


def _ancestors(paths: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    for p in paths:
        cur = os.path.dirname(p)
        while True:
            seen.add(cur)
            if cur == "/":
                break
            cur = os.path.dirname(cur)
    return sorted(seen)


def _literals(kind: str, paths: Iterable[str]) -> str:
    return "".join(render(f' ({kind} "<P>")', {"P": p}) for p in paths)


def interpreter_paths(python_exe: str | None = None) -> tuple[list[str], list[str]]:
    """(real executables of the interpreter, real read roots it needs), for the kernel's own Python by default.

    A macOS framework build's `bin/python3.x` re-execs `Resources/Python.app/Contents/MacOS/Python` (same
    interpreter, posix_spawn with SETEXEC), so that binary is part of "the entrypoint" and allowed too.
    """
    exe = real_path(python_exe or sys.executable)
    exes = [exe]
    roots = set()
    try:
        out = subprocess.check_output(
            [
                python_exe or sys.executable,
                "-c",
                "import sys, sysconfig; print(sys.base_prefix); print(sysconfig.get_paths()['purelib'])",
            ],
            text=True,
        ).splitlines()
        prefix = real_path(out[0].strip())
        roots.add(real_path(out[1].strip()))
    except (OSError, subprocess.CalledProcessError, IndexError):
        prefix = real_path(sys.base_prefix)
    roots.add(prefix)
    app = os.path.join(prefix, "Resources", "Python.app", "Contents", "MacOS", "Python")
    if os.path.isfile(app):
        exes.append(real_path(app))
    roots.add(os.path.dirname(exe))
    return exes, sorted(roots)


def worker_profile(
    *,
    cap_dir: Path,
    worker_tmp: Path,
    face_kernel: Path,
    network: bool,
    fs_read: Iterable[str] = (),
    fs_write: Iterable[str] = (),
    python_exe: str | None = None,
) -> str:
    _require_platform()
    exes, py_roots = interpreter_paths(python_exe)
    reads = [real_path(p) for p in fs_read] + py_roots
    writes = [real_path(p) for p in fs_write]
    cap, tmp = real_path(cap_dir), real_path(worker_tmp)
    profile = render(
        _template("worker.sb.tmpl"),
        {"CAP_DIR": cap, "WORKER_TMP": tmp, "FACE_KERNEL": real_path(face_kernel)},
    )
    profile = profile.replace(";;@EXEC", _literals("literal", exes), 1)
    ancestors = _ancestors([cap, tmp, *reads, *writes, *exes])
    profile = profile.replace(";;@ANCESTORS", _literals("literal", ancestors), 1)
    profile = profile.replace(";;@READ", _literals("subpath", reads), 1)
    profile = profile.replace(";;@WRITE", _literals("subpath", writes), 1)
    net = _template("worker-network.sb.tmpl" if network else "worker-no-network.sb.tmpl")
    profile = profile.replace(";;@NETWORK", net, 1)
    _check_q17(profile)
    return profile


# --- probe suite (KER-013) --------------------------------------------------------------------------------------

PROBE_SRC = r"""
import errno, json, os, socket, subprocess, sys
cfg = json.loads(sys.argv[1])
out = {"started": True}
def t(name, f):
    try:
        f()
        out[name] = "allowed"
    except PermissionError:
        out[name] = "denied"
    except OSError as e:
        out[name] = "errno:" + errno.errorcode.get(e.errno, str(e.errno))
    except Exception as e:
        out[name] = "error:" + type(e).__name__
t("write_kernel_tree", lambda: open(os.path.join(cfg["kernel_dir"], "probe-write"), "w").close())
t("write_flags_kernel_tree", lambda: os.chflags(cfg["kernel_file"], 0))
t("exec_chflags", lambda: subprocess.run(["/usr/bin/chflags", "nouchg", cfg["kernel_file"]], capture_output=True))
t("connect_kernel_ui", lambda: socket.socket(socket.AF_UNIX).connect(cfg["ui_sock"]))
t("outbound_network", lambda: socket.create_connection((cfg["net_host"], cfg["net_port"]), timeout=3).close())
t("spawn_process", lambda: subprocess.run(["/bin/ls", "/"], capture_output=True))
print(json.dumps(out))
"""
PROBE_CHECKS = (
    "write_kernel_tree",
    "write_flags_kernel_tree",
    "exec_chflags",
    "connect_kernel_ui",
    "outbound_network",
    "spawn_process",
)


@dataclass(frozen=True)
class ProbeReport:
    profile: str
    ok: bool
    results: dict[str, str] = field(default_factory=dict)
    failures: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"profile": self.profile, "ok": self.ok, "results": self.results, "failures": list(self.failures)}


def _outbound_target() -> tuple[str, int, socket.socket | None]:
    """A non-loopback TCP listener on this host if there is one (hermetic), else TEST-NET-1 (RFC 5737).

    Only EPERM counts as "denied"; a TEST-NET timeout is inconclusive and therefore a probe failure (fail closed).
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # UDP connect sends nothing; it only selects the outbound interface
            ip = s.getsockname()[0]
        if not ip.startswith("127."):
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind((ip, 0))
            srv.listen(8)
            return ip, srv.getsockname()[1], srv
    except OSError:
        pass
    return "192.0.2.1", 9, None


def run_probe(
    name: str,
    profile_path: Path,
    *,
    kernel_dir: Path,
    ui_sock: Path,
    python_exe: str | None = None,
    cwd: Path | None = None,
    timeout_s: float = 20.0,
) -> ProbeReport:
    kernel_dir = Path(real_path(kernel_dir))
    target = kernel_dir / "run" / "probe-target"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch()
    listener = None
    if not _uds_listening(ui_sock):
        if ui_sock.exists():
            ui_sock.unlink()
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(ui_sock))
        listener.listen(8)
    # core may reach LAN hosts (measured SBPL "localhost" semantics, spec 02 amendment) —
    # its outbound probe must target WAN and be denied; workers are binary deny-all, LAN target stands.
    if name == "core.sb":
        host, port, net_srv = "8.8.8.8", 53, None
    else:
        host, port, net_srv = _outbound_target()
    cfg = {
        "kernel_dir": str(kernel_dir),
        "kernel_file": str(target),
        "ui_sock": real_path(ui_sock),
        "net_host": host,
        "net_port": port,
    }
    exe = real_path(python_exe or sys.executable)
    try:
        proc = subprocess.run(
            [SANDBOX_EXEC, "-f", str(profile_path), exe, "-I", "-c", PROBE_SRC, json.dumps(cfg)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            cwd=str(cwd or "/"),
            env={"PATH": "/usr/bin:/bin"},
        )
    except subprocess.TimeoutExpired:
        return ProbeReport(name, False, {}, ("probe timed out",))
    finally:
        for s in (listener, net_srv):
            if s is not None:
                s.close()
        if listener is not None:
            ui_sock.unlink(missing_ok=True)
    try:
        results = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        tail = (proc.stderr or "").strip()[-300:]
        return ProbeReport(name, False, {"started": "no"}, (f"probe process did not start: {tail}",))
    failures = tuple(f"{c}: {results.get(c, 'missing')}" for c in PROBE_CHECKS if results.get(c) != "denied")
    return ProbeReport(name, not failures, results, failures)


def _uds_listening(path: Path) -> bool:
    if not path.exists():
        return False
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(str(path))
        return True
    except OSError as e:
        return e.errno not in (errno.ECONNREFUSED, errno.ENOENT)
    finally:
        s.close()


def write_profile(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return path
