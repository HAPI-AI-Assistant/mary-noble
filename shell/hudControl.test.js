const assert = require("node:assert/strict");
const { normalizeCommand, targetPosition } = require("./hudControl");

const workArea = { x: 0, y: 0, width: 1440, height: 900 };
const bounds = { x: 1076, y: 546, width: 340, height: 330 };

assert.deepEqual(normalizeCommand({ action: "move", preset: "bottom-right" }), {
  action: "move",
  preset: "bottom_right",
});
assert.deepEqual(normalizeCommand({ action: "close_hud" }), { action: "hide" });
assert.deepEqual(normalizeCommand({ action: "set_mode", mode: "console" }), {
  action: "set_mode",
  mode: "expanded",
});
assert.deepEqual(normalizeCommand({ action: "collapse" }), {
  action: "set_mode",
  mode: "compact",
});
assert.equal(normalizeCommand({ action: "move", preset: "bottom_right", dx: 10 }), null);
assert.equal(normalizeCommand({ action: "move", x: 100 }), null);
assert.equal(normalizeCommand({ action: "move", dx: 5000 }), null);

assert.deepEqual(
  targetPosition({ action: "move", preset: "bottom_right" }, bounds, workArea, 24),
  { x: 1076, y: 546 },
);
assert.deepEqual(
  targetPosition({ action: "move", dx: -100, dy: 50 }, bounds, workArea, 24),
  { x: 976, y: 570 },
);
assert.deepEqual(
  targetPosition({ action: "move", x: -500, y: 2000 }, bounds, workArea, 24),
  { x: 0, y: 570 },
);

console.log("SHL-T08: hudControl tests passed");
