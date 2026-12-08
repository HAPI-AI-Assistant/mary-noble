import test from "node:test";
import assert from "node:assert/strict";
import { initialIndicatorState, reduceIndicatorState } from "../renderer/indicators.mjs";

test("SHL-T04: sense indicator tracks kernel pause/denylist truth", () => {
  let s = initialIndicatorState();
  s = reduceIndicatorState(s, { topic: "sense.indicator", data: { senses: "on" } });
  assert.equal(s.senses, "on");
  assert.equal(s.sensesPausedByDenylist, false);
  s = reduceIndicatorState(s, { topic: "sense.indicator", data: { senses: "paused", denylist_hit: true, app: "1Password" } });
  assert.equal(s.senses, "paused");
  assert.equal(s.sensesPausedByDenylist, true);
  assert.equal(s.senseDetail, "1Password");
});

test("SHL-T04: mic indicator distinguishes muted-by-call-app", () => {
  let s = initialIndicatorState();
  s = reduceIndicatorState(s, { topic: "voice.mic", data: { state: "muted", reason: "call-app" } });
  assert.equal(s.mic, "muted");
  assert.equal(s.micMutedByCallApp, true);
});

test("SHL-T04: health reducer carries safe mode and degraded reasons", () => {
  let s = initialIndicatorState();
  s = reduceIndicatorState(s, {
    topic: "system.health",
    data: { safe_mode: true, components: { voice: { state: "degraded", reason: "kokoro missing" } } },
  });
  assert.equal(s.safeMode, true);
  assert.deepEqual(s.degraded, ["voice: kokoro missing"]);
});

test("SHL-T04: system.hello carries spec-shaped route and voice facts", () => {
  let s = initialIndicatorState();
  s = reduceIndicatorState(s, {
    topic: "system.hello",
    data: {
      route: { brain: "local", local_model: "llama3.2:3b", cloud_model: null },
      voice: { mic: "ptt" },
      safe_mode: false,
    },
  });
  assert.equal(s.brain, "local");
  assert.equal(s.model, "llama3.2:3b");
  assert.equal(s.mic, "off", "hello carries policy target, not runtime capture state");
});

test("SHL-T04: runtime mic event is the source of truth for mic state", () => {
  let s = initialIndicatorState();
  s = reduceIndicatorState(s, { topic: "voice.mic", data: { state: "off", reason: "typed-chat shell has no mic capture yet" } });
  assert.equal(s.mic, "off");
  s = reduceIndicatorState(s, { topic: "voice.mic", data: { state: "listening" } });
  assert.equal(s.mic, "listening");
});
