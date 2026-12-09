import asyncio
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("hud_run", Path(__file__).parents[1] / "run.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Ctx:
    dry_run = False

    def dry_run_summary(self, text):
        self.summary = text


def run(args):
    return asyncio.run(mod.run(Ctx(), args))["command"]


def test_legacy_alias_canonicalizes():
    assert run({"action": "close_hud", "reason": "done"}) == {"action": "hide", "reason": "done"}
    assert run({"action": "expand"}) == {"action": "set_mode", "mode": "expanded"}


def test_move_exactly_one_form():
    assert run({"action": "move", "preset": "bottom-right"}) == {"action": "move", "preset": "bottom_right"}
    assert run({"action": "move", "preset": "center", "dx": 1}) == {"action": "none"}
    assert run({"action": "move", "dx": 0, "dy": 0}) == {"action": "none"}


def test_bounds_and_reason():
    assert run({"action": "move", "x": 20.4, "y": 30.6})["x"] == 20
    assert run({"action": "move", "x": 99999, "y": 1}) == {"action": "none"}
