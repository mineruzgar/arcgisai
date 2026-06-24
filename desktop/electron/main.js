const { app, BrowserWindow, ipcMain, session } = require("electron");
const path = require("path");
const { spawn } = require("child_process");
const { loadConfig, saveConfig, checkApiHealth, normalizeConfig, API_PORT } = require("./config-store");

let mainWindow = null;
let pythonProcess = null;
const mapWindows = new Set();
let sayProcess = null;
let appConfig = null;

const MACOS_TTS_VOICES = ["Yelda", "Melisa", "Filiz", "Cem"];

function getProjectRoot() {
  return path.resolve(__dirname, "..", "..");
}

function canRunLocalApi() {
  if (app.isPackaged) return false;
  const fs = require("fs");
  return fs.existsSync(path.join(getProjectRoot(), "api_server.py"));
}

function getPythonPath() {
  const root = getProjectRoot();
  const fs = require("fs");
  const venvWin = path.join(root, ".venv", "Scripts", "python.exe");
  const venvUnix = path.join(root, ".venv", "bin", "python3");
  if (fs.existsSync(venvWin)) return venvWin;
  if (fs.existsSync(venvUnix)) return venvUnix;
  return process.platform === "win32" ? "python" : "python3";
}

function getLocalApiUrl() {
  return `http://127.0.0.1:${API_PORT}`;
}

function startApiServer() {
  return new Promise((resolve, reject) => {
    if (!canRunLocalApi()) {
      reject(new Error("Yerel API yalnızca geliştirme ortamında kullanılabilir"));
      return;
    }

    const root = getProjectRoot();
    const python = getPythonPath();
    const apiUrl = getLocalApiUrl();

    pythonProcess = spawn(python, ["-m", "api_server"], {
      cwd: root,
      env: { ...process.env },
      stdio: ["ignore", "pipe", "pipe"],
    });

    pythonProcess.stdout.on("data", (data) => {
      console.log(`[API] ${data.toString().trim()}`);
    });

    pythonProcess.stderr.on("data", (data) => {
      console.error(`[API] ${data.toString().trim()}`);
    });

    pythonProcess.on("error", reject);

    let attempts = 0;
    const maxAttempts = 30;

    const pollHealth = () => {
      attempts += 1;
      checkApiHealth(apiUrl)
        .then(() => resolve())
        .catch(() => {
          if (attempts < maxAttempts) {
            setTimeout(pollHealth, 500);
          } else {
            reject(new Error("API sunucusuna bağlanılamadı"));
          }
        });
    };

    setTimeout(pollHealth, 1000);
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 780,
    minWidth: 800,
    minHeight: 600,
    title: "ArcGIS AI",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      autoplayPolicy: "no-user-gesture-required",
    },
  });

  mainWindow.loadFile(path.join(__dirname, "..", "src", "index.html"));

  if (process.argv.includes("--dev")) {
    mainWindow.webContents.openDevTools();
  }
}

