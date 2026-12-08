// Framed JSON-RPC client for kernel-ui.sock (spec/00 §8). CommonJS: usable from Electron main and tests.
const net = require("net");
const fs = require("fs");
const path = require("path");
const os = require("os");

const MAX_FRAME = 8 << 20;

function encodeFrame(obj) {
  const body = Buffer.from(JSON.stringify(obj), "utf8");
  if (body.length > MAX_FRAME) throw new Error("outgoing frame too large");
  const head = Buffer.alloc(4);
  head.writeUInt32BE(body.length, 0);
  return Buffer.concat([head, body]);
}

class FrameParser {
  constructor(onFrame) {
    this.buf = Buffer.alloc(0);
    this.onFrame = onFrame;
  }
  push(chunk) {
    this.buf = Buffer.concat([this.buf, chunk]);
    while (this.buf.length >= 4) {
      const len = this.buf.readUInt32BE(0);
      if (len > MAX_FRAME) throw new Error(`frame of ${len} bytes exceeds ${MAX_FRAME}`);
      if (this.buf.length < 4 + len) return;
      const body = this.buf.subarray(4, 4 + len);
      this.buf = this.buf.subarray(4 + len);
      this.onFrame(JSON.parse(body.toString("utf8")));
    }
  }
}

class KuiClient {
  constructor({ socketPath, token, socketFactory } = {}) {
    this.socketPath = socketPath;
    this.token = token;
    this.socketFactory = socketFactory || (() => net.createConnection({ path: socketPath }));
    this.nextId = 0;
    this.pending = new Map();
    this.notifications = [];
    this.socket = null;
    this.connected = false;
  }

  static fromKernelDir(kernelDir) {
    const run = path.join(kernelDir, "run");
    return new KuiClient({
      socketPath: path.join(run, "kernel-ui.sock"),
      token: fs.readFileSync(path.join(run, "ui.token"), "utf8").trim(),
    });
  }

  connect() {
    if (this.connected) return Promise.resolve();
    this.socket = this.socketFactory();
    const parser = new FrameParser((msg) => this._message(msg));
    this.socket.on("data", (chunk) => parser.push(chunk));
    this.socket.on("error", (err) => this._failAll(err));
    this.socket.on("close", () => {
      this.connected = false;
      this._failAll(new Error("KUI connection closed"));
    });
    return new Promise((resolve, reject) => {
      this.socket.once("connect", resolve);
      this.socket.once("error", reject);
    });
  }

  _message(msg) {
    if (Object.prototype.hasOwnProperty.call(msg, "id") && this.pending.has(msg.id)) {
      const { resolve, reject } = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) {
        const err = new Error(msg.error.message || "KUI error");
        err.kuiError = msg.error;
        err.code = (msg.error.data || {}).code;
        reject(err);
      } else resolve(msg.result);
      return;
    }
    if (msg.method) this.notifications.push(msg);
  }

  _failAll(err) {
    for (const { reject } of this.pending.values()) reject(err);
    this.pending.clear();
  }

  async call(method, params = {}) {
    if (!this.connected) {
      await this.connect();
      this.connected = true;
      if (this.token) await this.call("session.hello", { token: this.token });
    }
    const id = ++this.nextId;
    const promise = new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
    this.socket.write(encodeFrame({ jsonrpc: "2.0", id, method, params }));
    return promise;
  }

  async respondToApproval(request, decision, { reason, changes, decidedBy } = {}) {
    const pending = (await this.call("approval.list_pending")).pending;
    const fresh = pending.find((r) => r.id === request.id);
    if (!fresh) throw new Error(`${request.id} is not waiting for a decision`);
    const payload = {
      schema_version: 1,
      approval_id: fresh.id,
      nonce: fresh.nonce,
      payload_hash: fresh.payload_hash,
      decision,
      channel: "hud",
      decided_by: (decidedBy || os.userInfo().username || "adam").slice(0, 40),
      decided_at: new Date().toISOString(),
    };
    if (reason) payload.reason = String(reason).slice(0, 1000);
    if (changes) payload.changes = String(changes).slice(0, 2000);
    return this.call("approval.respond", payload);
  }

  close() {
    if (this.socket) this.socket.end();
  }
}

module.exports = { KuiClient, encodeFrame, FrameParser };
