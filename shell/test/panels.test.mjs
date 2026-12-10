import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(shellRoot, rel), "utf8");

test("P1.3 structural: panel manager is a separate module, main keeps HUD+colorpicker only", () => {
  const main = read("main.js");
  const panels = read("panels.js");
  assert.equal((main.match(/new BrowserWindow\(/g) || []).length, 2, "main.js: HUD + colorpicker only");
  assert.match(panels, /new BrowserWindow\(/, "panel windows are created in panels.js");
  assert.match(panels, /webviewTag: true/, "panels host webviews");
  assert.doesNotMatch(main, /webviewTag: true/, "spec/09 invariant: no webview in the main HUD process config");
});

test("P1.3: panel ipc namespace cannot collide with the HUD shell:* channels", () => {
  const panels = read("panels.js");
  const preload = read("panelPreload.js");
  assert.doesNotMatch(panels, /ipcMain\.(?:on|handle)\("shell:/, "no shell:* panel ipc");
  assert.match(panels, /ipcMain\.handle\("panel:get-state"/);
  for (const ch of ["panel:set-mode", "panel:resize-start", "panel:set-ghost", "panel:navigated", "panel:close-window"]) {
    assert.match(panels, new RegExp(`"${ch}"`), `main handles ${ch}`);
    assert.match(preload, new RegExp(`"${ch}"`), `preload emits ${ch}`);
  }
});

test("P1.3: ghost escape hatches survive the merge (tray checkbox + Control+Alt+G)", () => {
  const main = read("main.js");
  const panels = read("panels.js");
  assert.match(main, /Control\+Alt\+G/);
  assert.match(panels, /ghostToggleUnderCursor/);
  assert.match(panels, /setIgnoreMouseEvents\(rec\.ghost, \{ forward: true \}\)/);
  assert.match(main, /Click-through ghost/, "tray per-panel ghost checkbox");
});

test("P1.3: control server is token-authed, localhost-narrow, and drives panels only", () => {
  const main = read("main.js");
  assert.match(main, /Bearer \$\{token\}/);
  assert.match(main, /mode: 0o600/);
  assert.match(main, /127\.0\.0\.1/);
  assert.doesNotMatch(main, /eval|executeJavaScript/, "no arbitrary JS execution route");
  for (const route of ["POST /open", "POST /navigate", "POST /close", "POST /move", "GET /windows", "GET /displays"]) {
    assert.match(main, new RegExp(route.replace(/[/-]/g, "\\$&")), `route ${route}`);
  }
});

test("P1.3: one tray — panels fold into Mary's single tray menu", () => {
  const main = read("main.js");
  assert.equal((main.match(/new Tray\(/g) || []).length, 1, "exactly one tray icon");
  assert.match(main, /New Panel/);
  assert.match(main, /panelTrayItems/);
  assert.match(main, /Control\+Alt\+N/);
});

test("P1.3: windowKit dedupe — both window kinds share the spaces recipe", () => {
  const main = read("main.js");
  const panels = read("panels.js");
  const kit = read("windowKit.js");
  assert.match(kit, /setVisibleOnAllWorkspaces\(true, \{ visibleOnFullScreen: true \}\)/);
  assert.match(kit, /screen-saver/);
  assert.doesNotMatch(panels, /function assertSpaceFlags/, "no local reimplementation in panels.js");
  assert.doesNotMatch(main, /function assertSpaceFlags/, "no local reimplementation in main.js");
});

test("P1.3: standalone HOVER state is imported once and never retried", () => {
  const main = read("main.js");
  assert.match(main, /panelsImported/);
  assert.match(main, /HOVER HUD/);
  assert.match(main, /importHoverStateOnce\(\)/);
});

test("P1.3: panel teardown persists state synchronously before quit", () => {
  const main = read("main.js");
  const panels = read("panels.js");
  assert.match(main, /panels\.shutdown\(\)/);
  assert.match(panels, /persistPanelsSync/);
  assert.match(main, /SIGTERM/, "bare signals route to app.quit so before-quit persistence runs");
});

test("P1.3-B: shell.panel execution path is wired end to end in the shell", () => {
  const preload = read("preload.js");
  const app = read("renderer/app.mjs");
  const busClient = read("renderer/bus-client.mjs");
  const main = read("main.js");
  assert.match(preload, /controlPanel: \(command\) => ipcRenderer\.invoke\("shell:panel-control", command\)/);
  assert.match(app, /case "ui\.panel\.command"/);
  assert.match(app, /client\.sendPanelOutcome\(outcome\)/);
  assert.match(busClient, /sendCommand\("ui\.panel\.outcome", outcome\)/);
  assert.match(main, /ipcMain\.handle\("shell:panel-control"/);
  assert.match(main, /executePanelControl/);
});

test("P1.3-B: actuator ports the legacy execution-side guardrails", () => {
  const main = read("main.js");
  assert.match(main, /resolveYoutubeUrl/, "q resolves actuator-side as in legacy browser.py");
  assert.match(main, /duplicate open suppressed|already shows it/, "duplicate-open suppression survives");
  assert.doesNotMatch(main, /executeJavaScript/, "no arbitrary js execution anywhere");
});

test("P1.3-B: panel commands never execute javascript in the page and stay http(s)", () => {
  const main = read("main.js");
  const block = main.slice(main.indexOf("executePanelControl"));
  assert.ok(block.includes("https?"), "actuator revalidates the url scheme itself");
});

test("P1.3-C: placement engine is shell-spawned, user-switched, and token-injected", () => {
  const main = read("main.js");
  const engine = read("placement.py");
  assert.match(main, /spawnPlacement/);
  assert.match(main, /FACE_CONTROL_TOKEN/, "control secret goes as env, not a guessed file path");
  assert.match(main, /Auto-arrange panels/, "tray toggle — AWP-012 mode switching is a user action");
  assert.match(main, /killPlacement\(\)/, "engine dies with the shell");
  assert.match(engine, /FACE_CONTROL_TOKEN/);
  assert.doesNotMatch(engine, /HOVER HUD\/control\.token"\)/, "no legacy-only token path remains as the default");
});

test("P1.3-C: placement engine keeps the stability-confirmed manual detection (false-positive fix)", () => {
  const engine = read("placement.py");
  assert.match(engine, /STARTUP_GRACE_S/);
  assert.match(engine, /in motion — animation or user drag/);
  assert.match(engine, /expected\[pid\] = dict/);
});
