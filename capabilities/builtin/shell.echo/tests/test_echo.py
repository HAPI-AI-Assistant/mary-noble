import asyncio
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("echo_run", Path(__file__).parents[1] / "run.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Ctx:
    def __init__(self, dry=False):
        self.dry_run = dry
        self.summary = None

    def dry_run_summary(self, text):
        self.summary = text


def test_echo_roundtrip():
    assert asyncio.run(mod.run(Ctx(), {"text": "hello"})) == {"echo": "hello"}


def test_echo_dry_run_reports_summary():  # CAP-T04: dry-run creates nothing, returns summary
    ctx = Ctx(dry=True)
    assert asyncio.run(mod.run(ctx, {"text": "abc"})) == {"echo": "abc"}
    assert "would echo" in ctx.summary
