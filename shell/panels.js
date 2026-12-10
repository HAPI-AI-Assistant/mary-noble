// Panel window manager — HOVER's multi-window webview panels merged into Mary's shell.
// A panel is a frameless floating webview in cyberpunk chrome: ghost-capable, resizable,
// compact/expanded, fade-on-idle. The manager is self-contained; tray and colors live
// in main.js and reach panels through the exported iterators/state.
const { BrowserWindow, screen, ipcMain, app } = require("electron");
const path = require("path");
const { assertSpaceFlags, activateWindow } = require("./windowKit");

const MARGIN = 24;
const MIN_W = 240;
const MIN_H = 180;
const COMPACT_DEFAULT = { width: 460, height: 400 };
const EXPANDED_DEFAULT = { width: 980, height: 700 };
const DEFAULT_FADE_OPACITY = 0.05;
const MIN_FADE_OPACITY = 0.05;
const MAX_FADE_OPACITY = 0.95;
const IDLE_MS = 5000;

// rec = { id, win, mode, ghost, opacity, fadeOpacity, resizeTimer, resizeDir, resizeStartBounds, resizeStartCursor }
const windows = new Map();
let quitting = false;
let lastFocusedId = null;
let saveTimer = null;
let state = null;          // injected shell state module
let onTrayDirty = () => {}; // injected tray rebuild callback

function init({ stateModule, trayDirty }) {
  state = stateModule;
  onTrayDirty = trayDirty || onTrayDirty;
  registerIpc();
  hookGuestPopups();
}


// Popup hardening (spec/09): the webview DOM new-window event is not reliable for
// noopener/feature-bearing window.open calls (e.g. Spotify's DRM-fallback popup).
// Deny every guest popup at the main-process level and route http(s) back into the
// owning panel instead — no stray OS windows ever escape.
function hookGuestPopups() {
  app.on("web-contents-created", (_event, contents) => {
    if (contents.getType() !== "webview") return;
    contents.setWindowOpenHandler(({ url }) => {
      if (/^https?:\/\//.test(url)) {
        const host = contents.hostWebContents;
        if (host && !host.isDestroyed()) host.send("panel:navigate", url);
      }
      return { action: "deny" };
    });
    // Panels must look like desktop Chrome, not Electron — otherwise sites like
    // Spotify serve the mobile/limited player or a get-the-app fallback page.
    const ua = contents.getUserAgent().replace(/\s*Electron\/\S+/, "");
    contents.setUserAgent(ua);
  });
}

function persistPanels() {
  if (quitting) return; // teardown: closed events during quit must not erode state
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    state.save({ panels: panelRecords() });
  }, 300);
}

function panelRecords() {
  return [...windows.values()].map((rec) => ({
    id: rec.id,
    url: rec.url || null,
    mode: rec.mode,
    ghost: rec.ghost,
    opacity: rec.opacity,
    fadeOpacity: rec.fadeOpacity,
    bounds: rec.win && !rec.win.isDestroyed() ? rec.win.getBounds() : rec.lastBounds,
  }));
}

function persistPanelsSync() {
  clearTimeout(saveTimer);
  state.save({ panels: panelRecords() });
}

function nextPanelId() {
  const s = state.load();
  const id = "w" + (s.nextId || 1);
  state.save({ nextId: (s.nextId || 1) + 1 });
  return id;
}

function defaultBounds() {
  const wa = screen.getPrimaryDisplay().workArea;
  const offset = (windows.size % 6) * 40; // cascade new panels
  return {
    x: wa.x + wa.width - COMPACT_DEFAULT.width - MARGIN - offset,
    y: wa.y + wa.height - COMPACT_DEFAULT.height - MARGIN - offset,
    ...COMPACT_DEFAULT,
  };
}

function activate(rec) {
  if (!rec || !rec.win || rec.win.isDestroyed()) return;
  activateWindow(rec.win);
}

function recForSender(sender) {
  for (const rec of windows.values()) {
    if (rec.win && !rec.win.isDestroyed() && rec.win.webContents === sender) return rec;
  }
  return null;
}

