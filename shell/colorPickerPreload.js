const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("colorPicker", {
  submit: (target, hex) => ipcRenderer.send("colorpicker:submit", { target, hex }),
  cancel: () => ipcRenderer.send("colorpicker:cancel"),
});
