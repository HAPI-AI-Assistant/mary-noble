import test from "node:test";
import assert from "node:assert/strict";
import { BusClient } from "../renderer/bus-client.mjs";

class FakeWS {
  static sockets = [];
  constructor(url, protocols) {
    this.url = url;
    this.protocols = protocols;
    this.readyState = 0;
    this.sent = [];
    FakeWS.sockets.push(this);
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  send(raw) { this.sent.push(JSON.parse(raw)); }
  receive(obj) { this.onmessage?.({ data: JSON.stringify(obj) }); }
  close() {
    this.readyState = 3;
    this.onclose?.({ code: 1006, reason: "test close" });
  }
}

function harness() {
  FakeWS.sockets = [];
  const timers = [];
  const events = [];
  const states = [];
  const client = new BusClient({
    url: "ws://127.0.0.1:8000/bus",
    token: "abc",
    wsFactory: (url, protocols) => new FakeWS(url, protocols),
    onEvent: (e) => events.push(e),
    onState: (s) => states.push(s),
    setTimeoutFn: (fn, ms) => (timers.push({ fn, ms }), timers.length),
    clearTimeoutFn: () => {},
  });
  return { client, timers, events, states };
}

test("SHL-T02: reconnect syncs from last seq and deduplicates replay/live events", () => {
  const { client, timers, events } = harness();
  client.connect();
  const ws1 = FakeWS.sockets[0];
  assert.deepEqual(ws1.protocols, ["face.bus.v1", "token.abc"]);
  ws1.open();
  assert.equal(ws1.sent[0].name, "sync");
  assert.equal(ws1.sent[0].data.since_seq, 0);

  const event = { v: 1, kind: "event", id: "evt_1", seq: 1, ts: "t", topic: "turn.say", data: { text: "hello" } };
  ws1.receive(event);
  ws1.receive(event);
  assert.equal(events.length, 1, "duplicate seq/id is swallowed");

  ws1.close();
  assert.equal(timers.length, 1, "reconnect scheduled");
  timers[0].fn();
  const ws2 = FakeWS.sockets[1];
  ws2.open();
  assert.equal(ws2.sent[0].name, "sync");
  assert.equal(ws2.sent[0].data.since_seq, 1, "ARC-025 resume token is last accepted seq");
});

test("bus client rejects commands while offline", async () => {
  const { client } = harness();
  await assert.rejects(() => client.sendUserText("hello"), /not connected/);
});
