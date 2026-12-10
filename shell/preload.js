const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("faceShell", {
  getMode: () => ipcRenderer.invoke("shell:get-mode"),
  getColors: () => ipcRenderer.invoke("shell:get-colors"),
  getBusToken: () => ipcRenderer.invoke("shell:get-bus-token"),
  getBusConfig: () => ipcRenderer.invoke("shell:get-bus-config"),
  onMode: (cb) => ipcRenderer.on("shell:mode", (_e, m) => cb(m)),
  onColors: (cb) => ipcRenderer.on("shell:colors", (_e, c) => cb(c)),
  onFocusInput: (cb) => ipcRenderer.on("shell:focus-input", () => cb()),
  onCursor: (cb) => ipcRenderer.on("shell:cursor", (_e, p) => cb(p)),
  onVisibility: (cb) => ipcRenderer.on("shell:visibility", (_e, visible) => cb(visible)),
  setMode: (m) => ipcRenderer.send("shell:set-mode", m),
  setGazeMode: (m) => ipcRenderer.send("shell:gaze-mode", m),
  controlHud: (command) => ipcRenderer.invoke("shell:hud-control", command),
  controlPanel: (command) => ipcRenderer.invoke("shell:panel-control", command),
  approvalRespond: (request, decision, options) => ipcRenderer.invoke("shell:approval-respond", request, decision, options),
  summonApprover: () => ipcRenderer.invoke("shell:summon-approver"),
  activate: () => ipcRenderer.send("shell:activate"),
});
