"""P0.8 voice contract tests — hermetic (no torch/kokoro/whisper needed)."""

import asyncio
import io
import itertools
import json
import random
import wave

import pytest

from voice import acklib, service, speakable, tts

# --- speakable (VOI-051) -----------------------------------------------------------------


def test_speakable_strips_traceback():
    noisy = (
        "it failed. Traceback (most recent call last):\n"
        '  File "x.py", line 1\n'
        "ValueError: boom\n"
        "your file is safe though."
    )
    out = speakable.speakable(noisy)
    assert "Traceback" not in out and "ValueError" not in out
    assert "your file is safe though." in out


def test_speakable_urls_domain_only():
    assert speakable.speakable("look at https://www.example.com/deep/path?q=1 now") == "look at example.com now"
    full = speakable.speakable("look at https://www.example.com/deep now", spell_urls=True)
    assert "https://www.example.com/deep" in full


def test_speakable_times():
    assert "3 pm" in speakable.speakable("dentist at 15:00")
    assert "3 oh 5 pm" in speakable.speakable("dentist at 15:05")
    assert "12 am" in speakable.speakable("midnight is 00:00")


def test_speakable_never_raises_on_garbage():
    assert isinstance(speakable.speakable("\x00\x01 weird \U0001f600 input"), str)


# --- split_sentences + word timings shape (VOI-T09 support) -------------------------------


def test_split_sentences():
    assert tts.split_sentences("One two. Three four! Five?  \nSix.") == ["One two.", "Three four!", "Five?", "Six."]


def test_word_times_monotonic_with_fake_tokens():
    class T:
        def __init__(self, text, start, end):
            self.text, self.start_ts, self.end_ts = text, start, end

    class Chunk:
        tokens = (T("hello", 0.0, 0.4), T("world", 0.5, 0.9))

    words, wtimes, wdurations = tts._word_times(Chunk(), offset_s=1.0)
    assert words == ["hello", "world"]
    assert wtimes == [1000, 1500]
    assert all(a < b for a, b in itertools.pairwise(wtimes))  # monotonic (VOI-T09 property)
    assert wdurations == [400, 400]


def test_voice_unavailable_is_runtime_error():
    # hermetic stand-in for the missing-deps path: once torch/kokoro ARE installed on this
    # machine, `_get_pipeline()` would download model weights — never do that in a unit test.
    assert issubclass(tts.VoiceUnavailable, RuntimeError)


# --- ack library (VOI-011, VOI-T07) --------------------------------------------------------


def test_ack_library_sizes():
    kinds = {}
    for p in acklib.PHRASES:
        kinds.setdefault(p["kind"], 0)
        kinds[p["kind"]] += 1
    assert kinds["ack"] >= 12  # VOI-011 target library size
    assert kinds["nudge"] >= 10
    assert kinds["done_notify"] >= 6
    assert kinds["error_soft"] >= 6
    ids = [p["id"] for p in acklib.PHRASES]
    assert len(ids) == len(set(ids))


def test_no_repeat_within_window():
    sel = acklib.AckSelector(rng=random.Random(42))
    for kind in acklib.KINDS:
        picks = [sel.select(kind)["id"] for _ in range(30)]
        for i in range(len(picks) - acklib.NO_REPEAT_WINDOW):
            window = picks[i : i + acklib.NO_REPEAT_WINDOW]
            assert len(window) == len(set(window)), f"{kind} repeat inside window at {i}: {picks}"


def test_select_unknown_kind_raises():
    with pytest.raises(ValueError):
        acklib.AckSelector().select("bogus")


def test_manifest_shape():
    m = acklib.manifest("af_heart", {"ack_01": 900})
    assert m["version"] == 1 and m["voice"] == "af_heart"
    p0 = next(p for p in m["phrases"] if p["id"] == "ack_01")
    assert p0["wav"] == "ack_01.wav" and p0["ms"] == 900


def _tiny_wav(ms: int = 100) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * int(24000 * ms / 1000))
    return buf.getvalue()


def test_generate_writes_manifest_and_wavs(tmp_path):
    class FakeSpeech:
        wav = _tiny_wav(250)

    m = acklib.generate(tmp_path, "af_heart", lambda text: [FakeSpeech()])
    assert (tmp_path / "manifest.json").exists()
    assert (tmp_path / "ack_01.wav").exists()
    assert m["phrases"][0]["ms"] == 250
    on_disk = json.loads((tmp_path / "manifest.json").read_text())
    assert len(on_disk["phrases"]) == len(acklib.PHRASES)


# --- service protocol ---------------------------------------------------------------------


def test_frame_roundtrip():
    obj = {"method": "synthesize", "params": {"text": "hi"}}
    frame = service.encode_frame(obj)
    assert frame[:4] == len(frame[4:]).to_bytes(4, "big")
    assert json.loads(frame[4:]) == obj


def test_unknown_method_error():
    resp = asyncio.run(service.handle({"method": "exec", "params": {}}))
    assert resp["ok"] is False
    assert resp["error"]["code"] == "voice.unknown_method"


def test_wake_detect_stub_fails_safe():
    resp = asyncio.run(service.handle({"method": "wake_detect", "params": {"pcm_b64": "AA=="}}))
    assert resp["ok"] is True
    assert resp["result"]["fired"] is False  # Phase-5 engine; never fires = nothing transcribed