function createPanel(opts = {}) {
  const id = opts.id || nextPanelId();
  const bounds = opts.bounds || defaultBounds();
  const rec = {
    id,
    win: null,
    mode: opts.mode || "compact",
    ghost: false, // session-only: never restore click-through across launches
    opacity: opts.opacity != null ? opts.opacity : 0.85,
    fadeOpacity: opts.fadeOpacity != null ? opts.fadeOpacity : DEFAULT_FADE_OPACITY,
    url: opts.url || state.load().homeUrl,
    resizeTimer: null,
    lastBounds: bounds,
    boundsByMode: {},
  };

  const win = new BrowserWindow({
    ...bounds,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: false,
    movable: true,
    skipTaskbar: true,
    acceptFirstMouse: true,
    show: false,
    backgroundColor: "#00000000",
    webPreferences: {
      preload: path.join(__dirname, "panelPreload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true, // spec/09 invariant: webview inside panels only, never the main HUD
      autoplayPolicy: "no-user-gesture-required",
    },
  });
  rec.win = win;
  windows.set(id, rec);

  assertSpaceFlags(win);
  win.setOpacity(rec.mode === "compact" ? rec.opacity : Math.max(rec.opacity, 0.95));
  if (rec.ghost) win.setIgnoreMouseEvents(true, { forward: true });

  win.on("moved", () => {
    if (!win.isDestroyed()) { rec.lastBounds = win.getBounds(); persistPanels(); }
  });
  win.on("show", () => assertSpaceFlags(win));
  win.on("focus", () => { lastFocusedId = id; onTrayDirty(); });
  win.on("closed", () => {
    if (rec.resizeTimer) clearInterval(rec.resizeTimer);
    if (rec.spaceTimer) clearInterval(rec.spaceTimer);
    if (rec.fadeTimer) clearInterval(rec.fadeTimer);
    windows.delete(id);
    persistPanels();
    onTrayDirty();
  });

  win.loadFile(path.join(__dirname, "panel-renderer", "index.html"), { query: { win: id } });
  win.once("ready-to-show", () => {
    win.show();
    assertSpaceFlags(win);
    win.webContents.send("panel:ghost", rec.ghost);
    win.webContents.send("panel:colors", state.load().colors);
  });
  rec.spaceTimer = setInterval(() => assertSpaceFlags(win), 10000);
  if (rec.spaceTimer.unref) rec.spaceTimer.unref();
  startFadeWatch(rec);
  onTrayDirty();
  return rec;
}

// ---- mode ------------------------------------------------------------------
function setPanelMode(rec, next) {
  if (!rec || !rec.win || rec.win.isDestroyed() || rec.mode === next) return;
  const win = rec.win;
  rec.boundsByMode[rec.mode] = win.getBounds();
  const b = win.getBounds();
  const wa = screen.getDisplayMatching(b).workArea;
  const def = next === "expanded" ? EXPANDED_DEFAULT : COMPACT_DEFAULT;
  const width = Math.min(def.width, wa.width);
  const height = Math.min(def.height, wa.height);
  // grow out of the panel's bottom-right corner, kept on-screen — unless this
  // window already has a remembered layout for the target mode
  const fallback = {
    x: Math.max(wa.x, Math.min(b.x + b.width - width, wa.x + wa.width - width)),
    y: Math.max(wa.y, Math.min(b.y + b.height - height, wa.y + wa.height - height)),
    width, height,
  };
  win.setBounds(rec.boundsByMode[next] || fallback);
  win.setOpacity(next === "expanded" ? Math.max(rec.opacity, 0.95) : rec.opacity);
  rec.mode = next;
  rec.lastBounds = win.getBounds();
  win.webContents.send("panel:mode", next);
  if (next === "expanded") activate(rec);
  persistPanels();
  onTrayDirty();
}

// ---- fade-on-hover ----------------------------------------------------------
// idle-based fade: panel melts away when unused; ANY cursor presence over the
// window counts as activity and restores it. mouse events over the webview never
// reach the host renderer, so hit-testing happens against the OS cursor.
function baseOpacity(rec) {
  return rec.mode === "compact" ? rec.opacity : Math.max(rec.opacity, 0.95);
}

let fadeOnHoverCached = true;
setInterval(() => { if (state) fadeOnHoverCached = state.load().fadeOnHover !== false; }, 1000).unref();

function startFadeWatch(rec) {
  rec.currentOpacity = baseOpacity(rec);
  rec.lastActive = Date.now();
  rec.fadeTimer = setInterval(() => {
    if (!rec.win || rec.win.isDestroyed() || rec.ghost) return;
    if (!rec.win.isVisible()) return;
    const pt = screen.getCursorScreenPoint();
    const b = rec.win.getBounds();
    const overWindow = pt.x >= b.x && pt.x < b.x + b.width && pt.y >= b.y && pt.y < b.y + b.height;
    if (overWindow) rec.lastActive = Date.now();
    const idle = Date.now() - rec.lastActive > IDLE_MS;
    const target = (fadeOnHoverCached && idle) ? rec.fadeOpacity : baseOpacity(rec);
    const cur = rec.currentOpacity != null ? rec.currentOpacity : target;
    const diff = target - cur;
    if (Math.abs(diff) < 0.01) {
      if (cur !== target) { rec.currentOpacity = target; rec.win.setOpacity(target); }
      return;
    }
    rec.currentOpacity = cur + diff * 0.1; // ~500ms time constant at 50ms ticks
    rec.win.setOpacity(rec.currentOpacity);
  }, 50);
  if (rec.fadeTimer.unref) rec.fadeTimer.unref();
}

// ---- resize engine ---------------------------------------------------------
// Renderer reports drag start/end on edge handles; while active we poll the OS
// cursor (robust even when the pointer leaves the window) and recompute bounds.
function beginResize(rec, dir) {
  if (!rec || rec.resizeTimer || !/^[nsew]{1,2}$/.test(dir)) return;
  rec.resizeDir = dir;
  rec.resizeStartBounds = rec.win.getBounds();
  rec.resizeStartCursor = screen.getCursorScreenPoint();
  rec.resizeTimer = setInterval(() => {
    if (!rec.win || rec.win.isDestroyed()) return endResize(rec);
    const cur = screen.getCursorScreenPoint();
    const dx = cur.x - rec.resizeStartCursor.x;
    const dy = cur.y - rec.resizeStartCursor.y;
    const b = rec.resizeStartBounds;
    let { x, y, width, height } = b;
    if (dir.includes("e")) width = Math.max(MIN_W, b.width + dx);
    if (dir.includes("s")) height = Math.max(MIN_H, b.height + dy);
    if (dir.includes("w")) { width = Math.max(MIN_W, b.width - dx); x = b.x + (b.width - width); }
    if (dir.includes("n")) { height = Math.max(MIN_H, b.height - dy); y = b.y + (b.height - height); }
    rec.win.setBounds({ x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height) });
  }, 16);
}

