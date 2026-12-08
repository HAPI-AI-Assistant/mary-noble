"""VoiceLink spawn-and-pass integration — hermetic (wake_detect needs no model weights)."""

import asyncio
import sys
from pathlib import Path

from core.voice_link import VoiceLink

REPO = Path(__file__).resolve().parents[2]


def test_voice_link_spawn_and_call(tmp_path):
    async def body():
        link = VoiceLink(face_data=tmp_path, python_exe=sys.executable, repo=REPO)
        await link.start()
        try:
            assert link.available
            resp = await link.call("wake_detect", {"pcm_b64": "AA=="})
            assert resp["fired"] is False
            assert resp["engine"] == "stub"
        finally:
            await link.stop()
        assert link.proc is not None

    asyncio.run(body())


def test_voice_link_unknown_method_errors(tmp_path):
    async def body():
        link = VoiceLink(face_data=tmp_path, python_exe=sys.executable, repo=REPO)
        await link.start()
        try:
            try:
                await link.call("exec", {})
                raise AssertionError("should have raised")
            except Exception as e:
                assert "voice.unknown_method" in str(e)
        finally:
            await link.stop()

    asyncio.run(body())