function createMapWindow(payload) {
  const mapWindow = new BrowserWindow({
    width: 960,
    height: 720,
    minWidth: 640,
    minHeight: 480,
    title: payload?.title || payload?.map_preview?.title || "Harita Önizleme",
    webPreferences: {
      preload: path.join(__dirname, "map-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mapWindows.add(mapWindow);
  mapWindow.on("closed", () => mapWindows.delete(mapWindow));

  mapWindow.loadFile(path.join(__dirname, "..", "src", "map.html"));

  mapWindow.webContents.on("did-finish-load", () => {
    mapWindow.webContents.send("map-data", {
      ...payload,
      apiBase: appConfig?.apiBaseUrl || getLocalApiUrl(),
    });
  });

  return mapWindow;
}

ipcMain.handle("open-map-window", async (_event, payload) => {
  createMapWindow(payload);
  return true;
});

ipcMain.handle("close-map-windows", async () => {
  for (const win of mapWindows) {
    if (!win.isDestroyed()) win.close();
  }
  mapWindows.clear();
  return true;
});

ipcMain.handle("get-app-config", async () => {
  appConfig = loadConfig();
  return { ...appConfig, canUseLocalApi: canRunLocalApi() };
});

ipcMain.handle("save-app-config", async (_event, partial) => {
  appConfig = saveConfig(partial || {});
  return appConfig;
});

ipcMain.handle("test-api-connection", async (_event, partial) => {
  const candidate = normalizeConfig(partial || {});
  const result = await checkApiHealth(candidate.apiBaseUrl);
  return { ok: true, apiBaseUrl: result.apiBaseUrl, message: "Bağlantı başarılı" };
});

function stopNativeSay() {
  if (sayProcess) {
    sayProcess.kill();
    sayProcess = null;
  }
}

function runNativeSay(text, voiceIndex = 0) {
  stopNativeSay();

  if (process.platform !== "darwin") {
    return Promise.reject(new Error("Native TTS yalnızca macOS'ta"));
  }

  const clean = String(text || "").trim().slice(0, 900);
  if (!clean) return Promise.resolve(false);

  const voice = MACOS_TTS_VOICES[voiceIndex] || "Yelda";

  return new Promise((resolve, reject) => {
    sayProcess = spawn("say", ["-v", voice, "-r", "190"], {
      stdio: ["pipe", "ignore", "ignore"],
    });

    sayProcess.stdin.write(clean);
    sayProcess.stdin.end();

    sayProcess.on("close", (code) => {
      sayProcess = null;
      if (code === 0 || code === null) {
        resolve(true);
        return;
      }
      if (voiceIndex + 1 < MACOS_TTS_VOICES.length) {
        runNativeSay(text, voiceIndex + 1).then(resolve).catch(reject);
        return;
      }
      resolve(false);
    });

    sayProcess.on("error", (err) => {
      sayProcess = null;
      if (voiceIndex + 1 < MACOS_TTS_VOICES.length) {
        runNativeSay(text, voiceIndex + 1).then(resolve).catch(reject);
        return;
      }
      reject(err);
    });
  });
}

ipcMain.handle("native-speak", async (_event, payload) => {
  try {
    return await runNativeSay(payload?.text || "");
  } catch (err) {
    console.error("[TTS]", err.message);
    return false;
  }
});

ipcMain.handle("native-speak-stop", () => {
  stopNativeSay();
  return true;
});

ipcMain.handle("restart-app", async () => {
  app.relaunch();
  app.quit();
  return true;
});

function stopApiServer() {
  if (pythonProcess) {
    pythonProcess.kill();
    pythonProcess = null;
  }
}

async function bootstrapApi() {
  appConfig = loadConfig();

  if (appConfig.mode === "local") {
    if (!canRunLocalApi()) {
      console.warn("[API] Yerel mod seçili ancak bu kurulumda yerel API yok.");
      return;
    }
    await startApiServer();
    return;
  }

  if (!appConfig.apiBaseUrl) {
    console.warn("[API] Uzak sunucu adresi henüz yapılandırılmadı.");
    return;
  }

  try {
    await checkApiHealth(appConfig.apiBaseUrl);
    console.log(`[API] Uzak sunucuya bağlandı: ${appConfig.apiBaseUrl}`);
  } catch (err) {
    console.warn(`[API] Uzak sunucu henüz erişilemiyor (${appConfig.apiBaseUrl}): ${err.message}`);
  }
}

app.whenReady().then(async () => {
  const mediaPermissions = new Set(["media", "microphone", "audioCapture"]);

  session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback) => {
    callback(mediaPermissions.has(permission));
  });

  session.defaultSession.setPermissionCheckHandler((_webContents, permission) => {
    return mediaPermissions.has(permission);
  });

  try {
    await bootstrapApi();
    createWindow();
  } catch (err) {
    console.error("Başlatma hatası:", err.message);
    const cfg = loadConfig();
    if (cfg.mode === "local" && canRunLocalApi()) {
      app.quit();
    } else {
      createWindow();
    }
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  stopApiServer();
  if (process.platform !== "darwin") {
    app.quit();
  }
});

app.on("before-quit", () => {
  stopApiServer();
});
