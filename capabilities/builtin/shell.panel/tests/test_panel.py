import asyncio
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("panel_run", Path(__file__).parents[1] / "run.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Ctx:
    dry_run = False

    def dry_run_summary(self, text):
        self.summary = text


def run(args):
    return asyncio.run(mod.run(Ctx(), args))["command"]


def test_legacy_alias_canonicalizes():
    assert run({"action": "browse", "url": "https://example.com"}) == {"action": "open", "url": "https://example.com"}
    assert run({"action": "expand"}) == {"action": "set_mode", "mode": "expanded"}
    assert run({"action": "goto", "url": "https://x.hu"})["action"] == "navigate"


def test_open_requires_url_or_query():
    assert run({"action": "open", "url": "https://example.com"})["action"] == "open"
    assert run({"action": "open", "q": "lofi beats"}) == {"action": "open", "q": "lofi beats"}
    assert run({"action": "open"}) == {"action": "none"}
    assert run({"action": "open", "url": "notaurl"}) == {"action": "none"}
    assert run({"action": "open", "url": "example.com"}) == {"action": "open", "url": "https://example.com"}
    assert run({"action": "open", "url": "javascript:alert(1)"}) == {"action": "none"}


def test_id_and_mode_validation():
    assert run({"action": "close", "id": "W3"}) == {"action": "close", "id": "w3"}
    assert run({"action": "close", "id": "bad id!!"}) == {"action": "close"}  # unclean id dropped, not fatal
    assert run({"action": "set_mode", "mode": "console"}) == {"action": "set_mode", "mode": "expanded"}
    assert run({"action": "set_mode", "mode": "weird"}) == {"action": "none"}


def test_reason_bounded_and_list():
    assert run({"action": "list"}) == {"action": "list"}
    out = run({"action": "close", "reason": "x" * 200})
    assert len(out["reason"]) == 120


def test_unknown_action_is_none():
    assert run({"action": "destroy"}) == {"action": "none"}
    assert run({"action": ""}) == {"action": "none"}
    assert run({}) == {"action": "none"}
