const fs = require("fs");
const path = require("path");
const http = require("http");
const https = require("https");
const { app } = require("electron");

const API_PORT = 8765;

const DEFAULT_CONFIG = {
  mode: "local",
  apiHost: "127.0.0.1",
  apiPort: API_PORT,
  useHttps: false,
};

function isPackagedApp() {
  try {
    return Boolean(app.isPackaged);
  } catch {
    return false;
  }
}

function defaultModeForInstall() {
  return isPackagedApp() ? "remote" : "local";
}

function getConfigPath() {
  return path.join(app.getPath("userData"), "desktop-config.json");
}

function normalizeConfig(raw = {}) {
  const mode = raw.mode === "remote" ? "remote" : "local";
  let apiHost = String(raw.apiHost || DEFAULT_CONFIG.apiHost).trim();
  let apiPort = parseInt(raw.apiPort, 10) || API_PORT;
  let useHttps = Boolean(raw.useHttps);

  if (apiHost.startsWith("http://") || apiHost.startsWith("https://")) {
    try {
      const parsed = new URL(apiHost);
      apiHost = parsed.hostname;
      apiPort = parsed.port ? parseInt(parsed.port, 10) : parsed.protocol === "https:" ? 443 : 80;
      useHttps = parsed.protocol === "https:";
    } catch {
      /* hostname olarak kullan */
    }
  }

  if (mode === "local") {
    return {
      mode,
      apiHost: "127.0.0.1",
      apiPort: API_PORT,
      useHttps: false,
      apiBaseUrl: `http://127.0.0.1:${API_PORT}`,
      needsSetup: false,
    };
  }

  const scheme = useHttps ? "https" : "http";
  const apiBaseUrl = apiHost ? `${scheme}://${apiHost}:${apiPort}` : "";

  return {
    mode,
    apiHost,
    apiPort,
    useHttps,
    apiBaseUrl,
    needsSetup: !apiHost,
  };
}

function loadConfig() {
  const configPath = getConfigPath();
  let raw = {};
  const hasFile = fs.existsSync(configPath);

  try {
    if (hasFile) {
      raw = JSON.parse(fs.readFileSync(configPath, "utf8"));
    } else {
      raw = {
        mode: defaultModeForInstall(),
        apiHost: "",
        apiPort: API_PORT,
        useHttps: false,
      };
    }
  } catch (err) {
    console.warn("[config] Okunamadı, varsayılan kullanılıyor:", err.message);
    raw = { mode: defaultModeForInstall(), apiHost: "", apiPort: API_PORT };
  }

  const normalized = normalizeConfig(raw);
  return {
    ...normalized,
    isPackaged: isPackagedApp(),
    isFirstRun: !hasFile,
  };
}

function saveConfig(partial) {
  const current = loadConfig();
  const merged = normalizeConfig({ ...current, ...partial });
  const configPath = getConfigPath();
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  fs.writeFileSync(
    configPath,
    JSON.stringify(
      {
        mode: merged.mode,
        apiHost: merged.apiHost,
        apiPort: merged.apiPort,
        useHttps: merged.useHttps,
      },
      null,
      2
    ),
    "utf8"
  );
  return merged;
}

function checkApiHealth(apiBaseUrl, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    const normalized = String(apiBaseUrl || "").replace(/\/$/, "");
    if (!normalized) {
      reject(new Error("Sunucu adresi boş"));
      return;
    }

    let origin;
    try {
      const withScheme = /^https?:\/\//i.test(normalized) ? normalized : `http://${normalized}`;
      origin = new URL(withScheme).origin;
    } catch {
      reject(new Error("Geçersiz sunucu adresi"));
      return;
    }

    const lib = origin.startsWith("https:") ? https : http;
    const req = lib.get(`${origin}/api/health`, (res) => {
      res.resume();
      if (res.statusCode === 200) {
        resolve({ ok: true, apiBaseUrl: origin });
      } else {
        reject(new Error(`Sunucu yanıtı: HTTP ${res.statusCode}`));
      }
    });

    req.setTimeout(timeoutMs, () => {
      req.destroy();
      reject(new Error("Bağlantı zaman aşımı"));
    });
    req.on("error", (err) => {
      reject(new Error(err.message || "Bağlantı kurulamadı"));
    });
    req.end();
  });
}

module.exports = {
  API_PORT,
  DEFAULT_CONFIG,
  loadConfig,
  saveConfig,
  normalizeConfig,
  checkApiHealth,
};
