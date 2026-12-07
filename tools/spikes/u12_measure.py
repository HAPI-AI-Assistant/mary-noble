"""U12 spike measurements: security-CLI path (A) vs signed Swift broker (B). Synthetic canary values only.

    python tools/spikes/u12_measure.py [--out results.json] [--rounds 20] [--prompt-probe]

Uses a throwaway keychain under /tmp unless --default-keychain is given (then it writes and deletes items named
ai.face.secrets.u12_probe_* in your default keychain). --prompt-probe tries a cross-binary read that may put a
Keychain dialog on screen; it is killed after 8 s and counted as "blocked (prompt or hang)".
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from kernel.secrets import ACCOUNT, SERVICE_PREFIX, HelperBrokerStore, SecurityCliStore  # noqa: E402

BROKER_PKG = ROOT / "helpers" / "macos" / "keychain-broker"
CANARY = "FAKE-u12-canary-0123456789abcdef"


def sh(*argv: str, timeout: float = 30, **kw) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False, **kw)


def build(config: str) -> Path:
    sh("swift", "build", "-c", config, "--package-path", str(BROKER_PKG), timeout=600).check_returncode()
    out = sh("swift", "build", "-c", config, "--package-path", str(BROKER_PKG), "--show-bin-path").stdout.strip()
    return Path(out) / "face-keychain-broker"


def timed(fn, rounds: int) -> dict:
    samples = []
    for _ in range(rounds):
        t = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t) * 1000)
    samples.sort()
    return {
        "median_ms": round(statistics.median(samples), 2),
        "p95_ms": round(samples[int(0.95 * (len(samples) - 1))], 2),
    }


def acl_apps(keychain: Path | None, name: str) -> list[str]:
    """Apps trusted by the item's ACL entry that authorizes `decrypt` (i.e. reading the secret)."""
    dump = sh("security", "dump-keychain", "-a", *([str(keychain)] if keychain else [])).stdout
    parts = dump.split(f'"svce"<blob>="{SERVICE_PREFIX}{name}"', 1)
    if len(parts) < 2:
        return []
    entries = re.split(r"entry \d+:", parts[1].split("keychain:", 1)[0])
    decrypt = next((e for e in entries if "decrypt" in e), "")
    return re.findall(r"^\s+\d+: (.+)$", decrypt, flags=re.M)


def cross_read(argv: list[str], timeout: float = 8) -> str:
    try:
        p = sh(*argv, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"blocked (prompt or hang; killed after {timeout:.0f}s)"
    return "read the value" if CANARY in p.stdout else f"refused (exit {p.returncode}: {p.stderr.strip()[:120]})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--default-keychain", action="store_true")
    ap.add_argument("--prompt-probe", action="store_true")
    a = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="u12-", dir="/tmp")).resolve()
    keychain = None if a.default_keychain else tmp / "u12.keychain-db"
    if keychain:
        sh("security", "create-keychain", "-p", "u12-spike", str(keychain)).check_returncode()
        sh("security", "unlock-keychain", "-p", "u12-spike", str(keychain)).check_returncode()
        sh("security", "set-keychain-settings", str(keychain)).check_returncode()  # no auto-lock
    debug_bin, release_bin = build("debug"), build("release")
    r: dict = {
        "macos": platform.mac_ver()[0],
        "machine": platform.machine(),
        "keychain": str(keychain) if keychain else "default",
        "broker_signature": sh("codesign", "-dvv", str(debug_bin)).stderr.strip().splitlines()[1:4],
        "broker_designated_requirement": sh("codesign", "-dr", "-", str(debug_bin)).stdout.strip(),
    }
    a_store, b_store = SecurityCliStore(keychain), HelperBrokerStore(debug_bin, keychain)
    try:
        # latency
        for label, st, name in (("A_security_cli", a_store, "u12_probe_a"), ("B_swift_broker", b_store, "u12_probe_b")):
            st.set(name, CANARY)
            r[label] = {
                "set": timed(lambda st=st, name=name: st.set(name, CANARY), a.rounds),
                "get": timed(lambda st=st, name=name: st.get(name), a.rounds),
                "acl_trusted_apps": acl_apps(keychain, name),
            }
        b_store.close()
        cold = HelperBrokerStore(debug_bin, keychain)
        r["B_swift_broker"]["first_get_including_spawn"] = timed(lambda: cold.get("u12_probe_b"), 1)
        cold.close()
        # who else can read? (an arbitrary user process == anything that can exec /usr/bin/security)
        kc = [str(keychain)] if keychain else []
        r["A_item_read_by_unrelated_process"] = cross_read(
            [
                sys.executable,
                "-c",
                "import subprocess,sys; subprocess.run(sys.argv[1:])",
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                SERVICE_PREFIX + "u12_probe_a",
                "-a",
                ACCOUNT,
                "-w",
                *kc,
            ]
        )
        b_other = HelperBrokerStore(release_bin, keychain)
        try:
            b_other.get("u12_probe_b")
            r["B_item_read_after_rebuild"] = "read the value"
        except Exception as e:
            r["B_item_read_after_rebuild"] = f"refused ({e})"
        b_other.close()
        if a.prompt_probe:
            r["B_item_read_via_security_cli"] = cross_read(
                ["security", "find-generic-password", "-s", SERVICE_PREFIX + "u12_probe_b", "-a", ACCOUNT, "-w", *kc]
            )
        dp = HelperBrokerStore(debug_bin, keychain)
        r["B_data_protection_keychain_probe"] = dp.call("broker.probe_data_protection")
        dp.close()
    finally:
        cleanup = HelperBrokerStore(debug_bin, keychain)
        for st, name in ((a_store, "u12_probe_a"), (cleanup, "u12_probe_b")):
            try:
                st.delete(name)
            except Exception:
                pass
        cleanup.close()
        if keychain:
            sh("security", "delete-keychain", str(keychain))
        shutil.rmtree(tmp, ignore_errors=True)
    text = json.dumps(r, indent=2)
    print(text)
    if a.out:
        a.out.write_text(text + "\n")


if __name__ == "__main__":
    main()
