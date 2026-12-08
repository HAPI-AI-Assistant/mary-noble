import test from "node:test";
import assert from "node:assert/strict";
import { approvalActionability, approvalCardModel } from "../renderer/approval-cards.mjs";

const base = {
  id: "apr_1234567890",
  tier: "T1",
  summary_plain: "Kernel summary",
  facts: [{ label: "What", value: "Append note", kind: "what" }],
  risks: [{ severity: "low", text: "Writes one file" }],
  undo_hint: "can be undone",
  mary_says: "I think this is safe",
  channels_allowed: ["hud", "cli"],
};

test("SHL-T03: T1/T2 HUD card is actionable only when kernel allows hud", () => {
  assert.equal(approvalActionability(base).actionable, true);
  const noHud = approvalActionability({ ...base, channels_allowed: ["cli"] });
  assert.equal(noHud.actionable, false);
  assert.match(noHud.reason, /not allowed/);
});

test("SHL-T03/SHL-011: T3 is summon-only even if malformed input claims hud", () => {
  const t3 = approvalActionability({ ...base, tier: "T3", channels_allowed: ["hud"] });
  assert.equal(t3.actionable, false);
  assert.equal(t3.summonOnly, true);
  assert.match(t3.reason, /approver panel or Telegram/);
});

test("SHL-T03: kernel fields and Mary-authored text remain separate model fields", () => {
  const model = approvalCardModel(base);
  assert.equal(model.summaryPlain, "Kernel summary");
  assert.equal(model.marySays, "I think this is safe");
  assert.equal(model.facts[0].value, "Append note");
  assert.equal(model.risks[0].text, "Writes one file");
  assert.equal(model.undoHint, "can be undone");
});
