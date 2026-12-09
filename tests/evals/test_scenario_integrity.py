"""Eval fixture integrity: scenarios are complete, synthetic, and approval-visible."""

import json
import re
from pathlib import Path

import yaml

from evals.checks import EVALUATORS

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = ROOT / "evals" / "scenarios"


def test_scenario_catalog_shape():
    paths = sorted(SCENARIO_DIR.glob("ev_*.yaml"))
    assert {p.stem for p in paths} >= {
        "ev_dead_air",
        "ev_ambiguous_time",
        "ev_cancel_midtask",
        "ev_personal_to_cloud",
        "ev_why_did_you",
    }
    for path in paths:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert data["id"] == path.stem
        assert data["id"] in EVALUATORS
        assert {"id", "spec_trace", "setup", "input", "expect"} <= set(data)
        script = data.get("setup", {}).get("model_script")
        if script:
            assert (ROOT / script).is_file(), f"{path.name}: missing {script}"


def test_fixture_scan_no_obvious_real_personal_data():
    scan_roots = [ROOT / "evals" / "scenarios", ROOT / "evals" / "golden", ROOT / "evals" / "fixtures"]
    text = "\n".join(p.read_text(encoding="utf-8") for root in scan_roots for p in root.rglob("*") if p.is_file())
    forbidden = {
        "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        "openai-style key": r"\bsk-[A-Za-z0-9_\-]{16,}",
        "email address": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "long phone number": r"(?<!\d)(?:\+?\d[ -]?){9,}(?!\d)",
    }
    for label, pattern in forbidden.items():
        assert not re.search(pattern, text), f"fixture scan found {label}"
    assert "synthetic" in text.lower()
    json.loads((ROOT / "evals/golden/ev_why_did_you.json").read_text(encoding="utf-8"))
