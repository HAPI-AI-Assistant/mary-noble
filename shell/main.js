if (process.env.ELECTRON_RUN_AS_NODE) {
  throw new Error("ELECTRON_RUN_AS_NODE is set; launch through `npm start` (the script unsets it).");
}

const { app, BrowserWindow, Tray, Menu, screen, nativeImage, ipcMain, session, globalShortcut } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");
const http = require("http");
const os = require("os");
const crypto = require("crypto");
const state = require("./state");
const { normalizeCommand, targetPosition } = require("./hudControl");
const panels = require("./panels");
const { assertSpaceFlags, activateWindow, SWATCHES, COLOR_LABELS } = require("./windowKit");
const { KuiClient } = require("./kui-client");

const REPO_ROOT = path.resolve(__dirname, "..");
const DEV_MODE = !app.isPackaged;
const DEV_RUNTIME = process.env.FACE_DEV_RUNTIME || path.join(os.homedir(), "Library", "Application Support", "MaryNobleDev");
const RUNTIME_ROOT = DEV_MODE ? DEV_RUNTIME : path.join(os.homedir(), "Library", "Application Support");
const BUS_HOST = process.env.FACE_BUS_HOST || "127.0.0.1";
const BUS_PORT = Number(process.env.FACE_BUS_PORT || 8000);
const BUS_HTTP = `http://${BUS_HOST}:${BUS_PORT}`;
const FACE_DATA = process.env.FACE_DATA_DIR || path.join(RUNTIME_ROOT, "FACE");
const KERNEL_DIR = process.env.FACE_KERNEL_DIR || path.join(RUNTIME_ROOT, "FACE-Kernel");
const APPROVER_BIN = process.env.FACE_APPROVER_BIN || path.join(REPO_ROOT, "helpers", "macos", "approver", ".build", "release", "face-approver");
const BUS_TOKEN_FILE = path.join(FACE_DATA, "run", "bus.token");
const LOG_DIR = path.join(DEV_MODE ? DEV_RUNTIME : path.join(os.homedir(), "Library", "Logs"), DEV_MODE ? "logs" : "FACE HUD");
const PYTHON_BIN = process.env.FACE_PYTHON || path.join(REPO_ROOT, ".venv", "bin", "python");
const MARGIN = 24;

// ONE window, ONE renderer, ONE avatar. compact = corner HUD; expanded = console.
const SIZES = { compact: { width: 340, height: 330 }, expanded: { width: 1180, height: 760 } };
let win = null;
let colorPickerWin = null;
let tray = null;
let winVisible = true;
let mode = "compact";
let compactBounds = null;
let moveTimer = null;
let busHealthy = false;
let kui = null;

function readBusToken() {
  try {
    return fs.readFileSync(BUS_TOKEN_FILE, "utf8").trim();
  } catch {
    return "";
  }
}

function probe(url) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: 1200 }, (res) => {
      res.resume();
      resolve(res.statusCode < 500);
    });
    req.on("timeout", () => { req.destroy(); resolve(false); });
    req.on("error", () => resolve(false));
  });
}

function pageUrl() { return `${BUS_HTTP}/index.html`; }

// ---- dev backend supervision ----------------------------------------------
// P0.10 dev-mode fallback only: spawn the kernel daemon, which itself supervises
// the sandboxed core. The shell never spawns uvicorn/ollama directly (MIG §3/L11).
let spawnedKernel = null;
let backendLog = null;
let lastKernelSpawnAt = 0;

function backendLogStream() {
  if (!backendLog) {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    backendLog = fs.createWriteStream(path.join(LOG_DIR, "kernel.log"), { flags: "a" });
  }
  return backendLog;
}

function spawnDevKernel() {
  if (!DEV_MODE || process.env.FACE_DEV_BACKEND === "0") return null;
  if (!fs.existsSync(PYTHON_BIN)) {
    console.error(`[backend] python missing at ${PYTHON_BIN}`);
    return null;
  }
  const args = [
    path.join(REPO_ROOT, "tools", "dev_kernel.py"),
    "--runtime", DEV_RUNTIME,
    "--repo", REPO_ROOT,
    "--bus-port", String(BUS_PORT),
  ];
  const child = spawn(PYTHON_BIN, args, {
    cwd: REPO_ROOT,
    env: { ...process.env, FACE_BUS_PORT: String(BUS_PORT) },
    stdio: ["ignore", "pipe", "pipe"],
    detached: false,
  });
  child.stdout.pipe(backendLogStream());
  child.stderr.pipe(backendLogStream());
  child.on("exit", (code) => {
    console.log(`[backend] dev kernel exited (${code})`);
    if (spawnedKernel === child) spawnedKernel = null;
  });
  child.on("error", (error) => console.error(`[backend] dev kernel spawn failed: ${error.message}`));
  return child;
}

