import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { KuiClient, FrameParser, encodeFrame } from "../kui-client.js";

const pendingRequest = {
  id: "apr_1",
  nonce: "nonce-1",
  payload_hash: "hash-1",
  tier: "T1",
  channels_allowed: ["hud", "cli"],
};

class FakeSocket extends EventEmitter {
  constructor() {
    super();
    this.requests = [];
    this.parser = new FrameParser((msg) => this.handle(msg));
    queueMicrotask(() => this.emit("connect"));
  }
  write(frame) {
    this.parser.push(frame);
    return true;
  }
  end() { this.emit("close"); }
  respond(id, result) { this.emit("data", encodeFrame({ jsonrpc: "2.0", id, result })); }
  handle(msg) {
    this.requests.push(msg);
    if (msg.method === "session.hello") this.respond(msg.id, { ok: true });
    if (msg.method === "approval.list_pending") this.respond(msg.id, { pending: [pendingRequest] });
    if (msg.method === "approval.respond") this.respond(msg.id, { ok: true });
  }
}

test("SHL-T03: HUD decision is rebound to fresh kernel nonce/hash and channel hud", async () => {
  const socket = new FakeSocket();
  const client = new KuiClient({ token: "ui-token", socketFactory: () => socket });
  const result = await client.respondToApproval({ id: "apr_1" }, "approve", { reason: "ok", decidedBy: "adam" });
  assert.deepEqual(result, { ok: true });
  const respond = socket.requests.find((r) => r.method === "approval.respond");
  assert.equal(respond.params.approval_id, "apr_1");
  assert.equal(respond.params.nonce, "nonce-1");
  assert.equal(respond.params.payload_hash, "hash-1");
  assert.equal(respond.params.channel, "hud");
  assert.equal(respond.params.decision, "approve");
});

test("KUI client refuses a decision when the request is no longer pending", async () => {
  class EmptySocket extends FakeSocket {
    handle(msg) {
      this.requests.push(msg);
      if (msg.method === "session.hello") this.respond(msg.id, { ok: true });
      if (msg.method === "approval.list_pending") this.respond(msg.id, { pending: [] });
    }
  }
  const client = new KuiClient({ token: "ui-token", socketFactory: () => new EmptySocket() });
  await assert.rejects(() => client.respondToApproval({ id: "apr_gone" }, "approve"), /not waiting/);
});
