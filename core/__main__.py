"""`python -m core` — child-process entrypoint used by the kernel supervisor."""

from __future__ import annotations

import argparse
from pathlib import Path

from core.app import run_core


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--face-data", type=Path, required=True)
    p.add_argument("--bus-port", type=int, default=8000)
    p.add_argument(
        "--dev-open-bus",
        action="store_true",
        help="loopback-only development bypass; never settable at runtime",
    )
    args = p.parse_args()
    run_core(face_data=args.face_data, bus_port=args.bus_port, dev_open_bus=args.dev_open_bus)


if __name__ == "__main__":
    main()
