"""KER-T02: matcher corpus (globs, constraints, missing pointers) and the KER-032 ≥95% branch-coverage gate."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kernel.policy import matchers as m

CORPUS = json.loads((Path(__file__).with_name("matcher_corpus.json")).read_text(encoding="utf-8"))
REPO = Path(__file__).resolve().parents[2]


def _ids(cases):
    return [json.dumps(c)[:80] for c in cases]


def test_corpus_has_at_least_200_cases():
    assert sum(len(v) for k, v in CORPUS.items() if not k.startswith("_")) >= 200


@pytest.mark.parametrize(("pattern", "cap", "expected"), CORPUS["glob"], ids=_ids(CORPUS["glob"]))
def test_glob(pattern, cap, expected):
    assert m.glob_match(pattern, cap) is expected


@pytest.mark.parametrize(("pattern", "expected"), CORPUS["glob_valid"], ids=_ids(CORPUS["glob_valid"]))
def test_glob_validity(pattern, expected):
    assert m.is_valid_glob(pattern) is expected


@pytest.mark.parametrize(("a", "b", "expected"), CORPUS["overlap"], ids=_ids(CORPUS["overlap"]))
def test_overlap(a, b, expected):
    assert m.globs_overlap(a, b) is expected


@pytest.mark.parametrize(("doc", "pointer", "expected"), CORPUS["pointer"], ids=_ids(CORPUS["pointer"]))
def test_pointer(doc, pointer, expected):
    got = m.resolve_pointer(doc, pointer)
    if expected == "$MISSING":
        assert got is m.MISSING
    else:
        assert m.json_equal(got, expected)


@pytest.mark.parametrize(("constraint", "args", "expected"), CORPUS["constraints"], ids=_ids(CORPUS["constraints"]))
def test_constraint(constraint, args, expected):
    assert m.eval_constraint(constraint, args) is expected


@pytest.mark.parametrize(("cs", "args", "expected"), CORPUS["constraint_lists"], ids=_ids(CORPUS["constraint_lists"]))
def test_constraint_list(cs, args, expected):
    assert m.all_constraints_match(cs, args) is expected


def test_json_equal_rejects_non_json_values():
    assert not m.json_equal(object(), object())
    assert not m.json_equal({1, 2}, {1, 2})


@pytest.mark.skipif(os.environ.get("MN_COVERAGE_CHILD") == "1", reason="already inside the coverage run")
def test_ker_032_branch_coverage_at_least_95_percent(tmp_path):
    data, report = tmp_path / ".coverage", tmp_path / "cov.json"
    env = {**os.environ, "MN_COVERAGE_CHILD": "1", "COVERAGE_FILE": str(data)}
    target = "kernel/policy/matchers.py"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            f"--include={target}",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            str(Path(__file__)),
        ],
        cwd=REPO,
        env=env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [sys.executable, "-m", "coverage", "json", "-o", str(report)],
        cwd=REPO,
        env=env,
        check=True,
        capture_output=True,
    )
    files = json.loads(report.read_text())["files"]
    pct = files[target]["summary"]["percent_covered"]
    assert pct >= 95.0, f"matchers branch coverage {pct:.1f}% < 95% (KER-032)"
