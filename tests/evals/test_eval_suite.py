"""QUA-T01: the golden eval suite passes against the reference implementation."""

import asyncio
from pathlib import Path

import pytest

from evals.runner import run_scenario

SCENARIOS = sorted((Path(__file__).resolve().parents[2] / "evals" / "scenarios").glob("ev_*.yaml"))
GOLDEN = [p for p in SCENARIOS if "planner_semantic" not in p.name]


@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: p.stem)
def test_golden_eval_scenario(path):
    result = asyncio.run(run_scenario(path))
    failures = [f"{c.name}: {c.detail}" for c in result.checks if not c.passed]
    assert result.status == "pass", "\n".join(failures) or result.evidence.get("traceback", "eval failed")