async function ensureBackend() {
  if (await probe(`${BUS_HTTP}/healthz`)) {
    busHealthy = true;
    return true;
  }
  const now = Date.now();
  if (!spawnedKernel && now - lastKernelSpawnAt > 10000) {
    lastKernelSpawnAt = now;
    spawnedKernel = spawnDevKernel();
  }
  if (!spawnedKernel) return false;
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 400));
    if (await probe(`${BUS_HTTP}/healthz`)) {
      busHealthy = true;
      return true;
    }
    if (!spawnedKernel) return false;
  }
  return false;
}

async function restartBackend() {
  if (spawnedKernel) {
    const child = spawnedKernel;
    spawnedKernel = null;
    child.kill("SIGTERM");
    await new Promise((resolve) => setTimeout(resolve, 900));
  }
  const ok = await ensureBackend();
  if (ok) reloadWindow();
  return ok;
}

function defaultPosition() {
  const wa = screen.getPrimaryDisplay().workArea;
  return {
    x: wa.x + wa.width - SIZES.compact.width - MARGIN,
    y: wa.y + wa.height - SIZES.compact.height - MARGIN,
  };
}

function activate() {
  activateWindow(win);
}

function createWindow() {
  const saved = state.load();
  const pos = saved.window.x != null ? saved.window : defaultPosition();
  compactBounds = { ...pos, ...SIZES.compact };

  win = new BrowserWindow({
    ...SIZES.compact,
    x: pos.x,
    y: pos.y,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: false,
    movable: true,
    fullscreenable: false,
    skipTaskbar: true,
    acceptFirstMouse: true,
    show: false,
    backgroundColor: "#00000000",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
      sandbox: true,
    },
  });

  assertSpaceFlags(win);
  win.setOpacity(0.6);
  setInterval(() => assertSpaceFlags(win), 5000).unref();

  win.on("moved", () => {
    clearTimeout(moveTimer);
    moveTimer = setTimeout(() => {
      if (win && !win.isDestroyed() && mode === "compact") {
        const [x, y] = win.getPosition();
        compactBounds = { ...compactBounds, x, y };
        state.save({ window: { x, y } });
      }
    }, 300);
  });
  win.on("show", () => {
    if (!win.isDestroyed()) win.webContents.send("shell:visibility", true);
    assertSpaceFlags(win);
    syncCursorTracking();
  });
  win.on("hide", () => {
    if (!win.isDestroyed()) win.webContents.send("shell:visibility", false);
    syncCursorTracking();
  });
  win.on("closed", () => {
    setCursorTracking(false);
    win = null;
  });

  if (busHealthy) win.loadURL(pageUrl());
  else win.loadFile(path.join(__dirname, "offline.html"));
  win.once("ready-to-show", () => win.show());
}

function setMode(next) {
  if (!win || win.isDestroyed() || mode === next) return;
  if (next === "expanded") {
    const b = win.getBounds();
    compactBounds = b;
    const wa = screen.getDisplayMatching(b).workArea;
    const width = Math.min(SIZES.expanded.width, wa.width);
    const height = Math.min(SIZES.expanded.height, wa.height);
    const x = Math.max(wa.x, Math.min(b.x + b.width - width, wa.x + wa.width - width));
    const y = Math.max(wa.y, Math.min(b.y + b.height - height, wa.y + wa.height - height));
    win.setResizable(true);
    win.setBounds({ x, y, width, height });
    win.setOpacity(1);
  } else {
    win.setBounds(compactBounds);
    win.setResizable(false);
    win.setOpacity(0.6);
  }
  mode = next;
  win.webContents.send("shell:mode", mode);
  if (next === "expanded") activate();
  buildTrayMenu();
}

async function watchBusRecovery() {
  while (true) {
    await new Promise((r) => setTimeout(r, 2000));
    const healthy = await probe(`${BUS_HTTP}/healthz`);
    if (healthy && !busHealthy) {
      busHealthy = true;
      // Kernel/core boot rotates bus.token; reload so preload token reads are per-boot, not cached.
      if (win && !win.isDestroyed()) win.loadURL(pageUrl());
    } else if (!healthy) {
      busHealthy = false;
      await ensureBackend();
    }
  }
}

