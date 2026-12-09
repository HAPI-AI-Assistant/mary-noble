import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(shellRoot, rel), "utf8");

test("SHL-T01 structural: one window/avatar, compact+expanded modes, position persistence", () => {
  const main = read("main.js");
  const html = read("renderer/index.html");
  assert.equal((html.match(/<canvas id="avatar"/g) || []).length, 1, "exactly one avatar canvas");
  assert.equal((main.match(/new BrowserWindow\(/g) || []).length, 2, "main HUD + colorpicker only");
  assert.match(main, /compact: \{ width: 340, height: 330 \}/);
  assert.match(main, /expanded: \{ width: 1180, height: 760 \}/);
  assert.match(main, /state\.save\(\{ window: \{ x, y \} \}\)/);
  assert.match(main, /requestSingleInstanceLock/);
  assert.match(main, /setOpacity\(0\.6\)/, "legacy compact HUD transparency is preserved");
});

test("SHL-T01: dev backend fallback spawns kernel, never uvicorn/ollama directly", () => {
  const main = read("main.js");
  assert.match(main, /tools[\\/]dev_kernel\.py|tools", "dev_kernel\.py/);
  assert.doesNotMatch(main, /spawn(?:Logged)?\(["'](?:uv|uvicorn|ollama)["']/, "no legacy backend process spawn");
  assert.match(main, /spawnedKernel\.kill\("SIGTERM"\)/, "only a self-spawned kernel is stopped");
});

test("SHL-T06/T10: renderer is local-only with CSP and token mediated by preload", () => {
  const html = read("renderer/index.html");
  const app = read("renderer/app.mjs");
  const css = read("renderer/styles.css");
  const preload = read("preload.js");
  const busClient = read("renderer/bus-client.mjs");
  assert.match(html, /Content-Security-Policy/);
  assert.match(html, /object-src 'none'/);
  for (const source of [html, app, css]) {
    assert.doesNotMatch(source, /(?:src|href)=["']https?:\/\//i, "remote resource reference");
    assert.doesNotMatch(source, /@import\s+["']https?:\/\//i, "remote CSS import");
  }
  assert.match(preload, /getBusToken/);
  assert.match(busClient, /token\.\$\{this\.token\}/, "bus subprotocol token auth");
});

test("SHL-T03: approval decision authority crosses KUI only in main-process bridge", () => {
  const preload = read("preload.js");
  const main = read("main.js");
  const app = read("renderer/app.mjs");
  assert.match(preload, /approvalRespond/);
  const kui = read("kui-client.js");
  assert.match(main, /respondToApproval/);
  assert.match(kui, /approval\.respond/);
  assert.match(kui, /channel: "hud"/);
  assert.doesNotMatch(app, /kernel-ui\.sock|approval\.respond/, "renderer never touches KUI directly");
});

test("typed-chat slice does not request or implicitly grant mic/camera permissions", () => {
  const main = read("main.js");
  const html = read("renderer/index.html");
  assert.doesNotMatch(main, /askForMediaAccess/, "no proactive TCC prompt in typed-chat scope");
  assert.match(main, /setPermissionRequestHandler\(\(_wc, _permission, cb\) => cb\(false\)\)/);
  assert.match(main, /setPermissionCheckHandler\(\(\) => false\)/);
  assert.match(html, /id="mic"[^>]*disabled/, "mic control remains visibly disabled");
});

test("P0.11 structural: HUD outcomes are correlated and action truth is visible", () => {
  const app = read("renderer/app.mjs");
  assert.match(app, /outcome\.action_id = meta\.action_id/);
  assert.match(app, /outcome\.capability = meta\.capability/);
  assert.match(app, /case "ui\.hud\.command"/);
  assert.match(app, /wrapped\.command, wrapped/);
  assert.match(app, /case "action\.proposed"/);
  assert.match(app, /case "action\.result"/);
});
