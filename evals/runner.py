"""CLI and pytest entrypoint for the hermetic eval suite.

Usage: `.venv/bin/python -m evals.runner [evals/scenarios/*.yaml] [--write-baseline]`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import time
import traceback
from pathlib import Path
from typing import Any

import yaml

from evals.checks import EVALUATORS, Check, EvalResult
from evals.harness import REPO, HermeticHarness

RESULTS_DIR = REPO / ".runtime" / "evals"
BASELINE = REPO / "evals" / "baseline.json"


def load_scenario(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: scenario YAML must be an object")
    missing = {"id", "spec_trace", "setup", "input", "expect"} - set(data)
    if missing:
        raise ValueError(f"{path}: missing keys {sorted(missing)}")
    data["_path"] = str(path.relative_to(REPO))
    return data


def scenario_paths(args: list[str]) -> list[Path]:
    if args:
        return [(REPO / a).resolve() if not Path(a).is_absolute() else Path(a) for a in args]
    return sorted((REPO / "evals" / "scenarios").glob("*.yaml"))


def ollama_available() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=0.3):
            return True
    except OSError:
        return False


async def run_scenario(path: Path) -> EvalResult:
    started = time.perf_counter()
    scenario = load_scenario(path)
    evaluator = EVALUATORS.get(scenario["id"])
    if evaluator is None:
        result = EvalResult(scenario["id"], "fail", [Check("evaluator_exists", False, "no evaluator registered")])
    elif (
        scenario.get("mode") == "live"
        and scenario.get("setup", {}).get("use_real_local_model")
        and not ollama_available()
    ):
        result = EvalResult(
            scenario["id"], "skip", evidence={"reason": "local Ollama is not reachable on 127.0.0.1:11434"}
        )
    else:
        harness = HermeticHarness(scenario)
        try:
            await harness.start()
            result = await evaluator(harness, scenario)
        except Exception as e:
            result = EvalResult(
                scenario["id"],
                "fail",
                [Check("eval_infrastructure", False, f"{type(e).__name__}: {e}")],
                evidence={"traceback": traceback.format_exc(limit=8)},
            )
        finally:
            await harness.stop()
    result.duration_ms = int((time.perf_counter() - started) * 1000)
    write_report(result)
    return result


def write_report(result: EvalResult) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{result.id}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return path


def baseline_view(results: list[EvalResult]) -> dict[str, Any]:
    return {
        r.id: {
            "status": r.status,
            "checks": {c.name: c.passed for c in r.checks},
        }
        for r in sorted(results, key=lambda x: x.id)
        if r.status != "skip"
    }


def compare_baseline(results: list[EvalResult], baseline_path: Path = BASELINE) -> list[str]:
    if not baseline_path.exists():
        return [f"baseline missing: {baseline_path.relative_to(REPO)}"]
    old = json.loads(baseline_path.read_text(encoding="utf-8"))
    degradations: list[str] = []
    for result in results:
        before = old.get(result.id)
        if before is None:
            continue
        if before.get("status") == "pass" and result.status != "pass":
            degradations.append(f"{result.id}: status {before.get('status')} -> {result.status}")
        old_checks = before.get("checks") or {}
        current = {c.name: c.passed for c in result.checks}
        for name, was in old_checks.items():
            if was and current.get(name) is False:
                degradations.append(f"{result.id}/{name}: pass -> fail")
    return degradations


async def run_suite(paths: list[Path], *, include_live: bool = False) -> list[EvalResult]:
    results: list[EvalResult] = []
    for path in paths:
        scenario = load_scenario(path)
        if scenario.get("mode") == "live" and not include_live:
            skipped = EvalResult(scenario["id"], "skip", evidence={"reason": "live-model eval; pass --live to run"})
            results.append(skipped)
            continue
        results.append(await run_scenario(path))
    return results


def print_summary(results: list[EvalResult], regressions: list[str]) -> None:
    for result in results:
        line = f"{result.id}: {result.status} ({result.duration_ms} ms)"
        print(line)
        for c in result.checks:
            if not c.passed:
                print(f"  FAIL {c.name}: {c.detail}")
    for item in regressions:
        print(f"REGRESSION {item}")
    counts = {k: sum(1 for r in results if r.status == k) for k in ("pass", "fail", "skip")}
    print(f"evals: {counts['pass']} passed, {counts['fail']} failed, {counts['skip']} skipped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenarios", nargs="*")
    parser.add_argument("--live", action="store_true", help="include live-model scenarios")
    parser.add_argument("--write-baseline", action="store_true", help="replace evals/baseline.json with this run")
    parser.add_argument("--no-baseline", action="store_true", help="do not compare against evals/baseline.json")
    args = parser.parse_args(argv)
    results = asyncio.run(run_suite(scenario_paths(args.scenarios), include_live=args.live))
    regressions: list[str] = []
    if args.write_baseline:
        BASELINE.write_text(json.dumps(baseline_view(results), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif not args.no_baseline:
        regressions = compare_baseline([r for r in results if r.status != "skip"])
    print_summary(results, regressions)
    return 1 if regressions or any(r.status == "fail" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
