const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("mapApp", {
  onData: (callback) => {
    ipcRenderer.on("map-data", (_event, payload) => callback(payload));
  },
});
