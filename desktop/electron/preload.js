const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("arcgisAI", {
  apiBaseUrl: "http://127.0.0.1:8765",
});
