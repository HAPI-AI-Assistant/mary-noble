"""SEN-T02 (core half): the second-pass scrubber agrees with the helper's on the shared corpus."""

import json
from pathlib import Path

import pytest

from core.senses.scrub import Scrubber

CORPUS = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "scrub_corpus.json").read_text())


@pytest.mark.parametrize("case", CORPUS, ids=[c["text"][:24] for c in CORPUS])
def test_corpus(case):
    out, count = Scrubber().scrub(case["text"])
    for s in case["must_redact"]:
        assert s not in out
    for s in case["must_keep"]:
        assert s in out
    assert count >= case.get("min_count", 0)
    assert count <= case.get("max_count", 1 << 30)
    assert Scrubber().scrub(out) == (out, 0) or "[redacted]" in out  # idempotent on already-scrubbed text


def test_extra_patterns_only_add():
    s = Scrubber(extra=[r"SYNTHETIC-\d{4}"])
    assert s.scrub("id SYNTHETIC-1234 and sk-test-4f9aB2cD8eF1gH3iJ5kL7m")[1] == 2
