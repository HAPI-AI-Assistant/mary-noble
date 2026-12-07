"""Extract tagged fenced blocks (`<!-- kind:NAME -->` + fenced code) from spec markdown.

The spec documents are the source of truth (DAT-007); everything derived from them
(JSON schema files, generated models, SQL migrations) is produced by reading these blocks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_MODEL_SPEC = REPO_ROOT / "spec" / "01-data-model.md"

_MARKER = re.compile(r"^<!--\s*(schema|example|toml|ddl|sb):([a-z0-9_]+)\s*-->\s*$")
_FENCE_OPEN = re.compile(r"^```([a-z0-9]*)\s*$")


@dataclass(frozen=True)
class Block:
    kind: str
    name: str
    lang: str
    body: str
    line: int


def extract_blocks(path: Path = DATA_MODEL_SPEC) -> list[Block]:
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        m = _MARKER.match(lines[i].strip())
        if not m:
            i += 1
            continue
        kind, name = m.groups()
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        fence = _FENCE_OPEN.match(lines[j].strip()) if j < len(lines) else None
        if fence is None:
            raise ValueError(f"{path}:{i + 1}: marker {kind}:{name} not followed by a fenced block")
        k = j + 1
        while k < len(lines) and lines[k].strip() != "```":
            k += 1
        if k >= len(lines):
            raise ValueError(f"{path}:{j + 1}: unterminated fence for {kind}:{name}")
        blocks.append(Block(kind, name, fence.group(1), "\n".join(lines[j + 1 : k]) + "\n", i + 1))
        i = k + 1
    return blocks


def blocks_of(kind: str, path: Path = DATA_MODEL_SPEC) -> dict[str, Block]:
    out: dict[str, Block] = {}
    for b in extract_blocks(path):
        if b.kind != kind:
            continue
        if b.name in out:
            raise ValueError(f"duplicate {kind}:{b.name} at lines {out[b.name].line} and {b.line}")
        out[b.name] = b
    return out