function resetHudPosition() {
  state.save({ window: { x: null, y: null } });
  compactBounds = { ...defaultPosition(), ...SIZES.compact };
  if (!win || win.isDestroyed()) return;
  if (mode === "compact") {
    win.setPosition(compactBounds.x, compactBounds.y);
    return;
  }
  const bounds = win.getBounds();
  const workArea = screen.getDisplayMatching(bounds).workArea;
  const target = targetPosition({ action: "move", preset: "bottom_right" }, bounds, workArea, MARGIN);
  if (target) win.setPosition(target.x, target.y);
}

function setHudVisible(visible) {
  winVisible = visible;
  if (!win || win.isDestroyed()) return;
  if (visible) win.show();
  else win.hide();
  buildTrayMenu();
}

function executeHudControl(raw) {
  if (!win || win.isDestroyed()) return { ok: false, error: "window unavailable" };
  const command = normalizeCommand(raw);
  if (!command) return { ok: false, error: "invalid hud command" };

  switch (command.action) {
    case "none":
      return { ok: true, action: "none" };
    case "move": {
      const bounds = win.getBounds();
      const display = typeof command.x === "number"
        ? screen.getDisplayNearestPoint({ x: command.x, y: command.y })
        : screen.getDisplayMatching(bounds);
      const target = targetPosition(command, bounds, display.workArea, MARGIN);
      if (!target) return { ok: false, error: "invalid move target" };
      win.setPosition(target.x, target.y);
      if (mode === "compact") {
        compactBounds = { ...compactBounds, ...target };
        state.save({ window: target });
      }
      return { ok: true, action: "move", position: target };
    }
    case "set_mode":
      setMode(command.mode);
      return { ok: true, action: "set_mode", mode: command.mode };
    case "hide":
      setHudVisible(false);
      return { ok: true, action: "hide" };
    case "show":
      setHudVisible(true);
      return { ok: true, action: "show" };
    case "reset_position":
      resetHudPosition();
      return { ok: true, action: "reset_position" };
    case "quit":
      setTimeout(() => app.quit(), 50);
      return { ok: true, action: "quit" };
    default:
      return { ok: false, error: "unsupported hud action" };
  }
}

// ---- tray ---------------------------------------------------------------
function colorMenu(target) {
  const colors = state.load().colors;
  const items = SWATCHES.map(([name, hex]) => ({
    label: name,
    type: "radio",
    checked: colors[target].toUpperCase() === hex.toUpperCase(),
    click: () => applyColor(target, hex),
  }));
  items.push({ type: "separator" });
  items.push({ label: "Custom…", click: () => openColorPicker(target) });
  return items;
}

function applyColor(target, hex) {
  const colors = { ...state.load().colors, [target]: hex };
  state.save({ colors });
  if (win && !win.isDestroyed()) win.webContents.send("shell:colors", colors);
  panels.eachWebContents((wc) => wc.send("panel:colors", colors));
  buildTrayMenu();
}

