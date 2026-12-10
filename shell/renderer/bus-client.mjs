export const BUS_PROTOCOL = "face.bus.v1";
const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

export function newId(prefix = "cmd") {
  let out = "";
  const cryptoObj = globalThis.crypto;
  if (cryptoObj?.getRandomValues) {
    const bytes = new Uint8Array(26);
    cryptoObj.getRandomValues(bytes);
    for (const b of bytes) out += CROCKFORD[b % CROCKFORD.length];
  } else {
    for (let i = 0; i < 26; i += 1) out += CROCKFORD[Math.floor(Math.random() * CROCKFORD.length)];
  }
  return `${prefix}_${out}`;
}

export class BusClient {
  constructor({
    url,
    token,
    wsFactory = (u, protocols) => new WebSocket(u, protocols),
    onEvent = () => {},
    onState = () => {},
    reconnect = true,
    now = () => Date.now(),
    setTimeoutFn = (fn, ms) => setTimeout(fn, ms),
    clearTimeoutFn = (id) => clearTimeout(id),
  }) {
    this.url = url;
    this.token = token;
    this.wsFactory = wsFactory;
    this.onEvent = onEvent;
    this.onState = onState;
    this.reconnect = reconnect;
    this.now = now;
    this.setTimeoutFn = setTimeoutFn;
    this.clearTimeoutFn = clearTimeoutFn;
    this.ws = null;
    this.lastSeq = 0;
    this.seenIds = new Set();
    this.seenOrder = [];
    this.pending = new Map();
    this.closedDeliberately = false;
    this.retryMs = 250;
    this.retryTimer = null;
    this.syncExpired = false;
  }

  connect() {
    if (this.closedDeliberately) return;
    if (this.retryTimer) {
      this.clearTimeoutFn(this.retryTimer);
      this.retryTimer = null;
    }
    this.onState({ state: "connecting", retryMs: this.retryMs });
    const protocols = this.token ? [BUS_PROTOCOL, `token.${this.token}`] : [BUS_PROTOCOL];
    const ws = this.wsFactory(this.url, protocols);
    this.ws = ws;
    ws.onopen = () => {
      this.retryMs = 250;
      this.onState({ state: "connected" });
      this.sendCommand("sync", { since_seq: this.lastSeq }).catch((error) => {
        if (error?.code === "core.sync_expired") {
          this.syncExpired = true;
          this.onState({ state: "degraded", reason: "event replay expired; timeline recovery is P1" });
        }
      });
    };
    ws.onmessage = (ev) => this._message(ev.data);
    ws.onerror = () => this.onState({ state: "error" });
    ws.onclose = (ev) => {
      this._failPending(new Error(`bus closed (${ev?.code || "unknown"})`));
      if (this.closedDeliberately) return;
      this.onState({ state: "offline", code: ev?.code, reason: ev?.reason || "" });
      if (this.reconnect) {
        const wait = this.retryMs;
        this.retryMs = Math.min(Math.round(this.retryMs * 1.7), 5000);
        this.retryTimer = this.setTimeoutFn(() => this.connect(), wait);
      }
    };
  }

  _message(raw) {
    let msg;
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if (msg.kind === "ack" || msg.kind === "error") {
      const pending = this.pending.get(msg.cmd);
      if (!pending) return;
      this.pending.delete(msg.cmd);
      if (msg.kind === "ack") pending.resolve(msg);
      else {
        const err = new Error(msg.error?.message || "bus command error");
        err.code = msg.error?.code;
        err.retryable = msg.error?.retryable;
        err.details = msg.error?.details;
        pending.reject(err);
      }
      return;
    }
    if (msg.kind !== "event") return;
    if (typeof msg.seq === "number") {
      if (msg.seq <= this.lastSeq && msg.topic !== "system.hello") return;
      this.lastSeq = Math.max(this.lastSeq, msg.seq);
    }
    if (msg.id) {
      if (this.seenIds.has(msg.id)) return;
      this.seenIds.add(msg.id);
      this.seenOrder.push(msg.id);
      if (this.seenOrder.length > 1200) this.seenIds.delete(this.seenOrder.shift());
    }
    this.onEvent(msg);
  }

  sendCommand(name, data = {}) {
    const id = newId("cmd");
    const frame = { v: 1, kind: "command", id, name, data };
    return new Promise((resolve, reject) => {
      if (!this.ws || this.ws.readyState !== 1) {
        reject(new Error("bus is not connected"));
        return;
      }
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(frame));
    });
  }

  sendUserText(text) {
    return this.sendCommand("user.text", { text });
  }

  sendBargeIn() {
    return this.sendCommand("user.barge_in", {});
  }

  sendHudOutcome(outcome) {
    return this.sendCommand("ui.hud.outcome", outcome);
  }

  sendPanelOutcome(outcome) {
    return this.sendCommand("ui.panel.outcome", outcome);
  }

  _failPending(error) {
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }

  close() {
    this.closedDeliberately = true;
    if (this.retryTimer) this.clearTimeoutFn(this.retryTimer);
    this._failPending(new Error("client closed"));
    if (this.ws) this.ws.close();
  }
}
