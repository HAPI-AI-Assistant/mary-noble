"""P0.10 static shell serving on the bus origin (ARC-022, spec/00 §6.3, SHL-T06/T10)."""

import asyncio
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from core.bus import PROTOCOL, BusServer
from tests.core.test_bus import hello_payload


def run(coro):
    return asyncio.run(coro)


def fetch(url: str):
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


async def http_get(url: str):
    return await asyncio.to_thread(fetch, url)


async def http_status(url: str) -> int:
    status, _body, _headers = await http_get(url)
    return status


async def started_bus(static_root: Path) -> BusServer:
    bus = BusServer(token="abc123", port=0, hello=hello_payload(), static_root=static_root)
    await bus.start()
    return bus


def test_static_shell_served_with_no_cache_csp_and_nosniff(tmp_path):
    async def body():
        root = tmp_path / "renderer"
        root.mkdir()
        (root / "index.html").write_text("<html>local shell</html>", encoding="utf-8")
        bus = await started_bus(root)
        try:
            url = f"http://127.0.0.1:{bus.port}/index.html"
            status, body_bytes, headers = await http_get(url)
            assert status == 200
            assert body_bytes == b"<html>local shell</html>"
            assert headers["Cache-Control"] == "no-cache"
            assert "default-src 'self'" in headers["Content-Security-Policy"]
            assert "object-src 'none'" in headers["Content-Security-Policy"]
            assert headers["X-Content-Type-Options"] == "nosniff"
        finally:
            await bus.close()

    run(body())


def test_static_traversal_hidden_and_unknown_suffix_rejected(tmp_path):
    async def body():
        root = tmp_path / "renderer"
        root.mkdir()
        outside = tmp_path / "secret.txt"
        outside.write_text("secret", encoding="utf-8")
        (root / ".hidden").write_text("hidden", encoding="utf-8")
        (root / "x.exe").write_bytes(b"no")
        (root / "link.txt").symlink_to(outside)
        bus = await started_bus(root)
        try:
            base = f"http://127.0.0.1:{bus.port}"
            assert await http_status(f"{base}/../secret.txt") in {403, 404}
            assert await http_status(f"{base}/%2e%2e/secret.txt") in {403, 404}
            assert await http_status(f"{base}/.hidden") == 404
            assert await http_status(f"{base}/x.exe") == 404
            assert await http_status(f"{base}/link.txt") in {403, 404}
        finally:
            await bus.close()

    run(body())


def test_healthz_and_own_origin_websocket_accepted(tmp_path):
    async def body():
        root = tmp_path / "renderer"
        root.mkdir()
        (root / "index.html").write_text("ok", encoding="utf-8")
        bus = await started_bus(root)
        try:
            base = f"http://127.0.0.1:{bus.port}"
            status, health_body, _headers = await http_get(f"{base}/healthz")
            assert status == 200
            assert json.loads(health_body)["ok"] is True
            uri = f"ws://127.0.0.1:{bus.port}/bus"
            async with connect(
                uri,
                subprotocols=[PROTOCOL, "token.abc123"],
                additional_headers={"Origin": base},
            ) as ws:
                assert json.loads(await ws.recv())["topic"] == "system.hello"
            with pytest.raises(InvalidStatus, match="403"):
                async with connect(
                    uri,
                    subprotocols=[PROTOCOL, "token.abc123"],
                    additional_headers={"Origin": "https://evil.example"},
                ):
                    pass
        finally:
            await bus.close()

    run(body())