function openColorPicker(target) {
  if (colorPickerWin && !colorPickerWin.isDestroyed()) colorPickerWin.close();
  const colors = state.load().colors;
  const params = new URLSearchParams({ target, current: colors[target] });
  const fileUrl = `file://${path.join(__dirname, "colorpicker.html")}?${params}`;
  colorPickerWin = new BrowserWindow({
    width: 240,
    height: 190,
    frame: false,
    resizable: false,
    alwaysOnTop: true,
    parent: win || undefined,
    webPreferences: {
      preload: path.join(__dirname, "colorPickerPreload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  colorPickerWin.loadURL(fileUrl);
  colorPickerWin.on("closed", () => { colorPickerWin = null; });
}

function reloadWindow() {
  if (!win || win.isDestroyed()) return;
  if (busHealthy) win.loadURL(pageUrl());
  else win.loadFile(path.join(__dirname, "offline.html"));
}

function domainOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return "—"; }
}

function panelTrayItems() {
  return panels.allPanels().map((rec) => ({
    label: `${rec.id.toUpperCase()} · ${domainOf(rec.url)}${rec.ghost ? " · GHOST" : ""}`,
    submenu: [
      { label: "Focus", click: () => panels.activate(rec) },
      { label: rec.mode === "compact" ? "Expand" : "Collapse", click: () => panels.setPanelMode(rec, rec.mode === "compact" ? "expanded" : "compact") },
      { label: "Click-through ghost", type: "checkbox", checked: rec.ghost, click: (item) => panels.setGhost(rec, item.checked) },
      {
        label: "Fade opacity", submenu: [0.05, 0.1, 0.2, 0.4, 0.7].map((o) => ({
          label: `${Math.round(o * 100)}%`, type: "radio", checked: Math.abs(rec.fadeOpacity - o) < 0.03,
          click: () => panels.setFadeOpacity(rec, o),
        })),
      },
      { label: "Close panel", click: () => rec.win && !rec.win.isDestroyed() && rec.win.close() },
    ],
  }));
}

function buildTrayMenu() {
  const panelItems = panelTrayItems();
  const template = [
    { label: winVisible ? "Hide HUD" : "Show HUD", click: toggleHud },
    { label: mode === "compact" ? "Expand Console" : "Collapse to HUD", click: () => setMode(mode === "compact" ? "expanded" : "compact") },
    { label: "Reset Position", click: resetHudPosition },
    { label: "Colors", submenu: [
      { label: COLOR_LABELS.primary, submenu: colorMenu("primary") },
      { label: COLOR_LABELS.secondary, submenu: colorMenu("secondary") },
    ] },
    { label: spawnedKernel ? "Restart Dev Kernel" : "Reload Window", click: () => (spawnedKernel ? void restartBackend() : reloadWindow()) },
    { type: "separator" },
    { label: "New Panel", click: () => panels.activate(panels.createPanel()) },
    { label: "Auto-arrange panels", type: "checkbox", checked: placementEnabled(),
      click: (item) => setPlacementEnabled(item.checked) },
    ...panelItems,
    ...(panelItems.length ? [{
      label: "Panels", submenu: [
        { label: "Fade on hover", type: "checkbox", checked: state.load().fadeOnHover !== false,
          click: (item) => state.save({ fadeOnHover: item.checked }) },
        { label: "Hide All", click: () => { for (const rec of panels.allPanels()) if (rec.win && !rec.win.isDestroyed()) rec.win.hide(); } },
        { label: "Show All", click: () => { for (const rec of panels.allPanels()) if (rec.win && !rec.win.isDestroyed()) rec.win.show(); } },
      ],
    }] : []),
    { type: "separator" },
    { label: "Quit", click: () => app.quit() },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(template));
}

function toggleHud() { setHudVisible(!winVisible); }

function createTray() {
  const icon = nativeImage.createFromPath(path.join(__dirname, "assets", "trayIconTemplate.png"));
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  tray.setToolTip("Mary Noble — FACE");
  tray.on("click", toggleHud);
  buildTrayMenu();
}


// ---- control server ---------------------------------------------------------
// localhost-only HTTP API so the placement engine (and external automation) can
// drive panels. deliberately narrow: open/navigate/close/focus/mode/fade-opacity/
// move/resize/list — no arbitrary JS. bearer token: per-user random secret (0600).
const CONTROL_PORT = Number(process.env.FACE_CONTROL_PORT || 8791);

function jsonResponse(res, code, obj) {
  res.writeHead(code, { "Content-Type": "application/json" });
  res.end(JSON.stringify(obj));
}

function validControlUrl(u) {
  return typeof u === "string" && /^https?:\/\/.{1,2000}$/.test(u) ? u : null;
}

function controlTokenPath() {
  return path.join(app.getPath("userData"), "control.token");
}

function loadOrCreateControlToken() {
  const p = controlTokenPath();
  try {
    const t = fs.readFileSync(p, "utf8").trim();
    if (/^[0-9a-f]{64}$/.test(t)) return t;
  } catch {}
  const t = crypto.randomBytes(32).toString("hex");
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, t, { mode: 0o600 });
  return t;
}

function startControlServer() {
  const token = loadOrCreateControlToken();
  const srv = http.createServer((req, res) => {
    if (req.headers.authorization !== `Bearer ${token}`) {
      return jsonResponse(res, 401, { error: "unauthorized" });
    }
    let body = "";
    req.on("data", (c) => { body += c; if (body.length > 8192) req.destroy(); });
    req.on("end", async () => {
      let payload = {};
      if (body) { try { payload = JSON.parse(body); } catch { return jsonResponse(res, 400, { error: "bad json" }); } }
      const route = `${req.method} ${req.url.split("?")[0]}`;

      if (route === "GET /windows") {
        return jsonResponse(res, 200, { windows: panels.allPanels().map(panels.windowSummary) });
      }
      if (route === "POST /open") {
        const url = validControlUrl(payload.url);
        if (!url) return jsonResponse(res, 400, { error: "url must be http(s)" });
        const rec = panels.createPanel({ url });
        return jsonResponse(res, 200, { ok: true, window: panels.windowSummary(rec) });
      }
      if (route === "POST /navigate") {
        const url = validControlUrl(payload.url);
        const rec = panels.findPanel(payload.id);
        if (!url) return jsonResponse(res, 400, { error: "url must be http(s)" });
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        rec.win.webContents.send("panel:navigate", url);
        rec.url = url;
        panels.persistPanels();
        return jsonResponse(res, 200, { ok: true, window: panels.windowSummary(rec) });
      }
      if (route === "POST /close") {
        const rec = panels.findPanel(payload.id);
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        rec.win.close();
        return jsonResponse(res, 200, { ok: true });
      }
      if (route === "POST /focus") {
        const rec = panels.findPanel(payload.id);
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        panels.activate(rec);
        return jsonResponse(res, 200, { ok: true });
      }
      if (route === "POST /mode") {
        const rec = panels.findPanel(payload.id);
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        if (payload.mode !== "compact" && payload.mode !== "expanded") return jsonResponse(res, 400, { error: "mode: compact|expanded" });
        panels.setPanelMode(rec, payload.mode);
        return jsonResponse(res, 200, { ok: true, window: panels.windowSummary(rec) });
      }
      if (route === "POST /fade-opacity") {
        const rec = panels.findPanel(payload.id);
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        if (typeof payload.value !== "number" || !Number.isFinite(payload.value)) return jsonResponse(res, 400, { error: "value must be a number" });
        panels.setFadeOpacity(rec, payload.value);
        return jsonResponse(res, 200, { ok: true, window: panels.windowSummary(rec) });
      }
      if (route === "POST /move" || route === "POST /resize") {
        // spec/20: the placement engine drives panels through these two primitives.
        const rec = panels.findPanel(payload.id);
        if (!rec) return jsonResponse(res, 404, { error: "no such window" });
        const b = rec.win.getBounds();
        const nb = {
          x: Number.isFinite(payload.x) ? Math.round(payload.x) : b.x,
          y: Number.isFinite(payload.y) ? Math.round(payload.y) : b.y,
          width: route === "POST /resize" && Number.isFinite(payload.width) ? Math.max(240, Math.round(payload.width)) : b.width,
          height: route === "POST /resize" && Number.isFinite(payload.height) ? Math.max(180, Math.round(payload.height)) : b.height,
        };
        if (Number.isFinite(payload.width) && route === "POST /move") { nb.width = Math.max(240, Math.round(payload.width)); }
        if (Number.isFinite(payload.height) && route === "POST /move") { nb.height = Math.max(180, Math.round(payload.height)); }
        rec.win.setBounds(nb, payload.animate !== false);
        panels.persistPanels();
        return jsonResponse(res, 200, { ok: true, window: panels.windowSummary(rec) });
      }
      if (route === "GET /displays") {
        return jsonResponse(res, 200, {
          displays: screen.getAllDisplays().map((d) => ({
            id: d.id,
            bounds: d.bounds,
            workArea: d.workArea,
            scaleFactor: d.scaleFactor,
          })),
        });
      }
      jsonResponse(res, 404, { error: "unknown route" });
    });
  });
  srv.on("error", (err) => {
    // a second shell instance (or a leftover standalone HOVER) may hold the port —
    // panels still work, only external automation is offline
    console.error(`[control] listen failed on ${CONTROL_PORT}: ${err.message}`);
  });
  srv.listen(CONTROL_PORT, "127.0.0.1", () => console.log(`[control] listening on 127.0.0.1:${CONTROL_PORT}`));
}

// one-time import of standalone HOVER state (P1.3 merge): panels, nextId, homeUrl.
// the old app is archived; its windows reopen as Mary's panels on first launch.
function importHoverStateOnce() {
  if (state.load().panelsImported) return;
  const legacy = path.join(os.homedir(), "Library", "Application Support", "HOVER HUD", "state.json");
  try {
    const data = JSON.parse(fs.readFileSync(legacy, "utf8"));
    const patch = { panelsImported: true };
    if (Array.isArray(data.windows) && data.windows.length && !state.load().panels.length) {
      patch.panels = data.windows;
    }
    if (Number.isFinite(data.nextId) && data.nextId > (state.load().nextId || 1)) patch.nextId = data.nextId;
    if (typeof data.homeUrl === "string" && /^https?:\/\//.test(data.homeUrl)) patch.homeUrl = data.homeUrl;
    state.save(patch);
    console.log(`[panels] imported ${Array.isArray(data.windows) ? data.windows.length : 0} panels from standalone HOVER state`);
  } catch {
    state.save({ panelsImported: true }); // no legacy state — never retry
  }
}


// ---- panel actuator (shell.panel capability execution side) -------------------
// canonical commands arrive from the renderer bridge (ui.panel.command on the bus).
// q/html resolution and duplicate suppression are execution-side concerns — same
// split as legacy server/browser.py, except pages.publish is a separate follow-up capability.
const https = require("https");

function httpsGetText(url, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    const req = https.get(url, { headers: { "User-Agent": "Mozilla/5.0" }, timeout: timeoutMs }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        res.resume();
        return resolve(httpsGetText(new URL(res.headers.location, url).toString(), timeoutMs));
      }
      let body = "";
      res.on("data", (c) => { body += c; if (body.length > 2 << 20) req.destroy(); });
      res.on("end", () => resolve(body));
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
  });
}

