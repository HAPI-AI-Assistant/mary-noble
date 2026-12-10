const { contextBridge, ipcRenderer } = require("electron");

// panel window bridge — same surface as legacy HOVER's shell preload,
// channels renamed panel:* so they cannot collide with the HUD's shell:* namespace.
contextBridge.exposeInMainWorld("hoverShell", {
  getState: () => ipcRenderer.invoke("panel:get-state"),
  onMode: (cb) => ipcRenderer.on("panel:mode", (_e, m) => cb(m)),
  onColors: (cb) => ipcRenderer.on("panel:colors", (_e, c) => cb(c)),
  onGhost: (cb) => ipcRenderer.on("panel:ghost", (_e, g) => cb(g)),
  onOpacity: (cb) => ipcRenderer.on("panel:opacity", (_e, o) => cb(o)),
  onFadeOpacity: (cb) => ipcRenderer.on("panel:fade-opacity", (_e, o) => cb(o)),
  onFocusInput: (cb) => ipcRenderer.on("panel:focus-input", () => cb()),
  onNavigate: (cb) => ipcRenderer.on("panel:navigate", (_e, url) => cb(url)),
  setMode: (m) => ipcRenderer.send("panel:set-mode", m),
  resizeStart: (dir) => ipcRenderer.send("panel:resize-start", dir),
  resizeEnd: () => ipcRenderer.send("panel:resize-end"),
  setGhost: (v) => ipcRenderer.send("panel:set-ghost", v),
  setOpacity: (v) => ipcRenderer.send("panel:set-opacity", v),
  setFadeOpacity: (v) => ipcRenderer.send("panel:set-fade-opacity", v),
  navigated: (url) => ipcRenderer.send("panel:navigated", url),
  activate: () => ipcRenderer.send("panel:activate"),
  closeWindow: () => ipcRenderer.send("panel:close-window"),
});
