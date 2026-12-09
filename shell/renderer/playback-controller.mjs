function bytesFromBase64(b64) {
  if (typeof atob === "function") {
    const raw = atob(b64);
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
    return out;
  }
  return new Uint8Array(Buffer.from(b64, "base64"));
}

function browserPlayerFactory(item) {
  const bytes = bytesFromBase64(item.event.data.wav_b64);
  const blob = new Blob([bytes], { type: "audio/wav" });
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  return {
    play: () => audio.play(),
    pause: () => audio.pause(),
    set onended(cb) { audio.onended = cb; },
    cleanup: () => URL.revokeObjectURL(url),
  };
}

export class PlaybackController {
  constructor({ playerFactory = browserPlayerFactory, now = () => performance.now() } = {}) {
    this.playerFactory = playerFactory;
    this.now = now;
    this.activeTurn = null;
    this.current = null;
    this.currentItem = null;
    this.queue = [];
    this.staleCount = 0;
    this.stopCount = 0;
    this.lastStopLatencyMs = 0;
    this.waiters = [];
  }

  beginTurn(turn) {
    if (!turn || turn === this.activeTurn) return;
    this.stop("superseded");
    this.activeTurn = turn;
  }

  enqueue(event) {
    const turn = event?.turn;
    if (!turn || !event?.data?.wav_b64) return { queued: false, stale: true };
    if (this.activeTurn && turn !== this.activeTurn) {
      this.staleCount += 1;
      return { queued: false, stale: true };
    }
    if (!this.activeTurn) this.activeTurn = turn;
    this.queue.push({ event, turn });
    this._pump();
    return { queued: true, stale: false };
  }

  _pump() {
    if (this.current || !this.queue.length) return;
    const item = this.queue.shift();
    if (this.activeTurn && item.turn !== this.activeTurn) {
      this.staleCount += 1;
      this._pump();
      return;
    }
    const player = this.playerFactory(item);
    this.current = player;
    this.currentItem = item;
    player.onended = () => {
      player.cleanup?.();
      this.current = null;
      this.currentItem = null;
      this._pump();
      this._notifyIfIdle();
    };
    Promise.resolve(player.play()).catch(() => {
      player.onended?.();
    });
  }

  stop(_reason = "barge-in") {
    const started = this.now();
    if (this.current) {
      this.current.pause?.();
      this.current.cleanup?.();
    }
    this.current = null;
    this.currentItem = null;
    this.queue = [];
    this.activeTurn = null;
    this.stopCount += 1;
    this.lastStopLatencyMs = Math.max(0, this.now() - started);
    this._notifyIfIdle();
    return this.lastStopLatencyMs;
  }

  active() {
    return Boolean(this.current || this.queue.length);
  }

  whenIdle() {
    if (!this.active()) return Promise.resolve();
    return new Promise((resolve) => this.waiters.push(resolve));
  }

  _notifyIfIdle() {
    if (this.active()) return;
    const waiters = this.waiters.splice(0);
    for (const resolve of waiters) resolve();
  }
}

export function shouldDeferHudAction(action, playbackActive) {
  return (action === "hide" || action === "quit") && playbackActive;
}
