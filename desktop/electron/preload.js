const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("arcgisAI", {
  apiBaseUrl: "http://127.0.0.1:8765",
  openMapWindow: (payload) => ipcRenderer.invoke("open-map-window", payload),
  closeMapWindows: () => ipcRenderer.invoke("close-map-windows"),
  nativeSpeak: (text) => ipcRenderer.invoke("native-speak", { text }),
  stopNativeSpeak: () => ipcRenderer.invoke("native-speak-stop"),
  platform: process.platform,
});