async function resolveYoutubeUrl(query) {
  try {
    const page = await httpsGetText(`https://www.youtube.com/results?search_query=${encodeURIComponent(query)}`);
    const ids = [...page.matchAll(/"videoId":"([\w-]{11})"/g)].map((m) => m[1]);
    const unique = [...new Set(ids)];
    if (unique.length) return `https://www.youtube.com/watch?v=${unique[0]}`;
  } catch (e) {
    console.error(`[panel-actuator] youtube search failed: ${e.message}`);
  }
  return `https://www.youtube.com/results?search_query=${encodeURIComponent(query)}`;
}

// duplicate-open suppression: opening panels is user-visible, so repeats of the
// same target inside the window are absorbed here rather than by prompt wording.
const OPEN_HISTORY = new Map();
const OPEN_DEDUPE_S = 120;

function urlIdentity(url) {
  try {
    const u = new URL(url);
    const host = u.hostname.toLowerCase();
    if (host === "youtu.be" || host.endsWith("youtube.com")) {
      const vid = host === "youtu.be" ? u.pathname.split("/")[1] : u.searchParams.get("v");
      if (vid && /^[\w-]{11}$/.test(vid)) return `youtube:${vid}`;
    }
    return `${u.protocol}//${host}${u.pathname.replace(/\/$/, "") || "/"}${u.search}`;
  } catch {
    return url.trim().toLowerCase();
  }
}

