#!/usr/bin/env python3
"""PLN-T01: verify every roadmap "done when" test/eval reference resolves in the repo.

Parses the work-package tables in spec/15-roadmap-and-wbs.md, extracts requirement
test IDs (KER-T01, ARC-T12, ...), then scans tests/, evals/, shell/, helpers/, and
capabilities/ for each ID — including compressed label forms like ``KER-T10/T11``
and ranges like ``VOI-T02..05``. Exits non-zero if any referenced ID is unresolvable.

Honest scope: resolvability means the ID string appears in test/eval code. It does
not prove the test actually covers the spec behavior — that judgment is the phase
exit review's job (PLN-T02).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIXES = "KER|QUA|SEN|VOI|BRN|SHL|CAP|ARC|PLN|MIG|MEM"
SCAN_DIRS = ("tests/", "evals/", "shell/", "helpers/", "capabilities/")


def roadmap_refs() -> dict[str, list[str]]:
    """Extract test IDs from the Done-when column of each WP row in spec/15."""
    text = (ROOT / "spec/15-roadmap-and-wbs.md").read_text()
    refs: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line.startswith("| P"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        wp = cells[0].split()[0]
        done_when = cells[3]
        ids: list[str] = []
        for m in re.finditer(rf"({PREFIXES})-T(\d+)((?:/T?\d+)+)?(?:\.\.T?(\d+))?", done_when):
            base, start_s, compressed, range_end = m.group(1), m.group(2), m.group(3), m.group(4)
            width = len(start_s)
            ids.append(f"{base}-T{start_s}")
            if compressed:
                ids.extend(f"{base}-T{int(n):0{width}d}" for n in re.findall(r"\d+", compressed))
            if range_end:
                ids.extend(f"{base}-T{n:0{width}d}" for n in range(int(start_s) + 1, int(range_end) + 1))
        if ids:
            refs.setdefault(wp, []).extend(ids)
    return refs


def repo_corpus() -> str:
    corpus = ""
    for scan_dir in SCAN_DIRS:
        base = ROOT / scan_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix in {".png", ".wav", ".mp3", ".pyc"}:
                continue
            if any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(base).parts):
                continue
            try:
                corpus += path.read_text(errors="replace") + "\n"
            except OSError:
                continue
    return corpus


def expand_labels(corpus: str) -> set[str]:
    found = set()
    for m in re.finditer(rf"({PREFIXES})-T(\d+)", corpus):
        found.add(f"{m.group(1)}-T{m.group(2)}")
    for m in re.finditer(rf"({PREFIXES})-T(\d+)((?:/T?\d+)+)", corpus):
        width = len(m.group(2))
        found.update(f"{m.group(1)}-T{int(n):0{width}d}" for n in re.findall(r"\d+", m.group(3)))
    for m in re.finditer(rf"({PREFIXES})-T(\d+)\.\.T?(\d+)", corpus):
        width = len(m.group(2))
        found.update(f"{m.group(1)}-T{n:0{width}d}" for n in range(int(m.group(2)), int(m.group(3)) + 1))
    return found


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else None
    refs = roadmap_refs()
    if phase:
        refs = {wp: ids for wp, ids in refs.items() if wp.startswith(phase)}
    found = expand_labels(repo_corpus())
    missing_total = 0
    for wp in sorted(refs):
        missing = sorted(set(refs[wp]) - found)
        if missing:
            missing_total += len(missing)
            print(f"{wp}: MISSING {', '.join(missing)}")
        else:
            print(f"{wp}: all {len(set(refs[wp]))} refs resolve")
    total = sum(len(set(v)) for v in refs.values())
    scope = phase or "all phases"
    print(f"check_test_refs [{scope}]: {total} refs, {missing_total} unresolved")
    return 1 if missing_total else 0


if __name__ == "__main__":
    sys.exit(main())
