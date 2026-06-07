const { app, BrowserWindow } = require("electron");
const path = require("path");
const { spawn } = require("child_process");
const http = require("http");

const API_PORT = 8765;
const API_URL = `http://127.0.0.1:${API_PORT}`;

let mainWindow = null;
let pythonProcess = null;

function getProjectRoot() {
  return path.resolve(__dirname, "..", "..");
}

function getPythonPath() {
  const root = getProjectRoot();
  const venvPython = path.join(root, ".venv", "bin", "python3");
  const fs = require("fs");
  return fs.existsSync(venvPython) ? venvPython : "python3";
}

function startApiServer() {
  return new Promise((resolve, reject) => {
    const root = getProjectRoot();
    const python = getPythonPath();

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

    const checkHealth = () => {
      attempts += 1;
      const req = http.get(`${API_URL}/api/health`, (res) => {
        if (res.statusCode === 200) {
          resolve();
        } else if (attempts < maxAttempts) {
          setTimeout(checkHealth, 500);
        } else {
          reject(new Error("API sunucusu başlatılamadı"));
        }
      });
      req.on("error", () => {
        if (attempts < maxAttempts) {
          setTimeout(checkHealth, 500);
        } else {
          reject(new Error("API sunucusuna bağlanılamadı"));
        }
      });
      req.end();
    };

    setTimeout(checkHealth, 1000);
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
    },
  });

  mainWindow.loadFile(path.join(__dirname, "..", "src", "index.html"));

  if (process.argv.includes("--dev")) {
    mainWindow.webContents.openDevTools();
  }
}

function stopApiServer() {
  if (pythonProcess) {
    pythonProcess.kill();
    pythonProcess = null;
  }
}

app.whenReady().then(async () => {
  try {
    await startApiServer();
    createWindow();
  } catch (err) {
    console.error("Başlatma hatası:", err.message);
    app.quit();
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