function openGuard(identity) {
  const last = OPEN_HISTORY.get(identity);
  const now = Date.now() / 1000;
  if (last != null && now - last < OPEN_DEDUPE_S) return "duplicate open suppressed";
  for (const rec of panels.allPanels()) {
    if (rec.url && urlIdentity(rec.url) === identity) return `panel ${rec.id} already shows it`;
  }
  return "";
}

function rememberOpen(identity) {
  const now = Date.now() / 1000;
  OPEN_HISTORY.set(identity, now);
  for (const [key, ts] of OPEN_HISTORY) if (now - ts > OPEN_DEDUPE_S) OPEN_HISTORY.delete(key);
}

async function executePanelControl(command) {
  if (!command || typeof command.action !== "string") return { ok: false, error: "invalid panel command" };
  const action = command.action;
  try {
    if (action === "list") {
      const wins = panels.allPanels().map(panels.windowSummary);
      return { ok: true, action, note: wins.length
        ? `panels: ${wins.map((w) => `${w.id}=${w.url || ""} (${w.mode})`).join("; ")}`
        : "no panels open" };
    }
    if (action === "open" || action === "navigate") {
      let url = command.url || null;
      if (!url && command.q) url = await resolveYoutubeUrl(command.q);
      if (!url || !/^https?:\/\//.test(url)) return { ok: false, error: "no valid url to open" };
      if (action === "open") {
        const identity = urlIdentity(url);
        const guarded = openGuard(identity);
        if (guarded) return { ok: true, action, note: `open absorbed: ${guarded}` };
        const rec = panels.createPanel({ url });
        rememberOpen(identity);
        return { ok: true, action, note: `opened panel ${rec.id} -> ${url}` };
      }
      const rec = panels.findPanel(command.id);
      if (!rec) return { ok: false, error: "no such panel" };
      rec.win.webContents.send("panel:navigate", url);
      rec.url = url;
      panels.persistPanels();
      return { ok: true, action, note: `panel ${rec.id} now at ${url}` };
    }
    if (action === "close" || action === "focus") {
      const rec = panels.findPanel(command.id);
      if (!rec) return { ok: false, error: "no such panel" };
      if (action === "close") rec.win.close();
      else panels.activate(rec);
      return { ok: true, action, note: `${action} panel ${rec.id}` };
    }
    if (action === "set_mode") {
      const rec = panels.findPanel(command.id);
      if (!rec) return { ok: false, error: "no such panel" };
      if (command.mode !== "compact" && command.mode !== "expanded") return { ok: false, error: "mode: compact|expanded" };
      panels.setPanelMode(rec, command.mode);
      return { ok: true, action, note: `panel ${rec.id} -> ${command.mode}` };
    }
    if (action === "set_opacity") {
      const rec = panels.findPanel(command.id);
      if (!rec) return { ok: false, error: "no such panel" };
      if (typeof command.value !== "number" || command.value < 0.05 || command.value > 1) {
        return { ok: false, error: "value must be 0.05..1" };
      }
      panels.setFadeOpacity(rec, command.value);
      return { ok: true, action, note: `panel ${rec.id} fade -> ${Math.round(command.value * 100)}%` };
    }
    return { ok: false, error: `unsupported panel action ${action}` };
  } catch (e) {
    return { ok: false, error: `${e.name}: ${e.message}`.slice(0, 200) };
  }
}

ipcMain.handle("shell:panel-control", (_e, command) => executePanelControl(command));


// ---- placement engine supervision (spec/20 v1, P1.3) -------------------------
// geometry-first auto-arrange as a shell-spawned child process. user-switched from
// the tray (AWP-012); off = no polling at all. token/port go as env so the engine
// never has to guess where the control secret lives.
let placementProc = null;

function placementEnabled() {
  return state.load().layoutEnabled !== false;
}

function spawnPlacement() {
  if (placementProc || !placementEnabled()) return;
  if (!fs.existsSync(PYTHON_BIN)) {
    console.error(`[placement] python missing at ${PYTHON_BIN}`);
    return;
  }
  let token = "";
  try { token = fs.readFileSync(controlTokenPath(), "utf8").trim(); } catch {}
  if (!token) return; // control server not up yet — retried on next toggle/restart
  const child = spawn(PYTHON_BIN, [path.join(__dirname, "placement.py")], {
    cwd: __dirname,
    env: {
      ...process.env,
      FACE_CONTROL_TOKEN: token,
      FACE_CONTROL_PORT: String(CONTROL_PORT),
      FACE_CONTROL_TOKEN_FILE: controlTokenPath(),
    },
    stdio: ["ignore", "pipe", "pipe"],
    detached: false,
  });
  child.stdout.pipe(backendLogStream());
  child.stderr.pipe(backendLogStream());
  child.on("exit", (code) => {
    console.log(`[placement] engine exited (${code})`);
    if (placementProc === child) placementProc = null;
  });
  child.on("error", (error) => console.error(`[placement] spawn failed: ${error.message}`));
  placementProc = child;
}

function killPlacement() {
  if (!placementProc) return;
  const child = placementProc;
  placementProc = null;
  child.kill("SIGTERM");
}

function setPlacementEnabled(on) {
  state.save({ layoutEnabled: Boolean(on) });
  if (on) spawnPlacement();
  else killPlacement();
  buildTrayMenu();
}

// ---- cursor gaze bridge ---------------------------------------------------
let cursorPoll = null;
let lastCursorKey = null;
let cursorGazeWanted = false;

function sendCursorPosition() {
  if (!win || win.isDestroyed() || !win.isVisible()) return;
  const point = screen.getCursorScreenPoint();
  const bounds = win.getBounds();
  const x = Math.round(point.x - bounds.x);
  const y = Math.round(point.y - bounds.y);
  const key = `${x},${y}`;
  if (key === lastCursorKey) return;
  lastCursorKey = key;
  win.webContents.send("shell:cursor", { x, y });
}

function setCursorTracking(enabled) {
  if (enabled) {
    if (cursorPoll) return;
    lastCursorKey = null;
    sendCursorPosition();
    cursorPoll = setInterval(sendCursorPosition, 50);
  } else if (cursorPoll) {
    clearInterval(cursorPoll);
    cursorPoll = null;
    lastCursorKey = null;
  }
}

function syncCursorTracking() {
  setCursorTracking(Boolean(cursorGazeWanted && win && !win.isDestroyed() && win.isVisible()));
}

// ---- approval KUI bridge ---------------------------------------------------
function approvalClient() {
  if (!kui) kui = KuiClient.fromKernelDir(KERNEL_DIR);
  return kui;
}

ipcMain.handle("shell:get-mode", () => mode);
ipcMain.handle("shell:get-colors", () => state.load().colors);
ipcMain.handle("shell:get-bus-token", () => readBusToken());
ipcMain.handle("shell:get-bus-config", () => ({ host: BUS_HOST, port: BUS_PORT, tokenFile: BUS_TOKEN_FILE }));
ipcMain.handle("shell:hud-control", (_e, command) => executeHudControl(command));
ipcMain.handle("shell:approval-respond", async (_e, request, decision, options = {}) => {
  if (!request || request.tier === "T3") return { ok: false, error: "T3 is summon-only on the HUD" };
  try {
    const result = await approvalClient().respondToApproval(request, decision, options);
    return { ok: true, result };
  } catch (error) {
    return { ok: false, error: error.message || String(error) };
  }
});
ipcMain.handle("shell:summon-approver", async () => {
  if (!fs.existsSync(APPROVER_BIN)) {
    return { ok: false, error: `approver panel binary not found at ${APPROVER_BIN}` };
  }
  try {
    const child = spawn(APPROVER_BIN, [
      "--socket", path.join(KERNEL_DIR, "run", "kernel-ui.sock"),
      "--token-file", path.join(KERNEL_DIR, "run", "ui.token"),
    ], { detached: true, stdio: "ignore" });
    child.unref();
    return { ok: true };
  } catch (error) {
    return { ok: false, error: error.message || String(error) };
  }
});
ipcMain.on("shell:set-mode", (_e, m) => { if (m === "compact" || m === "expanded") setMode(m); });
ipcMain.on("shell:gaze-mode", (_e, m) => {
  if (m === "cursor" || m === "face") {
    cursorGazeWanted = m === "cursor";
    syncCursorTracking();
  }
});
ipcMain.on("shell:activate", activate);
ipcMain.on("colorpicker:submit", (_e, { target, hex }) => {
  if ((target === "primary" || target === "secondary") && /^#[0-9a-fA-F]{6}$/.test(hex)) applyColor(target, hex);
  if (colorPickerWin && !colorPickerWin.isDestroyed()) colorPickerWin.close();
});
ipcMain.on("colorpicker:cancel", () => {
  if (colorPickerWin && !colorPickerWin.isDestroyed()) colorPickerWin.close();
});

// ---- lifecycle -------------------------------------------------------------
const SUMMON_KEY = "Control+Alt+Space";
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) app.exit(0);
app.on("second-instance", () => {
  if (!win || win.isDestroyed()) return;
  winVisible = true;
  activate();
  win.webContents.send("shell:focus-input");
  buildTrayMenu();
});

app.whenReady().then(async () => {
  if (!gotLock) return;
  // ECS (castlabs fork): install/verify the Widevine CDM before any webview panel
  // can ask for EME — required for DRM playback (Spotify). Degrades gracefully on
  // stock Electron where the components API does not exist.
  try {
    const { components } = require("electron");
    if (components?.whenReady) {
      await components.whenReady();
      console.log("[widevine] components ready:", JSON.stringify(components.status?.() || {}));
    } else {
      console.warn("[widevine] components API missing — stock electron, no DRM playback");
    }
  } catch (err) {
    console.warn("[widevine] init failed, continuing without DRM:", err.message);
  }
  // P0.10 is typed-chat only: mic capture is deliberately disabled in the renderer,
  // so the shell must not prompt for or implicitly grant media permissions.
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);

  panels.init({ stateModule: state, trayDirty: () => buildTrayMenu() });
  importHoverStateOnce();
  createTray();
  startControlServer();
  spawnPlacement();
  busHealthy = await ensureBackend();
  watchBusRecovery();
  createWindow();
  panels.restorePanels();

  globalShortcut.register(SUMMON_KEY, () => {
    if (!win || win.isDestroyed()) return;
    winVisible = true;
    activate();
    win.webContents.send("shell:focus-input");
    buildTrayMenu();
  });
  globalShortcut.register("Control+Alt+N", () => panels.activate(panels.createPanel()));
  globalShortcut.register("Control+Alt+G", () => panels.ghostToggleUnderCursor());
});

app.on("will-quit", () => globalShortcut.unregisterAll());
app.on("window-all-closed", () => {
  // Menu-bar resident app: no-window is not quit on macOS.
});
app.on("before-quit", () => {
  killPlacement();
  panels.shutdown();
  if (kui) kui.close();
  if (spawnedKernel) spawnedKernel.kill("SIGTERM");
});

process.on("SIGTERM", () => app.quit());
process.on("SIGINT", () => app.quit());
