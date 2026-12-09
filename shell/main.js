if (process.env.ELECTRON_RUN_AS_NODE) {
  throw new Error("ELECTRON_RUN_AS_NODE is set; launch through `npm start` (the script unsets it).");
}

const { app, BrowserWindow, Tray, Menu, screen, nativeImage, ipcMain, session, globalShortcut } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");
const http = require("http");
const os = require("os");
const state = require("./state");
const { normalizeCommand, targetPosition } = require("./hudControl");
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
  if (!win || win.isDestroyed()) return;
  app.focus({ steal: true });
  win.show();
  win.focus();
  win.webContents.focus();
}

let dockRestored = false;
function assertSpaceFlags() {
  if (!win || win.isDestroyed()) return;
  // Re-applying these every 5s churns macOS activation (the window or its parent
  // terminal steals focus mid-typing), so only touch what is actually wrong.
  if (!win.isAlwaysOnTop()) win.setAlwaysOnTop(true, "screen-saver");
  if (typeof win.isVisibleOnAllWorkspaces !== "function" || !win.isVisibleOnAllWorkspaces()) {
    win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    // visibleOnFullScreen flips the process to accessory/UIElement; restore focusability once.
    dockRestored = false;
  }
  if (!dockRestored) {
    app.dock?.show();
    dockRestored = true;
  }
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

  assertSpaceFlags();
  win.setOpacity(0.6);
  setInterval(assertSpaceFlags, 5000).unref();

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
    assertSpaceFlags();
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
const SWATCHES = [
  ["Cyan", "#00F3FF"], ["Magenta", "#FF2BD6"], ["Amber", "#FFB000"],
  ["Red", "#FF3B3B"], ["Violet", "#8B5CF6"], ["Green", "#39FF6A"],
];
const COLOR_LABELS = { primary: "Primary (frame / callsign)", secondary: "Secondary (status readout)" };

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

function buildTrayMenu() {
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
  // P0.10 is typed-chat only: mic capture is deliberately disabled in the renderer,
  // so the shell must not prompt for or implicitly grant media permissions.
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);

  createTray();
  busHealthy = await ensureBackend();
  watchBusRecovery();
  createWindow();

  globalShortcut.register(SUMMON_KEY, () => {
    if (!win || win.isDestroyed()) return;
    winVisible = true;
    activate();
    win.webContents.send("shell:focus-input");
    buildTrayMenu();
  });
});

app.on("will-quit", () => globalShortcut.unregisterAll());
app.on("window-all-closed", () => {
  // Menu-bar resident app: no-window is not quit on macOS.
});
app.on("before-quit", () => {
  if (kui) kui.close();
  if (spawnedKernel) spawnedKernel.kill("SIGTERM");
});