function endResize(rec) {
  if (!rec || !rec.resizeTimer) return;
  clearInterval(rec.resizeTimer);
  rec.resizeTimer = null;
  if (rec.win && !rec.win.isDestroyed()) {
    rec.lastBounds = rec.win.getBounds();
    persistPanels();
  }
}

// ---- ghost -----------------------------------------------------------------
function setGhost(rec, on) {
  if (!rec || !rec.win || rec.win.isDestroyed()) return;
  rec.ghost = Boolean(on);
  rec.win.setIgnoreMouseEvents(rec.ghost, { forward: true });
  rec.win.webContents.send("panel:ghost", rec.ghost);
  persistPanels();
  onTrayDirty();
}

function ghostToggleUnderCursor() {
  const pt = screen.getCursorScreenPoint();
  for (const rec of windows.values()) {
    if (!rec.win || rec.win.isDestroyed() || !rec.win.isVisible()) continue;
    const b = rec.win.getBounds();
    if (pt.x >= b.x && pt.x < b.x + b.width && pt.y >= b.y && pt.y < b.y + b.height) {
      setGhost(rec, !rec.ghost);
      return;
    }
  }
  const rec = windows.get(lastFocusedId) || [...windows.values()][0];
  if (rec) setGhost(rec, !rec.ghost);
}

