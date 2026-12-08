"""Framed JSON-RPC (spec/00 §8) and per-channel ACLs (ARC-031)."""

from __future__ import annotations

import asyncio
import json
import struct

import pytest

from kernel.errors import KernelError
from kernel.rpc import (
    K_CORE,
    KUI,
    MAX_FRAME,
    Connection,
    FrameError,
    Method,
    RpcServer,
    encode_frame,
    read_frame,
)


def run(coro):
    return asyncio.run(coro)


def _reader(data: bytes) -> asyncio.StreamReader:
    r = asyncio.StreamReader()  # call inside a running loop
    r.feed_data(data)
    r.feed_eof()
    return r


def test_frame_round_trip_and_eof():
    async def body():
        r = _reader(encode_frame({"a": "ü"}) + encode_frame([1, 2]))
        assert json.loads(await read_frame(r)) == {"a": "ü"}
        assert json.loads(await read_frame(r)) == [1, 2]
        assert await read_frame(r) is None

    run(body())


@pytest.mark.parametrize("data", [b"\x00\x00", struct.pack(">I", 10) + b"short", struct.pack(">I", MAX_FRAME + 1)])
def test_bad_frames_raise(data):
    async def body():
        return await read_frame(_reader(data))

    with pytest.raises(FrameError):
        run(body())


class _W:
    def write(self, data): ...

    async def drain(self): ...


def _server() -> RpcServer:
    async def echo(params, conn):
        return {"echo": params, "channel": conn.channel}

    async def boom(params, conn):
        raise KernelError("cap.failed", "boom")

    return RpcServer(
        {
            "session.hello": Method(echo, frozenset({K_CORE, KUI})),
            "echo": Method(echo, frozenset({K_CORE, KUI})),
            "approval.respond": Method(echo, frozenset({KUI})),
            "typed": Method(echo, frozenset({K_CORE}), params_schema="approval_decision"),
            "boom": Method(boom, frozenset({K_CORE})),
        },
        ui_token=lambda: "t" * 64,
    )


def _call(server, conn, msg) -> dict | None:
    raw = msg if isinstance(msg, bytes) else json.dumps(msg).encode()
    return run(server.dispatch(raw, conn))


def _req(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def test_acl_core_can_never_call_approval_respond():
    s, conn = _server(), Connection(K_CORE, _W(), authenticated=True)
    resp = _call(s, conn, _req("approval.respond"))
    assert resp["error"]["data"]["code"] == "policy.denied"


def test_kui_requires_hello_with_token_first():
    s, conn = _server(), Connection(KUI, _W())
    assert _call(s, conn, _req("echo"))["error"]["data"]["code"] == "policy.denied"
    assert _call(s, conn, _req("session.hello", {"token": "x" * 64}))["error"]["data"]["code"] == "policy.denied"
    assert not conn.authenticated
    assert _call(s, conn, _req("session.hello", {"token": "t" * 64}))["result"]["channel"] == KUI
    assert _call(s, conn, _req("approval.respond", {"x": 1}))["result"]["echo"] == {"x": 1}


def test_protocol_errors():
    s, conn = _server(), Connection(K_CORE, _W(), authenticated=True)
    assert _call(s, conn, b"{not json")["error"]["code"] == -32700
    assert _call(s, conn, {"id": 1, "method": "echo"})["error"]["code"] == -32600
    assert _call(s, conn, _req("nope"))["error"]["code"] == -32601
    assert _call(s, conn, {"jsonrpc": "2.0", "method": "echo"}) is None  # notification: no response


def test_params_are_schema_validated_never_crash():
    s, conn = _server(), Connection(K_CORE, _W(), authenticated=True)
    resp = _call(s, conn, _req("typed", {"approval_id": 3}))
    assert resp["error"]["data"]["code"] == "schema.invalid"


def test_kernel_errors_carry_error_object():
    s, conn = _server(), Connection(K_CORE, _W(), authenticated=True)
    err = _call(s, conn, _req("boom"))["error"]
    assert err["code"] == -32000
    assert err["data"] == {
        "code": "cap.failed",
        "message": "boom",
        "retryable": False,
        "user_message": "That didn't work.",
    }


def test_unknown_error_codes_are_refused():
    with pytest.raises(ValueError):
        KernelError("made.up", "x")
