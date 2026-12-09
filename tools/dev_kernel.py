"""Development kernel daemon for the P0.10 shell slice.

This is not the production launcher (launchd owns that later). It boots the real kernel,
lets the kernel supervise the real sandboxed core, and keeps every runtime artifact inside
the repo's `.runtime/dev` tree unless explicitly overridden.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from spec_blocks import blocks_of  # noqa: E402

from kernel.kernel import Kernel, KernelPaths  # noqa: E402


def prepare_paths(runtime: Path, repo: Path) -> KernelPaths:
    root = runtime / "FACE-Kernel"
    face_data = runtime / "FACE"
    vault = runtime / "vault"
    work = runtime / "work"
    caps = runtime / "capabilities"
    for d in (root / "policy", face_data, vault, work, caps):
        d.mkdir(parents=True, exist_ok=True)
    policy = root / "policy" / "policy.toml"
    spec_policy = blocks_of("toml")["policy"].body
    if not policy.exists():
        policy.write_text(spec_policy, encoding="utf-8")
    elif 'name         = "shell"' not in policy.read_text(encoding="utf-8"):
        # Dev-runtime migration for pre-P0.11 state. If the file is the untouched previous
        # default, replace it wholesale so meta.version remains coherent. If the user edited
        # it, add only the approved shell domain and never overwrite narrower local edits.
        text = policy.read_text(encoding="utf-8")
        block_start = spec_policy.index('[[domain]]\nname         = "shell"')
        block_end = spec_policy.index("[[domain]]", block_start + 1)
        block = spec_policy[block_start:block_end]
        previous_default = spec_policy.replace(block, "")
        previous_default = previous_default.replace(
            'version        = "pol_01M9C414H6K1GF6PB5SKNPPSM6"', 'version        = "pol_01JEXAMPXE000000000000000E"'
        )
        previous_default = previous_default.replace(
            'updated_at     = "2026-12-09T00:42:33.000Z"', 'updated_at     = "2026-12-03T13:00:00.000Z"'
        )
        if text == previous_default:
            policy.write_text(spec_policy, encoding="utf-8")
        else:
            marker = '[[domain]]\nname         = "mail"'
            if marker in text:
                text = text.replace(marker, block + marker, 1)
            else:
                text = text.rstrip() + "\n\n" + block
            policy.write_text(text, encoding="utf-8")
    shutil.copytree(repo / "capabilities", caps, dirs_exist_ok=True)
    return KernelPaths(root=root, capabilities=caps, repo=repo, face_data=face_data, vault=vault, work_root=work)


async def amain(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runtime",
        type=Path,
        default=Path.home() / "Library" / "Application Support" / "MaryNobleDev",
        help="persistent dev runtime; default stays short enough for macOS unix sockets",
    )
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--bus-port", type=int, default=int(os.environ.get("FACE_BUS_PORT", "8000")))
    parser.add_argument("--probes", action="store_true", help="run sandbox probes (slower; off for shell development)")
    args = parser.parse_args(argv)

    runtime = args.runtime.expanduser().resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    ui_sock = runtime / "FACE-Kernel" / "run" / "kernel-ui.sock"
    if len(str(ui_sock)) >= 100:
        raise SystemExit(f"runtime path too long for a macOS unix socket: {ui_sock} (use a shorter --runtime)")
    paths = prepare_paths(runtime, args.repo.resolve())
    kernel = Kernel(paths, run_probes=args.probes, spawn_core=True, bus_port=args.bus_port, python_exe=sys.executable)
    await kernel.start()

    run_dir = runtime / "run"
    run_dir.mkdir(exist_ok=True)
    readiness = {
        "pid": os.getpid(),
        "started_at": time.time(),
        "bus_port": args.bus_port,
        "kernel_dir": str(paths.root),
        "face_data": str(paths.face_data),
        "voice": "off" if os.environ.get("FACE_VOICE_OFF") == "1" else "on",
    }
    (run_dir / "dev-kernel.json").write_text(json.dumps(readiness, indent=2), encoding="utf-8")
    print(f"dev kernel up: bus 127.0.0.1:{args.bus_port}, runtime {runtime}", flush=True)

    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stopping.set)
        except NotImplementedError:
            pass
    try:
        await stopping.wait()
    finally:
        await kernel.stop()
        (run_dir / "dev-kernel.json").unlink(missing_ok=True)
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(amain(sys.argv[1:])))


if __name__ == "__main__":
    main()
