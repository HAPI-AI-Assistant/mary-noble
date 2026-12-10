"""VOI-T06: every kernel error speaks a plain user_message, never traceback text.

The voice path may only ever speak `user_message` (ARC-041/VOI-051). This test pins
the kernel-side guarantee: every error code in the closed set serializes with a
plain-language user message containing no technical internals.
"""

from kernel.errors import CODES, KernelError

TRACEBACK_MARKERS = ("Traceback", 'File "', "line ", "Exception", "raise ", "0x", "__")


def test_every_error_code_has_plain_user_message():
    assert CODES, "closed error set must not be empty"
    for code in sorted(CODES):
        err = KernelError(code, "internal technical detail for logs")
        obj = err.to_object()
        msg = obj.get("user_message")
        assert isinstance(msg, str) and msg.strip(), f"{code}: missing user_message"
        for marker in TRACEBACK_MARKERS:
            assert marker not in msg, f"{code}: user_message contains technical artifact {marker!r}: {msg!r}"
        assert len(msg) < 200, f"{code}: user_message too long to speak comfortably"


def test_traceback_internals_never_leak_into_user_message():
    ugly = 'Traceback (most recent call last):\n  File "kernel/x.py", line 42\nValueError: boom'
    for code in sorted(CODES):
        err = KernelError(code, ugly)
        msg = err.to_object()["user_message"]
        assert "Traceback" not in msg and "ValueError" not in msg, f"{code}: internals leaked: {msg!r}"
