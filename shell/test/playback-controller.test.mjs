import test from "node:test";
import assert from "node:assert/strict";
import { PlaybackController, shouldDeferHudAction } from "../renderer/playback-controller.mjs";

const wav = Buffer.from("RIFFxxxxWAVE").toString("base64");
const evt = (turn, id = "e1") => ({ turn, id, topic: "voice.tts.audio", data: { wav_b64: wav } });

function playerHarness() {
  const players = [];
  let clock = 0;
  const playback = new PlaybackController({
    now: () => (clock += 20),
    playerFactory: () => {
      const p = { played: false, paused: false, play() { this.played = true; return Promise.resolve(); }, pause() { this.paused = true; }, cleanup() {} };
      players.push(p);
      return p;
    },
  });
  return { playback, players };
}

test("SHL-T05: barge-in stop is synchronous and well under 150 ms", () => {
  const { playback, players } = playerHarness();
  playback.beginTurn("turn_1");
  assert.equal(playback.enqueue(evt("turn_1")).queued, true);
  assert.equal(players[0].played, true);
  const latency = playback.stop("barge-in");
  assert.equal(players[0].paused, true);
  assert.equal(playback.active(), false);
  assert.ok(latency <= 150, `stop latency ${latency}ms`);
});

test("SHL-T05: stale-turn audio is discarded", () => {
  const { playback, players } = playerHarness();
  playback.beginTurn("turn_1");
  playback.enqueue(evt("turn_1"));
  assert.equal(playback.enqueue(evt("turn_old")).stale, true);
  assert.equal(playback.staleCount, 1);
  assert.equal(players.length, 1, "stale audio never creates a player");
});

test("SHL-T07: hide/quit defer while speech is active; move does not", () => {
  assert.equal(shouldDeferHudAction("hide", true), true);
  assert.equal(shouldDeferHudAction("quit", true), true);
  assert.equal(shouldDeferHudAction("move", true), false);
  assert.equal(shouldDeferHudAction("hide", false), false);
});

test("playback whenIdle resolves after current clip ends", async () => {
  const { playback, players } = playerHarness();
  playback.beginTurn("turn_1");
  playback.enqueue(evt("turn_1"));
  let resolved = false;
  playback.whenIdle().then(() => { resolved = true; });
  players[0].onended();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(resolved, true);
});