function setFadeOpacity(rec, value) {
  if (!rec || !rec.win || rec.win.isDestroyed() || typeof value !== "number") return;
  rec.fadeOpacity = Math.min(MAX_FADE_OPACITY, Math.max(MIN_FADE_OPACITY, value));
  rec.win.webContents.send("panel:fade-opacity", rec.fadeOpacity);
  persistPanels();
  onTrayDirty();
}

// ---- lookups / summaries -----------------------------------------------------
function windowSummary(rec) {
  const b = rec.win && !rec.win.isDestroyed() ? rec.win.getBounds() : rec.lastBounds;
  return { id: rec.id, url: rec.url, mode: rec.mode, opacity: rec.opacity, fadeOpacity: rec.fadeOpacity, ghost: rec.ghost, bounds: b };
}

function findPanel(id) {
  if (windows.has(id)) return windows.get(id);
  // convenience: "active" resolves to the most recently focused panel
  if ((id === "active" || id == null) && windows.size) return windows.get(lastFocusedId) || [...windows.values()][0];
  return null;
}

function allPanels() { return [...windows.values()]; }

function eachWebContents(cb) {
  for (const rec of windows.values()) {
    if (rec.win && !rec.win.isDestroyed()) cb(rec.win.webContents);
  }
}

function shutdown() {
  quitting = true;
  // final synchronous persist while all window objects still exist
  persistPanelsSync();
}

// ---- restore -----------------------------------------------------------------
function restorePanels() {
  const saved = state.load();
  if (saved.panels && saved.panels.length) {
    for (const w of saved.panels) {
      createPanel({ id: w.id, url: w.url || saved.homeUrl, mode: w.mode || "compact", ghost: w.ghost, opacity: w.opacity, fadeOpacity: w.fadeOpacity, bounds: w.bounds });
    }
    const maxN = Math.max(...saved.panels.map((w) => parseInt((w.id || "w0").slice(1), 10) || 0), 0);
    if ((saved.nextId || 1) <= maxN) state.save({ nextId: maxN + 1 });
  }
}

// ---- ipc -------------------------------------------------------------------
// channel namespace is panel:* — the HUD window owns shell:* and they must not collide.
function registerIpc() {
  ipcMain.handle("panel:get-state", (e) => {
    const rec = recForSender(e.sender);
    if (!rec) return null;
    return { id: rec.id, mode: rec.mode, ghost: rec.ghost, opacity: rec.opacity, fadeOpacity: rec.fadeOpacity, url: rec.url, colors: state.load().colors, homeUrl: state.load().homeUrl };
  });
  ipcMain.on("panel:set-mode", (e, m) => {
    if (m === "compact" || m === "expanded") setPanelMode(recForSender(e.sender), m);
  });
  ipcMain.on("panel:resize-start", (e, dir) => beginResize(recForSender(e.sender), dir));
  ipcMain.on("panel:resize-end", (e) => endResize(recForSender(e.sender)));
  ipcMain.on("panel:set-ghost", (e, v) => setGhost(recForSender(e.sender), v));
  ipcMain.on("panel:set-opacity", (e, v) => {
    // Backwards-compatible alias: the visible opacity control means fade opacity.
    setFadeOpacity(recForSender(e.sender), v);
  });
  ipcMain.on("panel:set-fade-opacity", (e, v) => setFadeOpacity(recForSender(e.sender), v));
  ipcMain.on("panel:navigated", (e, url) => {
    const rec = recForSender(e.sender);
    if (rec) rec.lastActive = Date.now();
    if (rec && typeof url === "string" && /^https?:\/\//.test(url)) {
      rec.url = url;
      persistPanels();
      onTrayDirty();
    }
  });
  ipcMain.on("panel:activate", (e) => activate(recForSender(e.sender)));
  ipcMain.on("panel:close-window", (e) => {
    const rec = recForSender(e.sender);
    if (rec && rec.win && !rec.win.isDestroyed()) rec.win.close();
  });
}

module.exports = {
  init, createPanel, setPanelMode, setGhost, setFadeOpacity, activate,
  ghostToggleUnderCursor, findPanel, allPanels, eachWebContents, windowSummary,
  restorePanels, persistPanels, shutdown,
};
