#!/usr/bin/env python3
"""Fake face-helper for hermetic tests/evals: framed JSON-RPC over inherited socketpair fds.

Implements just enough of the helper act-channel protocol (spec/05 §3.1): helper.ready,
helper.configure, and an in-memory EventKit stand-in for eventkit.read/write with the same
ops and response shapes as the real Swift store. Never touches macOS, TCC, or real calendars.
"""

import json
import socket
import struct
import sys
import threading
import uuid


def _read_exactly(sock_file, n):
    """Unbuffered socket files may short-read; loop until exactly n bytes or EOF."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock_file.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return bytes(buf)


def read_frame(sock_file):
    header = _read_exactly(sock_file, 4)
    if header is None:
        return None
    (length,) = struct.unpack(">I", header)
    return _read_exactly(sock_file, length)


def write_frame(sock_file, obj, lock):
    body = json.dumps(obj, separators=(",", ":")).encode()
    with lock:
        sock_file.write(struct.pack(">I", len(body)) + body)
        sock_file.flush()


class Store:
    """In-memory EventKit twin: same op names, same response keys as EventKitStore.swift."""

    def __init__(self):
        self.events = {}
        self.seq = 0

    def write(self, p):
        op = p.get("op")
        if op == "create_event":
            self.seq += 1
            eid = f"EK-FAKE-{self.seq}-{uuid.uuid4().hex[:6]}"
            self.events[eid] = {
                "id": eid,
                "calendar": p["calendar"],
                "title": p["title"],
                "start": p["start"],
                "end": p["end"],
                "all_day": bool(p.get("all_day", False)),
                "location": p.get("location"),
                "has_invitees": bool(p.get("has_invitees", False)),
            }
            return {"id": eid, "created": True}
        if op == "move_event":
            ev = self.events.get(p["id"])
            if ev is None:
                raise ValueError("no such event")
            before = {"start": ev["start"], "end": ev["end"]}
            ev["start"], ev["end"] = p["start"], p["end"]
            return {"id": p["id"], "moved": True, "before": before}
        if op == "delete_event":
            ev = self.events.pop(p["id"], None)
            if ev is None:
                raise ValueError("no such event")
            return {"id": p["id"], "deleted": True, "snapshot": dict(ev)}
        raise ValueError(f"unknown eventkit.write op {op!r}")

    def read(self, p):
        if p.get("kind") == "calendars":
            return {"calendars": [{"id": "fake-cal", "title": "Personal", "writable": True}]}
        if p.get("kind") == "events":
            return {"events": sorted(self.events.values(), key=lambda e: e["start"])}
        if p.get("kind") == "event":
            ev = self.events.get(p.get("id"))
            if ev is None:
                raise ValueError("no such event")
            return {"event": dict(ev)}
        raise ValueError("kind must be calendars|events|event")


def serve_act(fd):
    sock = socket.socket(fileno=fd)
    f = sock.makefile("rwb", buffering=0)
    lock = threading.Lock()
    write_frame(f, {"jsonrpc": "2.0", "method": "helper.ready", "params": {"version": "fake-0.1"}}, lock)
    store = Store()
    while True:
        frame = read_frame(f)
        if frame is None:
            return
        try:
            msg = json.loads(frame)
        except ValueError:
            continue
        if "id" not in msg:
            continue
        method, params = msg.get("method"), msg.get("params") or {}
        try:
            if method == "helper.configure":
                result = {"ok": True}
            elif method == "eventkit.write":
                result = store.write(params)
            elif method == "eventkit.read":
                result = store.read(params)
            elif method == "helper.status":
                result = {"version": "fake-0.1", "senses": "off"}
            else:
                raise ValueError(f"unknown method {method!r}")
            write_frame(f, {"jsonrpc": "2.0", "id": msg["id"], "result": result}, lock)
        except Exception as e:
            write_frame(
                f,
                {
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "error": {"code": -32000, "message": str(e), "data": {"code": "cap.failed"}},
                },
                lock,
            )


def main():
    args = sys.argv[1:]
    act_fd = int(args[args.index("--act-fd") + 1])
    threads = [threading.Thread(target=serve_act, args=(act_fd,), daemon=True)]
    # the read channel fd is accepted but unused: kernel tests never push context through it
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
