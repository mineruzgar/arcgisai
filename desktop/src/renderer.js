const DATA_FILE_ACCEPT =
  ".xlsx,.xlsm,.xls,.csv,.txt,.geojson,.json,.zip,.rar,.shp,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel,text/csv,application/geo+json,application/zip,application/x-rar-compressed,application/vnd.rar";
const SHAPEFILE_FILE_ACCEPT =
  ".zip,.rar,.shp,application/zip,application/x-rar-compressed,application/vnd.rar";

let API_BASE = window.arcgisAI?.apiBaseUrl || "http://127.0.0.1:8765";
window.__ARCGIS_API_BASE__ = API_BASE;

let liveDialog = null;
let appConfigState = null;

async function loadAppConfig() {
  if (!window.arcgisAI?.getConfig) return;
  try {
    const cfg = await window.arcgisAI.getConfig();
    appConfigState = cfg;
    if (cfg?.apiBaseUrl) {
      API_BASE = String(cfg.apiBaseUrl).replace(/\/$/, "");
      window.__ARCGIS_API_BASE__ = API_BASE;
    }
    updateConnectionStatus(cfg);
    if (liveDialog) liveDialog.apiBase = API_BASE;
    return cfg;
  } catch (err) {
    console.error("Sunucu ayarları yüklenemedi:", err);
  }
  return null;
}

function updateConnectionStatus(cfg) {
  const statusText = document.querySelector(".status-text");
  const statusDot = document.querySelector(".status-dot");
  if (!statusText) return;
  if (cfg?.needsSetup) {
    statusText.textContent = "Sunucu ayarlanmadı";
    statusText.title = "Sunucu ayarlarını açın";
    statusDot?.classList.add("status-dot-remote");
    return;
  }
  if (cfg?.mode === "remote") {
    statusText.textContent = cfg.apiHost ? `Sunucu: ${cfg.apiHost}` : "Uzak mod";
    statusText.title = cfg.apiBaseUrl || "";
    statusDot?.classList.add("status-dot-remote");
  } else {
    statusText.textContent = "Yerel API";
    statusText.title = API_BASE;
    statusDot?.classList.remove("status-dot-remote");
  }
}

function readServerSettingsForm() {
  const mode = document.querySelector('input[name="serverMode"]:checked')?.value || "local";
  const apiHost = document.getElementById("serverHostInput")?.value?.trim() || "";
  const apiPort = parseInt(document.getElementById("serverPortInput")?.value, 10) || 8765;
  const useHttps = Boolean(document.getElementById("serverHttpsInput")?.checked);
  return { mode, apiHost, apiPort, useHttps };
}

function updateServerUrlPreview() {
  const preview = document.getElementById("serverUrlPreview");
  const remoteFields = document.getElementById("serverRemoteFields");
  const form = readServerSettingsForm();
  if (!preview || !remoteFields) return;
  const isRemote = form.mode === "remote";
  remoteFields.classList.toggle("hidden", !isRemote);
  if (!isRemote) {
    preview.textContent = "http://127.0.0.1:8765";
    return;
  }
  const scheme = form.useHttps ? "https" : "http";
  preview.textContent = `${scheme}://${form.apiHost || "sunucu-adresi"}:${form.apiPort}`;
}

function setServerSettingsStatus(message, kind = "") {
  const el = document.getElementById("serverSettingsStatus");
  if (!el) return;
  el.textContent = message || "";
  el.className = `settings-status${kind ? ` settings-status-${kind}` : ""}`;
}

function openServerSettingsModal() {
  const modal = document.getElementById("serverSettingsModal");
  if (!modal) return;
  const cfg = appConfigState || { mode: "local", apiHost: "", apiPort: 8765, useHttps: false };
  const localRadio = document.querySelector('input[name="serverMode"][value="local"]');
  const remoteRadio = document.querySelector('input[name="serverMode"][value="remote"]');
  const canLocal = cfg.canUseLocalApi !== false;
  if (localRadio) {
    localRadio.disabled = !canLocal;
    localRadio.closest(".settings-radio")?.classList.toggle("settings-radio-disabled", !canLocal);
  }
  const modeInput = document.querySelector(
    `input[name="serverMode"][value="${cfg.mode === "remote" || !canLocal ? "remote" : "local"}"]`
  );
  if (modeInput) modeInput.checked = true;
  const hostInput = document.getElementById("serverHostInput");
  const portInput = document.getElementById("serverPortInput");
  const httpsInput = document.getElementById("serverHttpsInput");
  if (hostInput) hostInput.value = cfg.apiHost || "";
  if (portInput) portInput.value = cfg.apiPort || 8765;
  if (httpsInput) httpsInput.checked = Boolean(cfg.useHttps);
  updateServerUrlPreview();
  setServerSettingsStatus("");
  modal.classList.remove("hidden");
}

function closeServerSettingsModal() {
  document.getElementById("serverSettingsModal")?.classList.add("hidden");
}

function initServerSettings() {
  const openBtn = document.getElementById("serverSettingsBtn");
  const closeBtn = document.getElementById("serverSettingsClose");
  const backdrop = document.getElementById("serverSettingsBackdrop");
  const testBtn = document.getElementById("serverTestBtn");
  const saveBtn = document.getElementById("serverSaveBtn");

  openBtn?.addEventListener("click", openServerSettingsModal);
  closeBtn?.addEventListener("click", closeServerSettingsModal);
  backdrop?.addEventListener("click", closeServerSettingsModal);

  document.querySelectorAll('input[name="serverMode"]').forEach((input) => {
    input.addEventListener("change", updateServerUrlPreview);
  });
  ["serverHostInput", "serverPortInput", "serverHttpsInput"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", updateServerUrlPreview);
    document.getElementById(id)?.addEventListener("change", updateServerUrlPreview);
  });

  testBtn?.addEventListener("click", async () => {
    const form = readServerSettingsForm();
    if (form.mode === "remote" && !form.apiHost) {
      setServerSettingsStatus("Sunucu adresi girin.", "error");
      return;
    }
    setServerSettingsStatus("Bağlantı deneniyor…", "pending");
    testBtn.disabled = true;
    try {
      if (window.arcgisAI?.testApiConnection) {
        const result = await window.arcgisAI.testApiConnection(form);
        setServerSettingsStatus(result.message || "Bağlantı başarılı.", "ok");
      } else {
        const scheme = form.useHttps ? "https" : "http";
        const base = form.mode === "local" ? "http://127.0.0.1:8765" : `${scheme}://${form.apiHost}:${form.apiPort}`;
        const res = await fetch(`${base}/api/health`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        setServerSettingsStatus("Bağlantı başarılı.", "ok");
      }
    } catch (err) {
      setServerSettingsStatus(`Bağlantı başarısız: ${err.message}`, "error");
    } finally {
      testBtn.disabled = false;
    }
  });

  saveBtn?.addEventListener("click", async () => {
    const form = readServerSettingsForm();
    if (form.mode === "remote" && !form.apiHost) {
      setServerSettingsStatus("Uzak mod için sunucu adresi zorunlu.", "error");
      return;
    }
    setServerSettingsStatus("Kaydediliyor…", "pending");
    saveBtn.disabled = true;
    try {
      if (window.arcgisAI?.saveConfig) {
        await window.arcgisAI.saveConfig(form);
      }
      if (window.arcgisAI?.restartApp) {
        await window.arcgisAI.restartApp();
      } else {
        window.location.reload();
      }
    } catch (err) {
      setServerSettingsStatus(`Kayıt hatası: ${err.message}`, "error");
      saveBtn.disabled = false;
    }
  });
}

const chatMessages = document.getElementById("chatMessages");
const messageInput = document.getElementById("messageInput");
const sendBtn = document.getElementById("sendBtn");
const excelUploadBtn = document.getElementById("excelUploadBtn");
const excelFileInput = document.getElementById("excelFileInput");
const chatInputArea = document.getElementById("chatInputArea");
const phaseBadge = document.getElementById("phaseBadge");
const schemaEmpty = document.getElementById("schemaEmpty");
const schemaJson = document.getElementById("schemaJson");
const filterPreviewPanel = document.getElementById("filterPreviewPanel");
const filterPreviewStats = document.getElementById("filterPreviewStats");
const filterPreviewBody = document.getElementById("filterPreviewBody");
const schemaPanelTitle = document.getElementById("schemaPanelTitle");
const showMapBtn = document.getElementById("showMapBtn");
const dialogToggleBtn = document.getElementById("dialogToggleBtn");
const voiceStatus = document.getElementById("voiceStatus");
const soundToggleBtn = document.getElementById("soundToggleBtn");
const ttsToggleBtn = document.getElementById("ttsToggleBtn");
const fullscreenBtn = document.getElementById("fullscreenBtn");
const splitMapBtn = document.getElementById("splitMapBtn");
const reduceMotionBtn = document.getElementById("reduceMotionBtn");
const closeMapSplitBtn = document.getElementById("closeMapSplitBtn");
const popoutMapBtn = document.getElementById("popoutMapBtn");
const themeToggleBtn = document.getElementById("themeToggleBtn");
const contextPicker = document.getElementById("contextPicker");
const contextPickerHeader = document.getElementById("contextPickerHeader");
const contextPickerList = document.getElementById("contextPickerList");
const chatContextBar = document.getElementById("chatContextBar");
const activeDatastoreChip = document.getElementById("activeDatastoreChip");
const activeLayerChip = document.getElementById("activeLayerChip");
const datastoreChipWrap = document.getElementById("datastoreChipWrap");
const layerChipWrap = document.getElementById("layerChipWrap");
const pinDatastoreBtn = document.getElementById("pinDatastoreBtn");
const pinLayerBtn = document.getElementById("pinLayerBtn");
const recentCommandList = document.getElementById("recentCommandList");
const registeredDbStatus = document.getElementById("registeredDbStatus");
const registeredLayerList = document.getElementById("registeredLayerList");
const registeredDbSection = document.getElementById("registeredDbSection");
const chatTitle = document.getElementById("chatTitle");
const conversationEmpty = document.getElementById("conversationEmpty");
const newChatBtn = document.getElementById("newChatBtn");
const chatSessionList = document.getElementById("chatSessionList");

const SESSION_INDEX_KEY = "arcgis-session-index";
const DEFAULT_CONTEXT_KEY = "arcgis-default-context";

const { sound, speech, telemetry, systemHUD, commandPalette, particleField, sessionTimeline, flashCommand, toggleFullscreenHud, loadFullscreenHud, toggleReduceMotion, loadReduceMotion, loadUiTheme, cycleUiTheme, getCurrentUiTheme, setUiTheme, openMapSplit, closeMapSplit, loadMapSplit, getLastMapPayload, typewriter, decodeTypewriter, presentAssistantMessage, LiveDialog, runBootSequence, setScrollChat, sleep } =
  window.HUD;

let sessionId = null;
let isLoading = false;
let pendingQuestion = null;
let lastFilterPreview = null;
let lastSpatialContext = null;
let lastExcelMapPayload = null;
let pendingFieldMapping = null;
let pendingCoordinateMapping = null;
let pendingColumnMapping = null;

const PHASE_LABELS = {
  chatting: "Sohbet",
  schema_review: "Şema Analizi",
  publishing: "Yayınlanıyor",
  done: "Tamamlandı",
};

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (!isFormData && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(formatApiError(data.detail, res.status));
  }
  return data;
}

async function uploadExcelFile(file, coordColumns = null) {
  if (!sessionId) {
    throw new Error("Oturum henüz hazır değil.");
  }
  const form = new FormData();
  form.append("file", file);
  if (coordColumns?.lat_column) form.append("lat_column", coordColumns.lat_column);
  if (coordColumns?.lon_column) form.append("lon_column", coordColumns.lon_column);
  return api(`/api/sessions/${sessionId}/excel`, {
    method: "POST",
    body: form,
  });
}

function resetFileInputAccept() {
  if (!excelFileInput) return;
  excelFileInput.accept = DATA_FILE_ACCEPT;
  delete excelFileInput.dataset.uploadKind;
}

function openDataFileUpload({ accept = DATA_FILE_ACCEPT, kind = "data" } = {}) {
  if (!excelFileInput || isLoading) return;
  excelFileInput.accept = accept;
  excelFileInput.dataset.uploadKind = kind;
  excelFileInput.click();
}

function openShapefileUpload() {
  openDataFileUpload({ accept: SHAPEFILE_FILE_ACCEPT, kind: "shapefile" });
}

function runSavedCommand(cmd) {
  if (!cmd) return;
  if (cmd.action === "shapefile_upload") {
    openShapefileUpload();
    return;
  }
  sendMessage(cmd.text);
}

async function handleUploadedDataFile(file) {
  if (!file || isLoading) return;

  setLoading(true);
  const kindLabel = excelFileInput?.dataset.uploadKind === "shapefile" ? "Shapefile" : "Veri";
  addMessage("user", `${kindLabel} yüklendi: ${file.name}`);
  maybeUpdateChatTitleFromUser(file.name);

  try {
    const data = await uploadExcelFile(file);
    await handleAssistantResponseAsync(data);
  } catch (err) {
    addSystemMessage(`Dosya hatası: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    resetFileInputAccept();
    setLoading(false);
  }
}

async function confirmCoordinateMapping() {
  if (!pendingCoordinateMapping || !sessionId || isLoading) return;
  const { lat_column: latColumn, lon_column: lonColumn } = pendingCoordinateMapping;
  if (!latColumn || !lonColumn) {
    addSystemMessage("Enlem ve boylam sütunlarını seçin.", "error");
    return;
  }
  if (latColumn === lonColumn) {
    addSystemMessage("Enlem ve boylam farklı sütunlar olmalı.", "error");
    return;
  }

  setLoading(true);
  try {
    const data = await api(`/api/sessions/${sessionId}/excel/coordinates`, {
      method: "POST",
      body: JSON.stringify({ lat_column: latColumn, lon_column: lonColumn }),
    });
    pendingCoordinateMapping = null;
    await handleAssistantResponseAsync(data);
  } catch (err) {
    addSystemMessage(`Koordinat hatası: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

function renderCoordinateMapping(container, data) {
  const mapping = data.coordinate_mapping;
  if (!mapping) return;

  pendingCoordinateMapping = {
    lat_column: mapping.suggested_lat_column || "",
    lon_column: mapping.suggested_lon_column || "",
    columns: mapping.columns || [],
  };

  const block = document.createElement("div");
  block.className = "filter-results holo-card coord-mapping-card";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = `${mapping.filename} · ${mapping.row_count} satır · koordinat sütunu seçin`;
  block.appendChild(meta);

  const grid = document.createElement("div");
  grid.className = "coord-mapping-grid";

  const makeSelect = (label, key) => {
    const wrap = document.createElement("label");
    wrap.className = "coord-mapping-field";
    const title = document.createElement("span");
    title.textContent = label;
    const select = document.createElement("select");
    select.className = "field-mapping-select";
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "Seçin…";
    select.appendChild(empty);
    (mapping.columns || []).forEach((col) => {
      const opt = document.createElement("option");
      opt.value = col;
      opt.textContent = col;
      select.appendChild(opt);
    });
    select.value = pendingCoordinateMapping[key] || "";
    select.addEventListener("change", () => {
      pendingCoordinateMapping[key] = select.value;
    });
    wrap.appendChild(title);
    wrap.appendChild(select);
    return wrap;
  };

  grid.appendChild(makeSelect("Enlem / Y sütunu", "lat_column"));
  grid.appendChild(makeSelect("Boylam / X sütunu", "lon_column"));
  block.appendChild(grid);

  if (mapping.sample_rows?.length) {
    const tableWrap = document.createElement("div");
    tableWrap.className = "query-table-wrap";
    const table = document.createElement("table");
    table.className = "query-table";
    const cols = mapping.columns || [];
    table.innerHTML = `<thead><tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody></tbody>`;
    const tbody = table.querySelector("tbody");
    mapping.sample_rows.forEach((row) => {
      const tr = document.createElement("tr");
      tr.innerHTML = cols.map((c) => `<td>${row[c] ?? "—"}</td>`).join("");
      tbody.appendChild(tr);
    });
    tableWrap.appendChild(table);
    block.appendChild(tableWrap);
  }

  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-primary btn-sm";
  btn.innerHTML = '<span class="btn-text">Koordinatları Onayla</span>';
  btn.addEventListener("click", () => confirmCoordinateMapping());
  actions.appendChild(btn);
  block.appendChild(actions);

  container.appendChild(block);
}

async function confirmColumnMapping() {
  if (!pendingColumnMapping || !sessionId || isLoading) return;

  const included = pendingColumnMapping.columns.filter(
    (col) => col.include && col.role === "attribute"
  );
  if (!included.length) {
    addSystemMessage("En az bir öznitelik sütunu seçin.", "error");
    return;
  }

  setLoading(true);
  try {
    const data = await api(`/api/sessions/${sessionId}/excel/columns`, {
      method: "POST",
      body: JSON.stringify({
        columns: pendingColumnMapping.columns,
        label_column: pendingColumnMapping.label_column || null,
        lat_column: pendingColumnMapping.lat_column,
        lon_column: pendingColumnMapping.lon_column,
      }),
    });
    pendingColumnMapping = null;
    await handleAssistantResponseAsync(data);
  } catch (err) {
    addSystemMessage(`Sütun eşleştirme hatası: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

function renderColumnMapping(container, data) {
  const mapping = data.column_mapping;
  if (!mapping) return;

  pendingColumnMapping = {
    lat_column: mapping.lat_column,
    lon_column: mapping.lon_column,
    label_column: mapping.suggested_label_column || "",
    columns: (mapping.columns || []).map((col) => ({ ...col })),
  };

  const block = document.createElement("div");
  block.className = "filter-results holo-card column-mapping-card";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${mapping.filename}</strong>`,
    `${mapping.row_count} satır`,
    `Koordinat: <code>${mapping.lat_column}</code> / <code>${mapping.lon_column}</code>`,
  ].join(" · ");
  block.appendChild(meta);

  const labelWrap = document.createElement("label");
  labelWrap.className = "coord-mapping-field";
  const labelTitle = document.createElement("span");
  labelTitle.textContent = "Etiket sütunu (haritada gösterilecek)";
  const labelSelect = document.createElement("select");
  labelSelect.className = "field-mapping-select";
  const attributeCols = pendingColumnMapping.columns.filter((c) => c.role === "attribute");
  attributeCols.forEach((col) => {
    const opt = document.createElement("option");
    opt.value = col.source;
    opt.textContent = col.source;
    labelSelect.appendChild(opt);
  });
  labelSelect.value = pendingColumnMapping.label_column || "";
  labelSelect.addEventListener("change", () => {
    pendingColumnMapping.label_column = labelSelect.value;
  });
  labelWrap.appendChild(labelTitle);
  labelWrap.appendChild(labelSelect);
  block.appendChild(labelWrap);

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";
  const table = document.createElement("table");
  table.className = "query-table";
  table.innerHTML =
    "<thead><tr><th>Dahil</th><th>Kaynak sütun</th><th>Alan adı</th><th>Alias</th><th>Rol</th></tr></thead><tbody></tbody>";
  const tbody = table.querySelector("tbody");

  pendingColumnMapping.columns.forEach((col, index) => {
    const tr = document.createElement("tr");
    const roleLabels = {
      latitude: "Enlem/Y",
      longitude: "Boylam/X",
      attribute: "Öznitelik",
    };
    const includeCell = document.createElement("td");
    if (col.role === "attribute") {
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = Boolean(col.include);
      cb.addEventListener("change", () => {
        pendingColumnMapping.columns[index].include = cb.checked;
      });
      includeCell.appendChild(cb);
    } else {
      includeCell.textContent = "—";
    }

    const sourceCell = document.createElement("td");
    sourceCell.innerHTML = `<code>${col.source}</code>`;

    const fieldCell = document.createElement("td");
    if (col.role === "attribute") {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "field-mapping-input";
      input.value = col.field_name || "";
      input.addEventListener("input", () => {
        pendingColumnMapping.columns[index].field_name = input.value;
      });
      fieldCell.appendChild(input);
    } else {
      fieldCell.textContent = col.field_name || "—";
    }

    const aliasCell = document.createElement("td");
    if (col.role === "attribute") {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "field-mapping-input";
      input.value = col.alias || "";
      input.addEventListener("input", () => {
        pendingColumnMapping.columns[index].alias = input.value;
      });
      aliasCell.appendChild(input);
    } else {
      aliasCell.textContent = col.alias || "—";
    }

    const roleCell = document.createElement("td");
    roleCell.textContent = roleLabels[col.role] || col.role;

    tr.append(includeCell, sourceCell, fieldCell, aliasCell, roleCell);
    tbody.appendChild(tr);
  });

  tableWrap.appendChild(table);
  block.appendChild(tableWrap);

  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-primary btn-sm";
  btn.innerHTML = '<span class="btn-text">Sütunları Onayla</span>';
  btn.addEventListener("click", () => confirmColumnMapping());
  actions.appendChild(btn);
  block.appendChild(actions);

  container.appendChild(block);
}

function formatApiError(detail, status) {
  if (!detail) return `HTTP ${status}`;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item?.msg) return item.msg;
        return JSON.stringify(item);
      })
      .join("; ");
  }
  if (typeof detail === "object") {
    return detail.message || detail.msg || JSON.stringify(detail);
  }
  return String(detail);
}

function buildSpatialMapParams(spatialParams) {
  const allowed = [
    "reference",
    "reference_steps",
    "target_filters",
    "relation",
    "nearest_count",
    "min_length_m",
    "map_limit",
    "preview_limit",
  ];
  const params = {};
  for (const key of allowed) {
    const value = spatialParams[key];
    if (value !== null && value !== undefined) {
      params[key] = value;
    }
  }
  params.layer = spatialParams.layer_index ?? spatialParams.layer ?? 0;
  return params;
}

function setLoading(loading) {
  isLoading = loading;
  sendBtn.disabled = loading;
  messageInput.disabled = loading;
  document.body.classList.toggle("is-processing", loading);
  const overlay = document.getElementById("processingOverlay");
  if (overlay) overlay.classList.toggle("hidden", !loading);
  if (loading) {
    systemHUD.setMode("processing");
  } else if (liveDialog?.listening) {
    systemHUD.setMode("listening");
  } else if (!speech.speaking) {
    systemHUD.setMode("idle");
  }
}

function updatePhase(phase) {
  phaseBadge.textContent = PHASE_LABELS[phase] || phase;
  phaseBadge.className = "phase-badge";
  if (phase === "schema_review") phaseBadge.classList.add("review");
  if (phase === "done") phaseBadge.classList.add("done");
  if (phase === "chatting") phaseBadge.classList.add("active");
}

function updateConversationEmptyState() {
  if (!conversationEmpty) return;
  const hasMessages = chatMessages.children.length > 0;
  conversationEmpty.classList.toggle("hidden", hasMessages);
}

function updateChatTitle(title) {
  if (!chatTitle) return;
  chatTitle.textContent = title || "Yeni sohbet";
}

function maybeUpdateChatTitleFromUser(text) {
  if (!text || chatTitle?.textContent !== "Yeni sohbet") return;
  const trimmed = text.trim();
  if (!trimmed) return;
  const title = trimmed.length > 48 ? `${trimmed.slice(0, 48)}…` : trimmed;
  updateChatTitle(title);
  syncSessionIndexEntry({ title });
}

function loadSessionIndex() {
  try {
    return JSON.parse(localStorage.getItem(SESSION_INDEX_KEY) || "[]");
  } catch (_err) {
    return [];
  }
}

function saveSessionIndex(items) {
  try {
    localStorage.setItem(SESSION_INDEX_KEY, JSON.stringify(items.slice(0, 50)));
  } catch (_err) {
    /* ignore */
  }
}

function upsertSessionIndex(entry) {
  if (!entry?.session_id) return;
  const list = loadSessionIndex();
  const idx = list.findIndex((s) => s.session_id === entry.session_id);
  const merged = {
    session_id: entry.session_id,
    title: entry.title || "Yeni sohbet",
    message_count: entry.message_count ?? 0,
    updated_at: entry.updated_at || new Date().toISOString(),
  };
  if (idx >= 0) {
    list[idx] = { ...list[idx], ...merged };
  } else {
    list.unshift(merged);
  }
  list.sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
  saveSessionIndex(list);
}

function removeFromSessionIndex(id) {
  if (!id) return;
  saveSessionIndex(loadSessionIndex().filter((s) => s.session_id !== id));
}

function mergeSessionLists(local, server) {
  const byId = new Map();
  for (const item of server || []) {
    if (item?.session_id) byId.set(item.session_id, item);
  }
  for (const item of local || []) {
    if (item?.session_id && !byId.has(item.session_id)) {
      byId.set(item.session_id, item);
    }
  }
  return [...byId.values()].sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
}

function formatSessionMeta(item) {
  const count = item.message_count ?? 0;
  return count > 0 ? `${count} mesaj` : "Yeni sohbet";
}

function renderChatSessionListUI(sessions) {
  if (!chatSessionList) return;
  chatSessionList.innerHTML = "";
  if (!sessions?.length) {
    const empty = document.createElement("li");
    empty.className = "chat-session-empty";
    empty.textContent = "Henüz sohbet yok. Yeni sohbet ile başlayın.";
    chatSessionList.appendChild(empty);
    return;
  }

  sessions.forEach((item) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chat-session-item";
    if (item.session_id === sessionId) btn.classList.add("active");
    btn.setAttribute("role", "option");
    btn.setAttribute("aria-selected", item.session_id === sessionId ? "true" : "false");

    const title = document.createElement("span");
    title.className = "chat-session-item-title";
    title.textContent = item.title || "Yeni sohbet";

    const meta = document.createElement("span");
    meta.className = "chat-session-item-meta";
    meta.textContent = formatSessionMeta(item);

    btn.appendChild(title);
    btn.appendChild(meta);
    btn.addEventListener("click", () => switchToSession(item.session_id));
    li.appendChild(btn);
    chatSessionList.appendChild(li);
  });
}

async function refreshChatSessionList() {
  let serverSessions = [];
  let savedSessions = [];
  try {
    const data = await api("/api/sessions");
    serverSessions = data.sessions || [];
  } catch (_err) {
    /* sunucu listesi alınamazsa yerel indeks kullanılır */
  }
  try {
    const saved = await api("/api/sessions/saved");
    savedSessions = (saved.sessions || []).map((item) => ({
      session_id: item.session_id,
      title: item.title,
      message_count: item.message_count,
      updated_at: item.saved_at || item.updated_at,
    }));
  } catch (_err) {
    /* kayıtlı oturum listesi isteğe bağlı */
  }
  const merged = mergeSessionLists(mergeSessionLists(loadSessionIndex(), serverSessions), savedSessions);
  saveSessionIndex(merged);
  renderChatSessionListUI(merged);
}

function syncSessionIndexEntry(patch = {}) {
  if (!sessionId) return;
  upsertSessionIndex({
    session_id: sessionId,
    title: patch.title || chatTitle?.textContent || "Yeni sohbet",
    message_count: patch.message_count,
    updated_at: patch.updated_at || new Date().toISOString(),
  });
}

async function switchToSession(id) {
  if (isLoading || !id || id === sessionId) return;
  setLoading(true);
  try {
    let info;
    try {
      info = await api(`/api/sessions/${id}`);
    } catch (_memErr) {
      info = await api(`/api/sessions/resume/${id}`, { method: "POST" });
    }
    sessionId = id;
    rememberSessionId(id);
    clearConversation();
    updatePhase(info.phase);
    showSchema(info.schema || null);
    renderTranscript(info.transcript);
    updateChatTitle(info.title);
    if (info.dialog_context) {
      updateChatContextBar(info.dialog_context);
    }
    upsertSessionIndex({
      session_id: id,
      title: info.title,
      message_count: info.message_count,
      updated_at: new Date().toISOString(),
    });
    await refreshChatSessionList();
  } catch (err) {
    removeFromSessionIndex(id);
    await refreshChatSessionList();
    addSystemMessage(`Sohbet yüklenemedi: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

function clearConversation() {
  chatMessages.innerHTML = "";
  pendingQuestion = null;
  pendingFieldMapping = null;
  pendingCoordinateMapping = null;
  pendingColumnMapping = null;
  lastFilterPreview = null;
  lastSpatialContext = null;
  lastExcelMapPayload = null;
  chatContextState.datastore = null;
  chatContextState.layer = null;
  renderChatContextBar();
  showSchema(null);
  closeContextPicker();
  updateConversationEmptyState();
}

function renderTranscript(transcript) {
  if (!transcript?.length) {
    updateConversationEmptyState();
    return false;
  }
  chatMessages.innerHTML = "";
  transcript.forEach((item) => {
    addMessage(item.role, item.text, "transcript");
  });
  updateConversationEmptyState();
  return true;
}

async function startNewChat() {
  if (isLoading) return;
  setLoading(true);
  try {
    const data = await api("/api/sessions", { method: "POST" });
    sessionId = data.session_id;
    rememberSessionId(sessionId);
    clearConversation();
    updatePhase(data.phase || "chatting");
    updateChatTitle("Yeni sohbet");
    upsertSessionIndex({
      session_id: data.session_id,
      title: "Yeni sohbet",
      message_count: 0,
      updated_at: data.updated_at || new Date().toISOString(),
    });
    const bubble = addMessage("assistant", "");
    bubble.classList.add("decode-target");
    await presentAssistantMessage(bubble, data.message, { live: false, speak: false });
    await refreshChatSessionList();
    telemetry.log("Yeni sohbet başlatıldı");
  } catch (err) {
    addSystemMessage(`Yeni sohbet başlatılamadı: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

function scrollToBottom() {
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addMessage(role, text, extraClass = "") {
  const wrapper = document.createElement("div");
  wrapper.className = `message ${role} ${extraClass}`.trim();

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  if (text) bubble.textContent = text;

  wrapper.appendChild(bubble);
  chatMessages.appendChild(wrapper);
  updateConversationEmptyState();
  scrollToBottom();
  return bubble;
}

function addSystemMessage(text, type = "") {
  const el = document.createElement("div");
  el.className = `system-message ${type}`;
  el.textContent = text;
  chatMessages.appendChild(el);
  scrollToBottom();
}

function rememberSpatialContext(preview, spatialParams) {
  if (!preview?.item_id || !spatialParams) return;
  lastSpatialContext = {
    itemId: preview.item_id,
    spatialParams,
    preview,
  };
}

function timelineLabel(text, max = 36) {
  const t = String(text || "").trim();
  if (!t) return "—";
  return t.length > max ? `${t.slice(0, max)}…` : t;
}

function openMapWindow(payload) {
  openMapSplit(payload);
}

function popoutMapWindow(payload) {
  const data = payload || getLastMapPayload?.();
  if (window.arcgisAI?.openMapWindow && data) {
    window.arcgisAI.openMapWindow(data);
    return;
  }
  if (!data) {
    addSystemMessage("Harita için önce bir analiz sonucu gerekli.", "error");
  } else {
    addSystemMessage("Harita penceresi yalnızca masaüstü uygulamasında açılabilir.", "error");
  }
}

async function fetchAndOpenMap(context) {
  if (!context?.itemId || !context?.spatialParams) {
    addSystemMessage("Harita için önce bir analiz sonucu gerekli.", "error");
    return;
  }

  setLoading(true);
  try {
    const params = buildSpatialMapParams(context.spatialParams);

    const mapData = await api(`/api/portal/items/${context.itemId}/spatial-map`, {
      method: "POST",
      body: JSON.stringify(params),
    });
    openMapWindow({ map_preview: mapData, title: mapData.title });
  } catch (err) {
    addSystemMessage(`Harita açılamadı: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

function showSchema(schema) {
  if (!schema) {
    schemaEmpty.classList.remove("hidden");
    schemaJson.classList.add("hidden");
    filterPreviewPanel.classList.add("hidden");
    schemaPanelTitle.textContent = "Önizleme";
    return;
  }
  schemaEmpty.classList.add("hidden");
  filterPreviewPanel.classList.add("hidden");
  schemaJson.classList.remove("hidden");
  schemaPanelTitle.textContent = "JSON Önizleme";
  schemaJson.textContent = JSON.stringify(schema, null, 2);
}

function showExcelPreviewPanel(excelPreview, schema) {
  if (!excelPreview) {
    showSchema(schema || null);
    return;
  }

  schemaEmpty.classList.add("hidden");
  schemaJson.classList.add("hidden");
  filterPreviewPanel.classList.remove("hidden");
  filterPreviewPanel.classList.add("holo-reveal");
  const isGeospatial = excelPreview.import_type === "geospatial";
  schemaPanelTitle.textContent = isGeospatial ? "Coğrafi Veri Önizleme" : "Excel Katman Önizleme";

  const fieldLabels = {};
  (schema?.fields || []).forEach((field) => {
    fieldLabels[field.name] = field.alias || field.name;
  });

  const statsParts = [`<strong>${excelPreview.filename}</strong>`];
  if (isGeospatial) {
    statsParts.push(`Geometri: ${excelPreview.geometry_type || schema?.geometry_type || "—"}`);
  } else if (excelPreview.lat_column && excelPreview.lon_column) {
    statsParts.push(`Koordinat: ${excelPreview.lat_column} / ${excelPreview.lon_column}`);
    if (excelPreview.coord_mode_label) statsParts.push(excelPreview.coord_mode_label);
  }
  statsParts.push(`${excelPreview.imported_count} / ${excelPreview.row_count} kayıt içe aktarıldı`);
  if (excelPreview.skipped_count) statsParts.push(`${excelPreview.skipped_count} satır atlandı`);
  if (schema?.service_name) statsParts.push(`Servis: ${schema.service_name}`);

  filterPreviewStats.innerHTML = statsParts.join("<br>");

  const rows = excelPreview.preview_rows || [];
  const columns = isGeospatial
    ? ["_geom_type", ...Object.keys(fieldLabels)]
    : ["_lat", "_lon", ...Object.keys(fieldLabels)];
  const thead = filterPreviewPanel.querySelector("thead tr");
  if (thead) {
    thead.innerHTML = columns
      .map((col) => {
        if (col === "_lat") return "<th>Enlem</th>";
        if (col === "_lon") return "<th>Boylam</th>";
        if (col === "_geom_type") return "<th>Geometri</th>";
        return `<th>${fieldLabels[col] || col}</th>`;
      })
      .join("");
  }

  filterPreviewBody.innerHTML = "";
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = columns
      .map((col) => `<td>${row[col] ?? "—"}</td>`)
      .join("");
    filterPreviewBody.appendChild(tr);
  });

  if (schema) {
    schemaJson.classList.remove("hidden");
    schemaJson.textContent = JSON.stringify(schema, null, 2);
  }
}

function showFieldMappingPanel(review) {
  if (!review) {
    return;
  }

  schemaEmpty.classList.add("hidden");
  schemaJson.classList.add("hidden");
  filterPreviewPanel.classList.remove("hidden");
  schemaPanelTitle.textContent = "Alan Eşleştirme";

  filterPreviewStats.innerHTML = [
    `<strong>${review.item_title}</strong>`,
    `${review.matched_count}/${review.total_source_fields} alan otomatik eşleşti`,
    "Katman alanlarını aşağıdan kontrol edin",
  ].join("<br>");

  const thead = filterPreviewPanel.querySelector("thead tr");
  if (thead) {
    thead.innerHTML = "<th>Kaynak Sütun</th><th>Katman Alanı</th>";
  }

  filterPreviewBody.innerHTML = "";
  (review.source_fields || []).forEach((row) => {
    const tr = document.createElement("tr");
    const target = review.mapping?.[row.source] || row.target || "—";
    tr.innerHTML = `<td>${row.source_label || row.source}</td><td>${target || "—"}</td>`;
    filterPreviewBody.appendChild(tr);
  });
}

async function confirmFieldMapping() {
  if (!pendingFieldMapping || !sessionId || isLoading) return;

  setLoading(true);
  try {
    const data = await api(`/api/sessions/${sessionId}/append/confirm`, {
      method: "POST",
      body: JSON.stringify({
        item_id: pendingFieldMapping.item_id,
        layer_index: pendingFieldMapping.layer_index || 0,
        field_mapping: pendingFieldMapping.mapping,
      }),
    });
    pendingFieldMapping = null;
    await handleAssistantResponseAsync(data);
  } catch (err) {
    addSystemMessage(`Ekleme hatası: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

function renderAppendFieldMapping(container, data) {
  const review = data.field_mapping;
  if (!review) return;

  pendingFieldMapping = {
    item_id: review.item_id,
    layer_index: review.layer_index || 0,
    mapping: { ...(review.mapping || {}) },
  };
  showFieldMappingPanel(review);

  const block = document.createElement("div");
  block.className = "filter-results holo-card field-mapping-card";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${review.item_title}</strong>`,
    `${review.matched_count}/${review.total_source_fields} otomatik eşleşme`,
  ].join(" · ");
  block.appendChild(meta);

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";
  const table = document.createElement("table");
  table.className = "query-table field-mapping-table";
  table.innerHTML = "<thead><tr><th>Kaynak sütun</th><th>Katman alanı</th></tr></thead><tbody></tbody>";
  const tbody = table.querySelector("tbody");

  const layerOptions = review.layer_fields || [];
  (review.source_fields || []).forEach((row) => {
    const tr = document.createElement("tr");
    const sourceTd = document.createElement("td");
    sourceTd.textContent = row.source_label || row.source;

    const targetTd = document.createElement("td");
    const select = document.createElement("select");
    select.className = "field-mapping-select";

    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = "— Atla —";
    select.appendChild(emptyOpt);

    layerOptions.forEach((field) => {
      const opt = document.createElement("option");
      opt.value = field.name;
      opt.textContent = field.alias ? `${field.alias} (${field.name})` : field.name;
      select.appendChild(opt);
    });

    const current = pendingFieldMapping.mapping[row.source] || "";
    select.value = current;

    select.addEventListener("change", () => {
      if (select.value) {
        pendingFieldMapping.mapping[row.source] = select.value;
      } else {
        delete pendingFieldMapping.mapping[row.source];
      }
      showFieldMappingPanel({
        ...review,
        mapping: { ...pendingFieldMapping.mapping },
        source_fields: review.source_fields.map((item) => ({
          ...item,
          target: pendingFieldMapping.mapping[item.source] || "",
        })),
        matched_count: Object.values(pendingFieldMapping.mapping).filter(Boolean).length,
      });
    });

    targetTd.appendChild(select);
    tr.appendChild(sourceTd);
    tr.appendChild(targetTd);
    tbody.appendChild(tr);
  });

  tableWrap.appendChild(table);
  block.appendChild(tableWrap);

  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";
  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "btn btn-primary btn-sm";
  confirmBtn.innerHTML = '<span class="btn-text">Eşleştirmeyi Onayla ve Ekle</span>';
  confirmBtn.addEventListener("click", () => confirmFieldMapping());
  actions.appendChild(confirmBtn);
  block.appendChild(actions);

  container.appendChild(block);
}

function renderAppendResults(container, data) {
  const append = data.append;
  if (!append) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${append.item_title}</strong>`,
    `${append.added_count} kayıt eklendi`,
    append.failed_count ? `${append.failed_count} başarısız` : null,
    `Toplam: ${append.total_count}`,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (append.preview?.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    append.preview.forEach((row) => {
      const li = document.createElement("li");
      li.textContent = Object.values(row).filter(Boolean).slice(0, 3).join(" · ") || "Kayıt";
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
  sessionTimeline.push("system", `${append.added_count} kayıt eklendi`);
}

function renderDataQualityResults(container, data) {
  const quality = data.quality;
  if (!quality) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card gis-qc-card";

  const scoreClass =
    quality.quality_score >= 80 ? "qc-score-good" : quality.quality_score >= 50 ? "qc-score-warn" : "qc-score-bad";
  const header = document.createElement("div");
  header.className = "query-meta";
  header.innerHTML = [
    `<strong>${quality.item_title}</strong>`,
    quality.layer_name,
    `<span class="${scoreClass}">Skor: ${quality.quality_score}/100</span>`,
    `${quality.analyzed_count} analiz`,
    quality.sampled ? "(örneklem)" : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(header);

  const checks = quality.checks || {};
  const grid = document.createElement("div");
  grid.className = "qc-checks-grid";
  [
    ["Boş geometri", checks.null_geometry],
    ["Türkiye dışı", checks.outside_turkey],
    ["Dublikat koordinat", checks.duplicate_coordinates],
    ["Boş etiket", checks.empty_labels],
  ].forEach(([label, value]) => {
    const cell = document.createElement("div");
    cell.className = "qc-check-cell";
    cell.innerHTML = `<span class="qc-check-label">${label}</span><span class="qc-check-value">${value ?? 0}</span>`;
    grid.appendChild(cell);
  });
  block.appendChild(grid);

  if (quality.recommendations?.length) {
    const tips = document.createElement("ul");
    tips.className = "seed-preview-list";
    quality.recommendations.forEach((tip) => {
      const li = document.createElement("li");
      li.textContent = tip;
      tips.appendChild(li);
    });
    block.appendChild(tips);
  }

  if (quality.duplicate_preview?.length) {
    const dupTitle = document.createElement("div");
    dupTitle.className = "qc-subtitle";
    dupTitle.textContent = "Örnek dublikat grupları";
    block.appendChild(dupTitle);
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    quality.duplicate_preview.slice(0, 5).forEach((group) => {
      const li = document.createElement("li");
      li.textContent = `${group.coordinate}: ${group.count} kayıt (OID: ${group.objectids.slice(0, 4).join(", ")})`;
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
  sessionTimeline.push("system", `QC skoru: ${quality.quality_score}/100`);
}

function renderLayerSummaryResults(container, data) {
  const summary = data.summary;
  if (!summary) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${summary.item_title}</strong>`,
    summary.layer_name,
    `${summary.total_count} kayıt`,
    `${summary.field_count} alan`,
    summary.geometry_type,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (summary.extent) {
    const ext = document.createElement("div");
    ext.className = "qc-subtitle";
    ext.textContent = `Extent: ${summary.extent.xmin}, ${summary.extent.ymin} — ${summary.extent.xmax}, ${summary.extent.ymax}`;
    block.appendChild(ext);
  }

  if (summary.fields?.length) {
    const tableWrap = document.createElement("div");
    tableWrap.className = "query-table-wrap";
    const table = document.createElement("table");
    table.className = "query-table";
    table.innerHTML = "<thead><tr><th>Alan</th><th>Alias</th><th>Tip</th></tr></thead><tbody></tbody>";
    const tbody = table.querySelector("tbody");
    summary.fields.slice(0, 25).forEach((field) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td><code>${field.name}</code></td><td>${field.alias || ""}</td><td>${field.type || ""}</td>`;
      tbody.appendChild(tr);
    });
    tableWrap.appendChild(table);
    block.appendChild(tableWrap);
  }

  container.appendChild(block);
}

function renderFieldBreakdownResults(container, data) {
  const breakdown = data.breakdown;
  if (!breakdown) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${breakdown.item_title}</strong>`,
    `Alan: <code>${breakdown.field}</code>`,
    `${breakdown.unique_count} benzersiz`,
    `${breakdown.total_count} kayıt`,
  ].join(" · ");
  block.appendChild(meta);

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";
  const table = document.createElement("table");
  table.className = "query-table";
  table.innerHTML = "<thead><tr><th>Değer</th><th>Adet</th></tr></thead><tbody></tbody>";
  const tbody = table.querySelector("tbody");
  (breakdown.breakdown || []).forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${row.value}</td><td>${row.count}</td>`;
    tbody.appendChild(tr);
  });
  tableWrap.appendChild(table);
  block.appendChild(tableWrap);
  container.appendChild(block);
}

function renderLayerExportResults(container, data) {
  const exported = data.export;
  if (!exported) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const meta = document.createElement("div");
  meta.className = "query-meta";
  const isThematic = Boolean(exported.field);
  meta.innerHTML = [
    `<strong>${exported.item_title}</strong>`,
    isThematic ? `Tematik · ${exported.field}` : null,
    isThematic && exported.mode ? `(${exported.mode === "gradient" ? "gradyan" : "kategorik"})` : null,
    isThematic ? `${exported.exported_count ?? exported.unique_count ?? 0} değer` : `${exported.exported_count} kayıt`,
    exported.truncated ? "(kısaltıldı)" : null,
    exported.total_count != null ? `Toplam: ${exported.total_count}` : null,
    exported.where ? `Filtre: ${exported.where}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";

  if (data.map_preview || exported.map_preview) {
    const mapBtn = document.createElement("button");
    mapBtn.type = "button";
    mapBtn.className = "btn btn-secondary btn-sm";
    mapBtn.innerHTML = '<span class="btn-text">Haritada göster</span>';
    mapBtn.addEventListener("click", () => {
      openMapWindow({
        map_preview: data.map_preview || exported.map_preview,
        title: (data.map_preview || exported.map_preview)?.title || exported.item_title,
      });
    });
    actions.appendChild(mapBtn);
  }

  if (isThematic && exported.item_id && exported.field) {
    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "btn btn-secondary btn-sm";
    applyBtn.innerHTML = '<span class="btn-text">ArcGIS renderer uygula</span>';
    applyBtn.addEventListener("click", () => {
      applyThematicRendererToPortal(exported).catch((err) => {
        addSystemMessage(`Renderer hatası: ${err.message}`, "error");
        sound.playError().catch(() => {});
      });
    });
    actions.appendChild(applyBtn);
  }

  if (actions.childElementCount) {
    block.appendChild(actions);
  }

  if (exported.geojson) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "holo-btn secondary";
    btn.textContent = "GeoJSON indir";
    btn.addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(exported.geojson, null, 2)], { type: "application/geo+json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${(exported.item_title || "katman").replace(/\s+/g, "_")}.geojson`;
      link.click();
      URL.revokeObjectURL(url);
    });
    block.appendChild(btn);
  }

  container.appendChild(block);
}

async function applyThematicRendererToPortal(exported) {
  if (!exported?.item_id || !exported?.field) {
    throw new Error("Katman veya alan bilgisi eksik.");
  }
  const result = await api(`/api/portal/items/${exported.item_id}/thematic-renderer`, {
    method: "POST",
    body: JSON.stringify({
      field: exported.field,
      layer: exported.layer_index ?? 0,
      where: exported.where || "1=1",
    }),
  });
  const modeLabel = result.mode === "gradient" ? "gradyan" : "kategorik";
  addSystemMessage(
    `${result.item_title}: «${result.field}» ${modeLabel} renderer portalda güncellendi.`,
    "info"
  );
  telemetry.log(`Tematik renderer: ${result.item_title} · ${result.field}`);
  return result;
}

function renderExcelPreview(container, data) {
  const preview = data.excel_preview;
  if (!preview) return;

  showExcelPreviewPanel(preview, data.schema);

  if (data.map_preview) {
    lastExcelMapPayload = data;
    openMapWindow(data);
    telemetry.log(`Excel harita önizlemesi: ${preview.imported_count} kayıt`);
    sessionTimeline.push("spatial", `${preview.imported_count} Excel kaydı haritada`);
  }

  const block = document.createElement("div");
  block.className = "filter-results holo-card excel-preview-card";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${preview.filename}</strong>`,
    `${preview.imported_count} / ${preview.row_count} kayıt`,
    preview.skipped_count ? `${preview.skipped_count} atlandı` : null,
    preview.preview_rows?.length
      ? `Tabloda ilk ${preview.preview_rows.length} kayıt`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (!preview.preview_rows?.length) {
    const empty = document.createElement("div");
    empty.className = "search-empty";
    empty.textContent = "Önizlenecek kayıt bulunamadı.";
    block.appendChild(empty);
    container.appendChild(block);
    return;
  }

  const fieldLabels = {};
  (data.schema?.fields || []).forEach((field) => {
    fieldLabels[field.name] = field.alias || field.name;
  });
  const columns = ["_lat", "_lon", ...Object.keys(fieldLabels)];

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";
  const table = document.createElement("table");
  table.className = "query-table";
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  columns.forEach((col) => {
    const th = document.createElement("th");
    if (col === "_lat") th.textContent = "ENLEM";
    else if (col === "_lon") th.textContent = "BOYLAM";
    else th.textContent = fieldLabels[col] || col;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  preview.preview_rows.forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = columns.map((col) => `<td>${row[col] ?? "—"}</td>`).join("");
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  block.appendChild(tableWrap);

  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";
  const mapBtn = document.createElement("button");
  mapBtn.type = "button";
  mapBtn.className = "btn btn-secondary btn-sm";
  mapBtn.innerHTML = '<span class="btn-text">Haritada Göster</span>';
  mapBtn.addEventListener("click", () => {
    if (lastExcelMapPayload) openMapWindow(lastExcelMapPayload);
  });
  actions.appendChild(mapBtn);
  block.appendChild(actions);

  const hint = document.createElement("div");
  hint.className = "filter-preview-hint";
  hint.textContent =
    "Sağ panelde tablo ve şema özeti var. Yayınlamak için aşağıdaki seçeneklerden birini seçin.";
  block.appendChild(hint);
  container.appendChild(block);
}

function showFilterPreviewPanel(preview) {
  if (!preview) {
    filterPreviewPanel.classList.add("hidden");
    schemaEmpty.classList.remove("hidden");
    schemaPanelTitle.textContent = "Önizleme";
    return;
  }

  lastFilterPreview = preview;
  schemaEmpty.classList.add("hidden");
  schemaJson.classList.add("hidden");
  filterPreviewPanel.classList.remove("hidden");
  filterPreviewPanel.classList.add("holo-reveal");
  schemaPanelTitle.textContent = preview.analysis ? "Coğrafi Analiz Önizleme" : "Filtre Önizleme";

  if (preview.matched_count != null) {
    telemetry.matches = preview.matched_count;
    telemetry.bump(0.85);
    telemetry.log(`Önizleme: ${preview.matched_count} kayıt`);
    telemetry.render();
    sessionTimeline.push("spatial", `${preview.matched_count} kayıt eşleşti`);
  }

  const label = preview.analysis?.label || preview.filter?.label;
  filterPreviewStats.innerHTML = [
    `<strong>${preview.item_title}</strong>`,
    label,
    `${preview.matched_count} / ${preview.total_features} kayıt eşleşti`,
    preview.excluded_count ? `${preview.excluded_count} elendi` : null,
  ]
    .filter(Boolean)
    .join("<br>");

  const hasDistance = (preview.preview || []).some((row) => row.mesafe_m != null);
  filterPreviewBody.innerHTML = "";
  (preview.preview || []).forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = hasDistance
      ? `
      <td>${row.ad || "—"}</td>
      <td>${row.yol_tipi || "—"}</td>
      <td>${row.uzunluk_m ?? "—"}</td>
      <td>${row.mesafe_m ?? "—"}</td>
    `
      : `
      <td>${row.ad || "—"}</td>
      <td>${row.yol_tipi || "—"}</td>
      <td>${row.uzunluk_m ?? "—"}</td>
    `;
    filterPreviewBody.appendChild(tr);
  });
}

function renderQuestion(container, question, onSelect) {
  const block = document.createElement("div");
  block.className = "question-block";

  const qText = document.createElement("div");
  qText.className = "question-text";
  qText.textContent = question.text;
  block.appendChild(qText);

  const grid = document.createElement("div");
  grid.className = "options-grid";

  question.options.forEach((opt) => {
    const btn = document.createElement("button");
    btn.className = "option-btn";
    btn.textContent = opt.label;
    btn.dataset.id = opt.id;
    btn.addEventListener("click", () => {
      grid.querySelectorAll(".option-btn").forEach((b) => (b.disabled = true));
      btn.classList.add("selected");
      onSelect(opt.id);
    });
    grid.appendChild(btn);
  });

  block.appendChild(grid);
  container.appendChild(block);
}

let selectedDatastoreName = null;

function findPortalTitleForDatastore(datastoreName, portalItems) {
  const normalizedName = String(datastoreName || "").toLowerCase();
  for (const item of portalItems || []) {
    const title = String(item.title || "")
      .replace(/\s+data\s+store$/i, "")
      .trim()
      .toLowerCase();
    if (!title) continue;
    if (normalizedName.includes(title) || title.includes(normalizedName.split("_")[0])) {
      return item.title.replace(/\s+Data\s+Store$/i, "").trim();
    }
  }
  return null;
}

function populateDatastoreSelect(select, storesData, config) {
  select.innerHTML = "";

  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Datastore seçin…";
  select.appendChild(placeholder);

  const datastores = storesData?.datastores || [];
  if (!datastores.length) {
    placeholder.textContent = "Kayıtlı datastore bulunamadı";
    return;
  }

  const configuredName = config?.datastore_name || "";
  for (const ds of datastores) {
    const opt = document.createElement("option");
    opt.value = ds.name;
    const portalTitle = findPortalTitleForDatastore(ds.name, storesData.portal_datastore_items);
    const labelParts = [portalTitle || ds.name];
    if (portalTitle && portalTitle.toLowerCase() !== ds.name.toLowerCase()) {
      labelParts.push(ds.name);
    }
    const meta = [ds.connection_type || ds.type || "egdb"].filter(Boolean).join(" · ");
    opt.textContent = `${labelParts.join(" — ")} (${meta})`;
    if (ds.configured || ds.name === configuredName) {
      opt.selected = true;
      selectedDatastoreName = ds.name;
    }
    select.appendChild(opt);
  }

  if (!selectedDatastoreName && configuredName) {
    const match = datastores.find((ds) => ds.name === configuredName);
    if (match) {
      select.value = configuredName;
      selectedDatastoreName = configuredName;
    }
  }
}

async function saveSelectedDatastore(datastoreName) {
  const payload = await api("/api/publish/registered/config", {
    method: "PUT",
    body: JSON.stringify({ datastore_name: datastoreName, enable_mode: true }),
  });
  selectedDatastoreName = payload.datastore_name;
  return payload;
}

async function renderPublishConfirmation(container, confirmation, onSelect) {
  const question = confirmation.question;
  const block = document.createElement("div");
  block.className = "question-block publish-confirmation-block";

  const qText = document.createElement("div");
  qText.className = "question-text";
  qText.textContent = question.text;
  block.appendChild(qText);

  const picker = document.createElement("div");
  picker.className = "datastore-picker";

  const label = document.createElement("label");
  label.className = "datastore-picker-label";
  label.setAttribute("for", "registeredDatastoreSelect");
  label.textContent = "Kayıtlı veritabanı (Datastore)";

  const select = document.createElement("select");
  select.id = "registeredDatastoreSelect";
  select.className = "datastore-select";
  select.innerHTML = '<option value="">Yükleniyor…</option>';

  const hint = document.createElement("div");
  hint.className = "datastore-picker-hint";
  hint.textContent = "«Kayıtlı DB» seçeneği için portal datastore'unu belirleyin.";

  const refreshBtn = document.createElement("button");
  refreshBtn.type = "button";
  refreshBtn.className = "btn btn-secondary btn-sm datastore-refresh-btn";
  refreshBtn.innerHTML = '<span class="btn-text">Listeyi yenile</span>';

  picker.appendChild(label);
  picker.appendChild(select);
  picker.appendChild(hint);
  picker.appendChild(refreshBtn);
  block.appendChild(picker);

  const grid = document.createElement("div");
  grid.className = "options-grid";

  const loadDatastores = async () => {
    select.disabled = true;
    refreshBtn.disabled = true;
    hint.textContent = "Datastore listesi yükleniyor…";
    hint.classList.remove("error");
    try {
      const [config, stores] = await Promise.all([
        api("/api/publish/registered/config"),
        api("/api/publish/registered/datastores?types=egdb"),
      ]);
      populateDatastoreSelect(select, stores, config);
      const count = stores?.count || 0;
      hint.textContent =
        count > 0
          ? `${count} datastore bulundu. Kayıtlı DB yayını için birini seçin.`
          : "Sunucuda kayıtlı datastore bulunamadı.";
      const numbered = (stores?.datastores || []).map((item, index) => ({
        ...item,
        index: index + 1,
        display_name: item.name,
        label: `${index + 1}. ${item.name} (${item.connection_type || item.type || "egdb"})`,
      }));
      syncSessionDatastoreContext(numbered).catch(() => {});
    } catch (err) {
      select.innerHTML = '<option value="">Liste alınamadı</option>';
      hint.textContent = `Datastore listesi alınamadı: ${err.message}`;
      hint.classList.add("error");
    } finally {
      select.disabled = false;
      refreshBtn.disabled = false;
    }
  };

  select.addEventListener("change", () => {
    selectedDatastoreName = select.value || null;
    hint.classList.remove("error");
  });

  refreshBtn.addEventListener("click", () => {
    loadDatastores().catch(() => {});
  });

  question.options.forEach((opt) => {
    const btn = document.createElement("button");
    btn.className = "option-btn";
    btn.textContent = opt.label;
    btn.dataset.id = opt.id;
    btn.addEventListener("click", async () => {
      if (opt.id === "registered_db") {
        const datastoreName = select.value || selectedDatastoreName;
        if (!datastoreName) {
          hint.textContent = "Lütfen önce bir datastore seçin.";
          hint.classList.add("error");
          select.focus();
          return;
        }
        btn.disabled = true;
        hint.textContent = "Seçilen datastore kaydediliyor…";
        try {
          await saveSelectedDatastore(datastoreName);
          hint.textContent = `Aktif datastore: ${datastoreName}`;
        } catch (err) {
          btn.disabled = false;
          hint.textContent = `Datastore kaydedilemedi: ${err.message}`;
          hint.classList.add("error");
          return;
        }
      }

      grid.querySelectorAll(".option-btn").forEach((b) => {
        b.disabled = true;
      });
      btn.classList.add("selected");
      onSelect(opt.id);
    });
    grid.appendChild(btn);
  });

  block.appendChild(grid);
  container.appendChild(block);
  await loadDatastores();
}

function showItemDetailPanel(item) {
  if (!item) {
    schemaEmpty.classList.remove("hidden");
    schemaJson.classList.add("hidden");
    filterPreviewPanel.classList.add("hidden");
    schemaEmpty.textContent = "Henüz şema veya katman detayı yok.";
    schemaPanelTitle.textContent = "Önizleme";
    return;
  }

  schemaEmpty.classList.add("hidden");
  filterPreviewPanel.classList.add("hidden");
  schemaJson.classList.remove("hidden");
  schemaPanelTitle.textContent = "JSON Önizleme";
  schemaJson.textContent = JSON.stringify(item, null, 2);
}

function geometryLabel(type) {
  const map = {
    esriGeometryPoint: "Nokta",
    esriGeometryPolyline: "Çizgi",
    esriGeometryPolygon: "Poligon",
    esriGeometryMultipoint: "Çoklu Nokta",
  };
  return map[type] || type || "—";
}

function fieldTypeLabel(type) {
  return (type || "").replace("esriFieldType", "") || "—";
}

function renderItemDetail(container, data) {
  const item = data.item;
  if (!item) return;

  showItemDetailPanel(item);

  const block = document.createElement("div");
  block.className = "item-detail";

  const meta = document.createElement("div");
  meta.className = "item-detail-meta";
  meta.innerHTML = [
    `<strong>${item.title}</strong>`,
    item.type,
    item.owner && `@${item.owner}`,
    item.service_url && `<a href="${item.service_url}" target="_blank" rel="noopener noreferrer">Servis URL</a>`,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (item.description) {
    const desc = document.createElement("div");
    desc.className = "item-detail-desc";
    desc.textContent = item.description;
    block.appendChild(desc);
  }

  (item.layers || []).forEach((layer) => {
    const layerBlock = document.createElement("div");
    layerBlock.className = "layer-detail";

    const header = document.createElement("div");
    header.className = "layer-detail-header";
    header.textContent = [
      layer.name || `Katman ${layer.index}`,
      geometryLabel(layer.geometry_type),
      layer.feature_count !== null && layer.feature_count !== undefined
        ? `${layer.feature_count} kayıt`
        : null,
    ]
      .filter(Boolean)
      .join(" · ");
    layerBlock.appendChild(header);

    if (!layer.fields?.length) {
      const empty = document.createElement("div");
      empty.className = "search-empty";
      empty.textContent = "Alan bilgisi yok.";
      layerBlock.appendChild(empty);
    } else {
      const table = document.createElement("table");
      table.className = "fields-table";
      table.innerHTML = `
        <thead>
          <tr><th>Alan</th><th>Alias</th><th>Tip</th></tr>
        </thead>
        <tbody></tbody>
      `;
      const tbody = table.querySelector("tbody");
      layer.fields.forEach((field) => {
        const row = document.createElement("tr");
        row.innerHTML = `
          <td>${field.name}</td>
          <td>${field.alias || "—"}</td>
          <td>${fieldTypeLabel(field.type)}</td>
        `;
        tbody.appendChild(row);
      });
      layerBlock.appendChild(table);
    }

    block.appendChild(layerBlock);
  });

  if (item.layers?.length) {
    const actions = document.createElement("div");
    actions.className = "search-item-actions";
    const queryBtn = document.createElement("button");
    queryBtn.className = "btn-detail";
    queryBtn.textContent = "Tüm kayıtları sorgula";
    queryBtn.addEventListener("click", () => runLayerQuery(item.id, item.title, "1=1"));
    actions.appendChild(queryBtn);
    block.appendChild(actions);
  }

  if (!item.layers?.length) {
    const info = document.createElement("div");
    info.className = "search-empty";
    info.textContent = "Bu içerik tipi için katman/alan detayı yok.";
    block.appendChild(info);
  }

  container.appendChild(block);
}

async function fetchItemDetail(itemId, title) {
  if (isLoading || !sessionId) return;
  setLoading(true);
  addMessage("user", `${title} detaylarını göster`);

  const loadingBubble = addMessage("assistant", "Detaylar getiriliyor");
  loadingBubble.classList.add("loading-dots");

  try {
    const item = await api(`/api/portal/items/${itemId}`);
    loadingBubble.parentElement.remove();
    await handleAssistantResponseAsync({
      type: "item_detail",
      message: `${item.title} katman detayları`,
      item,
      phase: "chatting",
    });
  } catch (err) {
    loadingBubble.parentElement.remove();
    addSystemMessage(`Detay hatası: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

function formatCellValue(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  return String(value);
}

function renderQueryResults(container, data) {
  const query = data.query;
  if (!query) return;

  showItemDetailPanel(query);

  const block = document.createElement("div");
  block.className = "query-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${query.item_title}</strong>`,
    query.layer_name,
    `WHERE: <code>${query.where}</code>`,
    `${query.total_matched} eşleşme`,
    query.returned ? `${query.returned} gösteriliyor` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (!query.features?.length) {
    const empty = document.createElement("div");
    empty.className = "search-empty";
    empty.textContent = "Gösterilecek kayıt yok.";
    block.appendChild(empty);
    container.appendChild(block);
    return;
  }

  const fields = query.fields?.length
    ? query.fields
    : Object.keys(query.features[0] || {});

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";

  const table = document.createElement("table");
  table.className = "query-table";
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  fields.forEach((field) => {
    const th = document.createElement("th");
    th.textContent = field;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  query.features.forEach((feature) => {
    const row = document.createElement("tr");
    fields.forEach((field) => {
      const td = document.createElement("td");
      td.textContent = formatCellValue(feature[field]);
      row.appendChild(td);
    });
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  block.appendChild(tableWrap);

  const rows = query.features.map((feature) => {
    const row = {};
    fields.forEach((field) => {
      row[field] = feature[field];
    });
    return row;
  });
  appendPdfReportButton(block, {
    title: `${query.item_title} — sorgu raporu`,
    subtitle: query.layer_name,
    analysis_label: `WHERE ${query.where}`,
    columns: fields,
    rows,
    stats: {
      eslesme: query.total_matched,
      gosterilen: query.returned,
    },
    map_note: "Harita goruntusu ayri pencerede acilabilir.",
  });
  if (query.item_id && query.total_matched > 0) {
    appendMapShowButton(block, {
      itemId: query.item_id,
      layerIndex: query.layer_index ?? 0,
      where: query.where || "1=1",
      title: query.item_title,
    });
  }

  container.appendChild(block);
}

async function showLayerOnMap({ itemId, layerIndex = 0, where = "1=1", title }) {
  const params = new URLSearchParams({
    layer: String(layerIndex),
    where,
  });
  const exported = await api(`/api/portal/items/${itemId}/export?${params.toString()}`);
  if (!exported.map_preview) {
    throw new Error("Harita verisi oluşturulamadı.");
  }
  openMapWindow({
    map_preview: exported.map_preview,
    title: exported.map_preview.title || title,
  });
  telemetry.log(`Katman haritası: ${exported.item_title || title}`);
}

function appendMapShowButton(container, { itemId, layerIndex = 0, where = "1=1", title }) {
  const actions = container.querySelector(".filter-preview-actions") || document.createElement("div");
  if (!actions.classList.contains("filter-preview-actions")) {
    actions.className = "filter-preview-actions";
    container.appendChild(actions);
  }
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-primary btn-sm";
  btn.innerHTML = '<span class="btn-text">Haritada Göster</span>';
  btn.addEventListener("click", () => {
    showLayerOnMap({ itemId, layerIndex, where, title }).catch((err) => {
      addSystemMessage(`Harita hatası: ${err.message}`, "error");
      sound.playError().catch(() => {});
    });
  });
  actions.appendChild(btn);
}

async function downloadPreviewPdf(payload) {
  const enriched = { ...payload };
  if (!enriched.map_preview) {
    const last = getLastMapPayload?.();
    if (last?.map_preview?.layers?.length) {
      enriched.map_preview = last.map_preview;
    }
  }
  const res = await fetch(`${API_BASE}/api/reports/preview-pdf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(enriched),
  });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(formatApiError(errBody.detail, res.status));
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${(payload.title || "rapor").replace(/\s+/g, "_").slice(0, 48)}.pdf`;
  link.click();
  URL.revokeObjectURL(url);
}

function appendPdfReportButton(container, payload) {
  const actions = document.createElement("div");
  actions.className = "filter-preview-actions";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-secondary btn-sm";
  btn.innerHTML = '<span class="btn-text">PDF Rapor</span>';
  btn.addEventListener("click", () => {
    downloadPreviewPdf(payload).catch((err) => {
      addSystemMessage(`PDF hatası: ${err.message}`, "error");
      sound.playError().catch(() => {});
    });
  });
  actions.appendChild(btn);
  container.appendChild(actions);
}

function renderPublishSummary(container, summary) {
  if (!summary) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card publish-summary-card";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${summary.service_name || "Yeni katman"}</strong>`,
    summary.geometry_type,
    `${summary.imported_count ?? 0} kayıt`,
    summary.field_count != null ? `${summary.field_count} alan` : null,
    summary.filename ? `Dosya: ${summary.filename}` : null,
    summary.coord_mode_label,
    summary.skipped_count ? `${summary.skipped_count} satır atlandı` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (summary.fields?.length) {
    const fields = document.createElement("ul");
    fields.className = "seed-preview-list";
    summary.fields.slice(0, 8).forEach((field) => {
      const li = document.createElement("li");
      li.textContent = `${field.alias || field.name} (${field.name})`;
      fields.appendChild(li);
    });
    block.appendChild(fields);
  }

  if (summary.sample_rows?.length) {
    const sampleTitle = document.createElement("div");
    sampleTitle.className = "qc-subtitle";
    sampleTitle.textContent = "Örnek kayıtlar";
    block.appendChild(sampleTitle);
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    summary.sample_rows.forEach((row) => {
      const li = document.createElement("li");
      li.textContent = Object.values(row).filter(Boolean).slice(0, 4).join(" · ") || "Kayıt";
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
}

function rememberSessionId(id) {
  if (!id) return;
  try {
    localStorage.setItem("arcgis-session-id", id);
  } catch (_err) {
    /* ignore */
  }
}

function renderSavedSessionsList(container, data) {
  const sessions = data.saved_sessions || [];
  if (!sessions.length) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const list = document.createElement("ul");
  list.className = "seed-preview-list saved-cmd-list";

  sessions.forEach((item) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary btn-sm saved-cmd-btn";
    btn.textContent = item.title || item.session_id;
    btn.title = item.saved_at || "";
    btn.addEventListener("click", () => switchToSession(item.session_id));
    li.appendChild(btn);
    list.appendChild(li);
  });

  block.appendChild(list);
  container.appendChild(block);
}

function applySessionResume(data) {
  if (!data?.session_id) return;
  sessionId = data.session_id;
  rememberSessionId(sessionId);
  if (data.phase) updatePhase(data.phase);
  const resume = data.session_resume || data;
  if (resume.transcript?.length && !chatMessages.children.length) {
    renderTranscript(resume.transcript);
    updateChatTitle(resume.title);
  }
}

function renderSavedCommandsList(container, data) {
  const commands = data.saved_commands || [];
  if (!commands.length) return;

  const block = document.createElement("div");
  block.className = "filter-results holo-card";
  const list = document.createElement("ul");
  list.className = "seed-preview-list saved-cmd-list";

  commands.forEach((cmd) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary btn-sm saved-cmd-btn";
    btn.textContent = cmd.label;
    btn.title = cmd.text;
    if (cmd.action === "shapefile_upload") {
      btn.classList.add("saved-cmd-btn-shapefile");
      btn.title = "Shapefile seç (.zip/.rar) — koordinatlar dosyadan okunur";
    }
    btn.addEventListener("click", () => runSavedCommand(cmd));
    li.appendChild(btn);
    list.appendChild(li);
  });

  block.appendChild(list);
  container.appendChild(block);
}

function renderSeedResults(container, data) {
  const seed = data.seed;
  if (!seed) return;

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = [
    seed.item_title,
    seed.layer_name,
    `${seed.added_count} kayıt eklendi`,
    `Toplam: ${seed.total_count}`,
  ].join(" · ");
  block.appendChild(meta);

  if (seed.samples_preview?.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    seed.samples_preview.forEach((attrs) => {
      const item = document.createElement("li");
      const label = attrs.ad || attrs.name || JSON.stringify(attrs);
      item.textContent = label;
      list.appendChild(item);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
}

function renderPoiSearchResults(container, data) {
  const poi = data.poi_search;
  if (!poi) return;

  showItemDetailPanel(poi);

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = [
    poi.place,
    poi.category,
    `${poi.found_count} POI bulundu`,
    `Kaynak: ${poi.source || "osm"}`,
  ].join(" · ");
  block.appendChild(meta);

  if (poi.pois_preview?.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    poi.pois_preview.forEach((item) => {
      const li = document.createElement("li");
      li.textContent = item.aciklama ? `${item.ad} — ${item.aciklama}` : item.ad;
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  if (data.import_hint) {
    const hint = document.createElement("div");
    hint.className = "query-meta";
    hint.textContent = data.import_hint;
    block.appendChild(hint);
  }

  container.appendChild(block);
}

function renderPoiLookupResults(container, data) {
  const poi = data.poi_lookup;
  if (!poi) return;

  showItemDetailPanel(poi);

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = [
    poi.name,
    poi.address,
    poi.latitude != null && poi.longitude != null
      ? `${Number(poi.latitude).toFixed(5)}, ${Number(poi.longitude).toFixed(5)}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  container.appendChild(block);
}

function renderPoiImportResults(container, data) {
  const poi = data.poi_import;
  if (!poi) return;

  showItemDetailPanel(poi);

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = [
    poi.place,
    poi.category,
    `${poi.found_count} POI bulundu`,
    `${poi.added_count} kayıt eklendi`,
    `Toplam: ${poi.total_count}`,
    `Kaynak: ${poi.source || "osm"}`,
  ].join(" · ");
  block.appendChild(meta);

  if (poi.pois_preview?.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    poi.pois_preview.forEach((item) => {
      const li = document.createElement("li");
      li.textContent = item.aciklama ? `${item.ad} — ${item.aciklama}` : item.ad;
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
}

function renderFieldUpdateResults(container, data) {
  const update = data.field_update;
  if (!update) return;

  showItemDetailPanel(update);

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.innerHTML = [
    `<strong>${update.item_title}</strong>`,
    update.field_name && `Alan: ${update.field_name}`,
    update.field_added ? "yeni alan eklendi" : null,
    update.updated_count != null && `${update.updated_count} kayıt güncellendi`,
    update.populate_mode && `mod: ${update.populate_mode}`,
    update.where && update.where !== "1=1" ? `where: ${update.where}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (update.preview?.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    update.preview.forEach((row) => {
      const li = document.createElement("li");
      const field = update.field_name;
      li.textContent = field && row[field] ? String(row[field]) : JSON.stringify(row);
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  container.appendChild(block);
}

function renderOsmLayerResults(container, data) {
  const layer = data.osm_layer;
  if (!layer) return;

  showItemDetailPanel(layer);

  const block = document.createElement("div");
  block.className = "seed-results";

  const meta = document.createElement("div");
  meta.className = "query-meta";
  const countLabel = layer.dataset === "buildings" ? "bina" : "yol";
  meta.innerHTML = [
    `<strong>${layer.item_title}</strong>`,
    layer.place,
    `${layer.found_count} ${countLabel}`,
    layer.dataset && `dataset: ${layer.dataset}`,
    layer.service_url && `<a href="${layer.service_url}" target="_blank" rel="noopener noreferrer">Servis URL</a>`,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  const previewItems = layer.buildings_preview || layer.roads_preview || [];
  if (previewItems.length) {
    const list = document.createElement("ul");
    list.className = "seed-preview-list";
    previewItems.forEach((item) => {
      const li = document.createElement("li");
      if (item.yol_tipi) {
        li.textContent = `${item.ad} (${item.yol_tipi})`;
      } else {
        const kat = item.kat ? `, ${item.kat} kat` : "";
        li.textContent = `${item.ad} (${item.bina_tipi || "bina"}${kat})`;
      }
      list.appendChild(li);
    });
    block.appendChild(list);
  }

  if (layer.item_id && layer.found_count > 0) {
    appendMapShowButton(block, {
      itemId: layer.item_id,
      title: layer.item_title,
    });
  }

  container.appendChild(block);
}

function renderFilterPreview(container, data) {
  const preview = data.spatial_preview || data.filter_preview;
  if (!preview) return;

  showFilterPreviewPanel(preview);

  const block = document.createElement("div");
  block.className = "filter-results holo-card";

  const label = preview.analysis?.label || preview.filter?.label;
  const hasDistance = preview.preview?.some((row) => row.mesafe_m != null);

  const meta = document.createElement("div");
  meta.className = "query-meta";
  meta.textContent = [
    label,
    `${preview.matched_count} eşleşme`,
    `${preview.total_features} toplam`,
    preview.preview?.length ? `İlk ${preview.preview.length} kayıt gösteriliyor` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  block.appendChild(meta);

  if (!preview.preview?.length) {
    const empty = document.createElement("div");
    empty.className = "search-empty";
    empty.textContent = "Analize uyan kayıt bulunamadı.";
    block.appendChild(empty);
    container.appendChild(block);
    return;
  }

  const tableWrap = document.createElement("div");
  tableWrap.className = "query-table-wrap";
  const table = document.createElement("table");
  table.className = "query-table";
  table.innerHTML = hasDistance
    ? `<thead><tr><th>Yol</th><th>Tip</th><th>Uzunluk (m)</th><th>Mesafe (m)</th></tr></thead><tbody></tbody>`
    : `<thead><tr><th>Yol</th><th>Tip</th><th>Uzunluk (m)</th></tr></thead><tbody></tbody>`;
  const tbody = table.querySelector("tbody");
  preview.preview.forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = hasDistance
      ? `
      <td>${row.ad || "—"}</td>
      <td>${row.yol_tipi || "—"}</td>
      <td>${row.uzunluk_m ?? "—"}</td>
      <td>${row.mesafe_m ?? "—"}</td>
    `
      : `
      <td>${row.ad || "—"}</td>
      <td>${row.yol_tipi || "—"}</td>
      <td>${row.uzunluk_m ?? "—"}</td>
    `;
    tbody.appendChild(tr);
  });
  tableWrap.appendChild(table);
  block.appendChild(tableWrap);

  const hint = document.createElement("div");
  hint.className = "filter-preview-hint";
  hint.textContent = "Sağ panelde detaylı önizleme var. Haritada görmek için butonu kullanın.";
  block.appendChild(hint);

  if (data.spatial_params && preview.item_id) {
    rememberSpatialContext(preview, data.spatial_params);
  }

  const columns = hasDistance
    ? ["ad", "yol_tipi", "uzunluk_m", "mesafe_m"]
    : Object.keys(preview.preview[0] || { ad: 1, yol_tipi: 1, uzunluk_m: 1 });
  appendPdfReportButton(block, {
    title: preview.item_title || preview.title || "Analiz raporu",
    subtitle: preview.layer_name,
    analysis_label: label,
    columns,
    rows: preview.preview,
    stats: {
      eslesme: preview.matched_count,
      toplam: preview.total_features,
    },
    map_note: "Harita onizlemesi uygulama icinde acilabilir.",
  });

  container.appendChild(block);
}

async function runLayerQuery(itemId, title, where = "1=1") {
  if (isLoading || !sessionId) return;
  setLoading(true);
  addMessage("user", `${title} katmanında sorgu: ${where}`);

  const loadingBubble = addMessage("assistant", "Sorgu çalıştırılıyor");
  loadingBubble.classList.add("loading-dots");

  try {
    const query = await api(`/api/portal/items/${itemId}/query`, {
      method: "POST",
      body: JSON.stringify({ where, limit: 50 }),
    });
    loadingBubble.parentElement.remove();
    await handleAssistantResponseAsync({
      type: "query_results",
      message: `${query.item_title} sorgu sonuçları`,
      query,
      phase: "chatting",
    });
  } catch (err) {
    loadingBubble.parentElement.remove();
    addSystemMessage(`Sorgu hatası: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

function renderSearchResults(container, data) {
  const block = document.createElement("div");
  block.className = "search-results";

  const meta = document.createElement("div");
  meta.className = "search-meta";
  const typeLabel = data.search_params?.item_type ? ` · ${data.search_params.item_type}` : "";
  meta.textContent = `${data.items?.length || 0} sonuç · "${data.search_params?.query || "*"}"${typeLabel}`;
  block.appendChild(meta);

  if (data.context_hint) {
    const hint = document.createElement("div");
    hint.className = "context-hint";
    hint.textContent = data.context_hint;
    block.appendChild(hint);
  }

  if (!data.items?.length) {
    const empty = document.createElement("div");
    empty.className = "search-empty";
    empty.textContent = "Eşleşen içerik bulunamadı.";
    block.appendChild(empty);
    container.appendChild(block);
    return;
  }

  const list = document.createElement("div");
  list.className = "search-list";

  data.items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "search-item";

    const title = document.createElement("div");
    title.className = "search-item-title";
    const prefix = item.index ? `${item.index}. ` : "";
    if (item.url) {
      const link = document.createElement("a");
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = `${prefix}${item.title}`;
      title.appendChild(link);
    } else {
      title.textContent = `${prefix}${item.title}`;
    }

    const details = document.createElement("div");
    details.className = "search-item-details";
    const parts = [item.type, item.owner && `@${item.owner}`, item.modified && `Güncelleme: ${item.modified}`]
      .filter(Boolean);
    details.textContent = parts.join(" · ");

    row.appendChild(title);
    row.appendChild(details);

    if (item.tags?.length) {
      const tags = document.createElement("div");
      tags.className = "search-item-tags";
      tags.textContent = item.tags.slice(0, 5).join(", ");
      row.appendChild(tags);
    }

    const actions = document.createElement("div");
    actions.className = "search-item-actions";
    const detailBtn = document.createElement("button");
    detailBtn.className = "btn-detail";
    detailBtn.textContent = "Detay";
    detailBtn.addEventListener("click", () => fetchItemDetail(item.id, item.title));
    actions.appendChild(detailBtn);
    row.appendChild(actions);

    list.appendChild(row);
  });

  block.appendChild(list);
  container.appendChild(block);
  syncSessionLayerContext(data.items).catch(() => {});
}

async function syncSessionDatastoreContext(datastores) {
  if (!sessionId || !Array.isArray(datastores) || !datastores.length) return;
  try {
    await api(`/api/sessions/${sessionId}/context/datastores`, {
      method: "POST",
      body: JSON.stringify({ datastores }),
    });
  } catch (err) {
    console.warn("Datastore bağlamı oturuma yazılamadı:", err.message);
  }
}

async function syncSessionLayerContext(items) {
  if (!sessionId || !Array.isArray(items) || !items.length) return;
  try {
    await api(`/api/sessions/${sessionId}/context/layers`, {
      method: "POST",
      body: JSON.stringify({ items }),
    });
  } catch (err) {
    console.warn("Katman bağlamı oturuma yazılamadı:", err.message);
  }
}

function renderDatastoreList(container, data) {
  const block = document.createElement("div");
  block.className = "search-results datastore-results";

  const meta = document.createElement("div");
  meta.className = "search-meta";
  meta.textContent = `${data.datastores?.length || 0} kayıtlı datastore`;
  block.appendChild(meta);

  if (data.context_hint) {
    const hint = document.createElement("div");
    hint.className = "context-hint";
    hint.textContent = data.context_hint;
    block.appendChild(hint);
  }

  const list = document.createElement("div");
  list.className = "search-list";

  (data.datastores || []).forEach((item) => {
    const row = document.createElement("div");
    row.className = "search-item";

    const title = document.createElement("div");
    title.className = "search-item-title";
    title.textContent = item.label || `${item.index}. ${item.display_name || item.name}`;

    const details = document.createElement("div");
    details.className = "search-item-details";
    const parts = [
      item.connection_type || item.type,
      item.path,
      item.configured ? "aktif" : null,
    ].filter(Boolean);
    details.textContent = parts.join(" · ");

    row.appendChild(title);
    row.appendChild(details);
    list.appendChild(row);
  });

  block.appendChild(list);
  container.appendChild(block);
  syncSessionDatastoreContext(data.datastores).catch(() => {});
}

function renderDatastorePublishedLayers(container, data) {
  const block = document.createElement("div");
  block.className = "search-results datastore-published-layers";

  const meta = document.createElement("div");
  meta.className = "search-meta";
  meta.textContent = data.message || `${data.layers?.length || 0} yayınlı katman`;
  block.appendChild(meta);

  if (data.context_hint) {
    const hint = document.createElement("div");
    hint.className = "context-hint";
    hint.textContent = data.context_hint;
    block.appendChild(hint);
  }

  const list = document.createElement("div");
  list.className = "search-list";

  (data.layers || []).forEach((item) => {
    const row = document.createElement("div");
    row.className = "search-item";

    const title = document.createElement("div");
    title.className = "search-item-title";
    title.textContent = item.label || `${item.index}. ${item.service_name}`;

    const details = document.createElement("div");
    details.className = "search-item-details";
    const parts = [
      item.publish_status,
      item.feature_count != null ? `${item.feature_count} kayıt` : null,
      item.service_url,
    ].filter(Boolean);
    details.textContent = parts.join(" · ");

    row.appendChild(title);
    row.appendChild(details);
    list.appendChild(row);
  });

  block.appendChild(list);
  container.appendChild(block);
}

function renderDatastoreDetail(container, data) {
  const block = document.createElement("div");
  block.className = "datastore-detail holo-card";

  const ds = data.datastore || {};
  const title = document.createElement("div");
  title.className = "datastore-detail-title";
  title.textContent = ds.display_name || ds.name || data.message || "Datastore bağlantısı";
  block.appendChild(title);

  if (ds.name && ds.name !== title.textContent) {
    const subtitle = document.createElement("div");
    subtitle.className = "datastore-detail-subtitle";
    subtitle.textContent = ds.name;
    block.appendChild(subtitle);
  }

  const grid = document.createElement("dl");
  grid.className = "datastore-detail-grid";

  (data.detail_rows || []).forEach((row) => {
    const dt = document.createElement("dt");
    dt.textContent = row.label;
    const dd = document.createElement("dd");
    dd.textContent = row.value;
    grid.appendChild(dt);
    grid.appendChild(dd);
  });

  if (grid.childNodes.length) {
    block.appendChild(grid);
  }

  if (ds.connection_summary) {
    const connBlock = document.createElement("details");
    connBlock.className = "datastore-detail-connection";

    const summary = document.createElement("summary");
    summary.textContent = "Bağlantı dizesi";
    connBlock.appendChild(summary);

    const code = document.createElement("code");
    code.className = "datastore-detail-code";
    code.textContent = ds.connection_summary;
    connBlock.appendChild(code);
    block.appendChild(connBlock);
  }

  if (data.context_hint) {
    const hint = document.createElement("div");
    hint.className = "context-hint";
    hint.textContent = data.context_hint;
    block.appendChild(hint);
  }

  container.appendChild(block);
}

function renderContextSelection(container, data) {
  const block = document.createElement("div");
  block.className = "context-selection";

  const title = document.createElement("div");
  title.className = "context-selection-title";
  title.textContent = data.message || "Seçim kaydedildi.";
  block.appendChild(title);

  const datastore = data.datastore;
  if (datastore?.name) {
    const meta = document.createElement("div");
    meta.className = "context-selection-meta";
    const display = datastore.display_name || datastore.name;
    meta.textContent = display !== datastore.name ? `${display} · ${datastore.name}` : datastore.name;
    block.appendChild(meta);
  }

  if (data.context_hint) {
    const hint = document.createElement("div");
    hint.className = "context-hint";
    hint.textContent = data.context_hint;
    block.appendChild(hint);
  }

  container.appendChild(block);
}

const chatContextState = {
  datastore: null,
  layer: null,
};

function updateChatContextBar(dialogContext) {
  if (!dialogContext) return;

  if (dialogContext.active_datastore_name) {
    chatContextState.datastore = {
      name: dialogContext.active_datastore_name,
      display_name:
        dialogContext.active_datastore_display_name ||
        dialogContext.active_datastore_name,
      mention_token:
        dialogContext.active_datastore?.mention_token ||
        dialogContext.active_datastore_display_name ||
        dialogContext.active_datastore_name,
    };
  }

  if (dialogContext.active_layer_title || dialogContext.active_layer_id) {
    chatContextState.layer = {
      id: dialogContext.active_layer_id,
      title: dialogContext.active_layer_title,
      mention_token:
        dialogContext.active_layer?.mention_token ||
        dialogContext.active_layer_title ||
        dialogContext.active_layer_id,
    };
  }

  renderChatContextBar();
  refreshRegisteredDbPanel().catch(() => {});
}

function renderChatContextBar() {
  if (!chatContextBar) return;

  let visible = false;
  const defaults = loadDefaultContext();

  if (activeDatastoreChip) {
    if (chatContextState.datastore) {
      const label =
        chatContextState.datastore.display_name || chatContextState.datastore.name;
      activeDatastoreChip.classList.remove("hidden");
      datastoreChipWrap?.classList.remove("hidden");
      activeDatastoreChip.title = chatContextState.datastore.name || label;
      activeDatastoreChip.innerHTML = `<span class="context-chip-text">${label}</span>`;
      if (pinDatastoreBtn) {
        const pinned =
          defaults?.datastore?.name &&
          defaults.datastore.name === chatContextState.datastore.name;
        pinDatastoreBtn.classList.toggle("is-pinned", Boolean(pinned));
        pinDatastoreBtn.title = pinned ? "Varsayılan datastore" : "Varsayılan datastore yap";
      }
      visible = true;
    } else {
      activeDatastoreChip.classList.add("hidden");
      activeDatastoreChip.innerHTML = "";
      datastoreChipWrap?.classList.add("hidden");
    }
  }

  if (activeLayerChip) {
    if (chatContextState.layer?.title) {
      const label = chatContextState.layer.title;
      activeLayerChip.classList.remove("hidden");
      layerChipWrap?.classList.remove("hidden");
      activeLayerChip.title = chatContextState.layer.id
        ? `${label} (${chatContextState.layer.id})`
        : label;
      activeLayerChip.innerHTML = `<span class="context-chip-text">${label}</span>`;
      if (pinLayerBtn) {
        const pinned =
          defaults?.layer?.id && defaults.layer.id === chatContextState.layer.id;
        pinLayerBtn.classList.toggle("is-pinned", Boolean(pinned));
        pinLayerBtn.title = pinned ? "Varsayılan katman" : "Varsayılan katman yap";
      }
      visible = true;
    } else {
      activeLayerChip.classList.add("hidden");
      activeLayerChip.innerHTML = "";
      layerChipWrap?.classList.add("hidden");
    }
  }

  chatContextBar.classList.toggle("hidden", !visible);
}

function loadDefaultContext() {
  try {
    return JSON.parse(localStorage.getItem(DEFAULT_CONTEXT_KEY) || "null");
  } catch (_err) {
    return null;
  }
}

function saveDefaultContext(patch) {
  const prev = loadDefaultContext() || {};
  const next = { ...prev, ...patch };
  localStorage.setItem(DEFAULT_CONTEXT_KEY, JSON.stringify(next));
  renderChatContextBar();
}

async function applyDefaultContextIfNeeded() {
  const defaults = loadDefaultContext();
  if (!defaults || !sessionId) return;

  const hasDatastore = Boolean(chatContextState.datastore?.name);
  const hasLayer = Boolean(chatContextState.layer?.id);
  if (hasDatastore && hasLayer) return;

  const body = {};
  if (!hasDatastore && defaults.datastore?.name) {
    body.datastore_name = defaults.datastore.name;
  }
  if (!hasLayer && defaults.layer?.id) {
    body.layer_id = defaults.layer.id;
    body.layer_title = defaults.layer.title || "";
  }
  if (!body.datastore_name && !body.layer_id) return;

  try {
    const res = await api(`/api/sessions/${sessionId}/context/apply-defaults`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    if (res.dialog_context) {
      updateChatContextBar(res.dialog_context);
    }
  } catch (_err) {
    /* varsayılan bağlam isteğe bağlı */
  }
}

function insertMentionAtCursor(token) {
  if (!messageInput || !token) return;
  const value = messageInput.value;
  const start = messageInput.selectionStart ?? value.length;
  const end = messageInput.selectionEnd ?? value.length;
  const mention = `@${token}`;
  const needsSpaceBefore = start > 0 && !/\s/.test(value[start - 1]);
  const prefix = needsSpaceBefore ? " " : "";
  const next = `${value.slice(0, start)}${prefix}${mention} ${value.slice(end)}`;
  messageInput.value = next;
  const cursor = start + prefix.length + mention.length + 1;
  messageInput.setSelectionRange(cursor, cursor);
  messageInput.focus();
  messageInput.dispatchEvent(new Event("input", { bubbles: true }));
}

function insertMentionToken(item) {
  const parsed = parseAtMentionInput(messageInput.value);
  const token = item.mention_token || item.display_name || item.title || item.name;
  if (!token) return;

  if (parsed) {
    const before = messageInput.value.slice(0, parsed.atIndex);
    const after = messageInput.value.slice(parsed.replaceEnd);
    messageInput.value = `${before}@${token} ${after}`;
    const cursor = before.length + token.length + 2;
    messageInput.setSelectionRange(cursor, cursor);
  } else {
    insertMentionAtCursor(token);
  }

  messageInput.focus();
  closeContextPicker();
}

function bindContextChipHandlers() {
  activeDatastoreChip?.addEventListener("click", () => {
    const token =
      chatContextState.datastore?.mention_token || chatContextState.datastore?.display_name;
    if (token) insertMentionAtCursor(token);
  });
  activeLayerChip?.addEventListener("click", () => {
    const token = chatContextState.layer?.mention_token || chatContextState.layer?.title;
    if (token) insertMentionAtCursor(token);
  });
  pinDatastoreBtn?.addEventListener("click", (event) => {
    event.stopPropagation();
    if (!chatContextState.datastore) return;
    saveDefaultContext({
      datastore: {
        name: chatContextState.datastore.name,
        display_name: chatContextState.datastore.display_name,
        mention_token: chatContextState.datastore.mention_token,
      },
    });
    addSystemMessage("Varsayılan datastore kaydedildi.", "info");
  });
  pinLayerBtn?.addEventListener("click", (event) => {
    event.stopPropagation();
    if (!chatContextState.layer?.id) return;
    saveDefaultContext({
      layer: {
        id: chatContextState.layer.id,
        title: chatContextState.layer.title,
        mention_token: chatContextState.layer.mention_token,
      },
    });
    addSystemMessage("Varsayılan katman kaydedildi.", "info");
  });
}

bindContextChipHandlers();

function loadRecentCommands() {
  try {
    return JSON.parse(localStorage.getItem("arcgis-recent-cmds") || "[]");
  } catch (_err) {
    return [];
  }
}

function renderRecentCommands() {
  if (!recentCommandList) return;
  const commands = loadRecentCommands();
  recentCommandList.innerHTML = "";
  if (!commands.length) {
    const empty = document.createElement("li");
    empty.className = "recent-command-empty";
    empty.textContent = "Henüz komut yok";
    recentCommandList.appendChild(empty);
    return;
  }
  commands.forEach((text, index) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `recent-command-btn recent-command-btn-${(index % 4) + 1}`;
    btn.title = text;
    btn.textContent = text.length > 72 ? `${text.slice(0, 69)}…` : text;
    btn.addEventListener("click", () => {
      messageInput.value = text;
      messageInput.focus();
      messageInput.dispatchEvent(new Event("input", { bubbles: true }));
    });
    li.appendChild(btn);
    recentCommandList.appendChild(li);
  });
}

async function refreshRegisteredDbPanel() {
  if (!registeredDbStatus || !registeredDbSection) return;
  try {
    const datastoreRef =
      chatContextState.datastore?.name ||
      chatContextState.datastore?.display_name ||
      "";
    const statusQuery = datastoreRef
      ? `?datastore=${encodeURIComponent(datastoreRef)}`
      : "";
    const status = await api(`/api/publish/registered/status${statusQuery}`);
    if (!status.enabled) {
      registeredDbSection.classList.add("hidden");
      return;
    }
    registeredDbSection.classList.remove("hidden");

    const db = status.database || {};
    const dsName =
      chatContextState.datastore?.display_name ||
      chatContextState.datastore?.name ||
      status.datastore_name ||
      "—";
    const dbKnown = Boolean(db.host && db.database);
    const dbLine = db.connected
      ? `DB: ${db.host}/${db.database} · ${db.user || "?"}`
      : dbKnown
        ? `DB: ${db.host}/${db.database} · ${db.user || "?"} (şifre ArcGIS'te)`
        : db.note || db.error || "DB bağlantısı yok";

    const statusClass = db.connected || (dbKnown && db.password_protected) ? "ok" : db.error ? "warn" : "warn";
    registeredDbStatus.className = `registered-db-status ${statusClass}`;
    registeredDbStatus.textContent = `DS: ${dsName} · ${dbLine}`;

    if (registeredLayerList) {
      registeredLayerList.innerHTML = "";
      const datastoreRef = chatContextState.datastore?.name || status.datastore_name || "";
      let layers = [];
      let layerError = null;
      if (datastoreRef) {
        try {
          const layerData = await api(
            `/api/publish/registered/layers?datastore=${encodeURIComponent(datastoreRef)}`
          );
          layers = layerData.layers || [];
          layerError = layerData.error || null;
        } catch (layerErr) {
          layerError = layerErr.message;
        }
      }
      if (layerError) {
        const li = document.createElement("li");
        li.className = "registered-layer-error";
        const friendly = layerError.startsWith("HTTP ")
          ? "Yerel kayıt defteri DB bağlantısı kurulamadı (DB_HOST/DB_NAME)."
          : layerError;
        li.textContent = `Katman listesi: ${friendly}`;
        registeredLayerList.appendChild(li);
      } else if (!layers.length) {
        const li = document.createElement("li");
        li.textContent = "Yayınlı katman yok";
        registeredLayerList.appendChild(li);
      } else {
        layers.slice(0, 8).forEach((layer) => {
          const li = document.createElement("li");
          li.innerHTML = `<strong>${layer.service_name || layer.table_name}</strong><span class="registered-layer-meta">${layer.publish_status || "—"} · ${layer.feature_count ?? 0} kayıt</span>`;
          registeredLayerList.appendChild(li);
        });
      }
    }
  } catch (err) {
    registeredDbSection.classList.remove("hidden");
    registeredDbStatus.className = "registered-db-status error";
    registeredDbStatus.textContent = `Kayıtlı DB durumu alınamadı: ${err.message}`;
  }
}

const contextPickerState = {
  open: false,
  mode: "prefix",
  kind: null,
  query: "",
  items: [],
  activeIndex: 0,
  requestId: 0,
  loading: false,
};

let contextPickerTimer = null;

function parseAtMentionInput(value) {
  const text = String(value || "");
  const match = text.match(/(?:^|\s)@([^\s@]*)$/);
  if (!match) return null;
  const query = match[1] || "";
  const atIndex = text.lastIndexOf(`@${query}`);
  return {
    kind: "mention",
    prefix: "@",
    query,
    atIndex,
    replaceEnd: text.length,
  };
}

function parsePickerInput(value) {
  const match = String(value || "").match(/^([ld]):\s*(.*)$/i);
  if (!match) return null;
  return {
    kind: match[1].toLowerCase() === "l" ? "layer" : "datastore",
    prefix: `${match[1].toLowerCase()}:`,
    query: (match[2] || "").trim(),
  };
}

function closeContextPicker() {
  contextPickerState.open = false;
  contextPickerState.mode = "prefix";
  contextPickerState.activeIndex = 0;
  if (contextPicker) {
    contextPicker.classList.add("hidden");
    contextPickerList.innerHTML = "";
  }
}

function resolvePickerDisplayFromCommand(text) {
  const parsed = parsePickerInput(text);
  if (!parsed?.query || !contextPickerState.items.length) {
    return null;
  }
  if (contextPickerState.kind && parsed.kind !== contextPickerState.kind) {
    return null;
  }

  const query = parsed.query;
  let item = null;
  if (/^\d+$/.test(query)) {
    const index = Number(query);
    item =
      contextPickerState.items.find((entry) => Number(entry.index) === index) ||
      contextPickerState.items[index - 1];
  } else {
    const norm = query.toLowerCase();
    item = contextPickerState.items.find((entry) => {
      const values = [
        entry.title,
        entry.name,
        entry.display_name,
        entry.id,
      ]
        .filter(Boolean)
        .map((value) => String(value).toLowerCase());
      return values.some((value) => value.includes(norm) || norm.includes(value));
    });
  }

  if (!item) return null;
  return buildPickerDisplayMessage(item, parsed.kind);
}

function formatPickerItemLabel(item, kind) {
  if (kind === "datastore") {
    return item.label || `${item.index}. ${item.display_name || item.name}`;
  }
  const title = item.title || item.name || "(İsimsiz)";
  const meta = [item.type, item.owner && `@${item.owner}`].filter(Boolean).join(" · ");
  return `${item.index}. ${title}${meta ? ` — ${meta}` : ""}`;
}

function buildPickerDisplayMessage(item, kind) {
  if (kind === "layer") {
    const title = item.title || item.name || "Katman";
    const meta = [item.type, item.owner && `@${item.owner}`].filter(Boolean).join(" · ");
    return meta ? `Katman seçildi: ${title} (${meta})` : `Katman seçildi: ${title}`;
  }

  const label = item.display_name || item.name || "Datastore";
  return `Datastore seçildi: ${label}`;
}

function buildPickerCommand(item, kind) {
  const prefix = kind === "layer" ? "l:" : "d:";
  const token = item.index ?? (kind === "layer" ? item.id : item.name);
  return `${prefix}${token}`;
}

function setContextPickerLoading(loading) {
  if (!contextPickerList) return;
  contextPickerState.loading = loading;
  if (contextPicker) {
    contextPicker.classList.toggle("is-loading", loading);
  }
  if (loading) {
    contextPickerList.innerHTML = `
      <li class="context-picker-loading" aria-live="polite">
        <span class="picker-spinner" aria-hidden="true"></span>
        <span>Liste yükleniyor…</span>
      </li>`;
  }
}

function renderContextPickerList() {
  if (!contextPicker || !contextPickerList) return;

  contextPickerList.innerHTML = "";
  let lastSection = null;

  contextPickerState.items.forEach((item, index) => {
    if (contextPickerState.mode === "mention" && item.section && item.section !== lastSection) {
      const section = document.createElement("li");
      section.className = "context-picker-section";
      section.textContent =
        item.section === "active"
          ? "Aktif bağlam"
          : item.section === "layer"
            ? "Katmanlar"
            : "Datastore";
      contextPickerList.appendChild(section);
      lastSection = item.section;
    }

    const li = document.createElement("li");
    li.className = "context-picker-item";
    if (index === contextPickerState.activeIndex) {
      li.classList.add("active");
    }
    if (item.active) {
      li.classList.add("is-active-context");
    }
    li.setAttribute("role", "option");
    li.dataset.index = String(index);

    const titleEl = document.createElement("span");
    titleEl.className = "context-picker-item-title";
    if (contextPickerState.mode === "mention") {
      titleEl.textContent = item.label || item.mention_token || item.title || item.name;
    } else if (contextPickerState.kind === "datastore") {
      titleEl.textContent = `${item.index}. ${item.display_name || item.name}`;
    } else {
      titleEl.textContent = `${item.index}. ${item.title || item.name || "(İsimsiz)"}`;
    }

    const metaEl = document.createElement("span");
    metaEl.className = "context-picker-item-meta";
    if (contextPickerState.mode === "mention") {
      const parts =
        item.kind === "datastore"
          ? ["Datastore", item.path, item.active ? "aktif" : null]
          : ["Katman", item.type, item.owner && `@${item.owner}`, item.active ? "aktif" : null];
      metaEl.textContent = parts.filter(Boolean).join(" · ");
    } else if (contextPickerState.kind === "datastore") {
      const parts = [item.connection_type || item.type, item.path].filter(Boolean);
      metaEl.textContent = parts.join(" · ");
    } else {
      const parts = [item.type, item.owner && `@${item.owner}`].filter(Boolean);
      metaEl.textContent = parts.join(" · ");
    }

    li.appendChild(titleEl);
    if (metaEl.textContent) {
      li.appendChild(metaEl);
    }

    li.addEventListener("mousedown", (event) => {
      event.preventDefault();
      contextPickerState.activeIndex = index;
      applyContextPickerSelection();
    });

    contextPickerList.appendChild(li);
  });
}

function openContextPicker(kind, query) {
  if (!contextPicker || !sessionId) return;

  contextPickerState.open = true;
  contextPickerState.kind = kind;
  contextPickerState.mode = kind === "mention" ? "mention" : "prefix";
  contextPickerState.query = query;
  contextPickerState.items = [];
  contextPicker.classList.remove("hidden");
  contextPickerHeader.textContent =
    kind === "mention"
      ? "Bağlam seçici (@)"
      : kind === "layer"
        ? "Katman seçici (l:)"
        : "Datastore seçici (d:)";
  setContextPickerLoading(true);

  if (contextPickerTimer) {
    clearTimeout(contextPickerTimer);
  }

  contextPickerTimer = setTimeout(() => {
    refreshContextPicker().catch((err) => {
      setContextPickerLoading(false);
      contextPickerHeader.textContent = `Liste alınamadı: ${err.message}`;
      if (contextPickerList) {
        contextPickerList.innerHTML = `<li class="context-picker-empty">${err.message}</li>`;
      }
    });
  }, 120);
}

async function refreshContextPicker() {
  if (!contextPickerState.open || !sessionId) return;

  setContextPickerLoading(true);
  const requestId = ++contextPickerState.requestId;
  const kindToken =
    contextPickerState.kind === "mention"
      ? "@"
      : contextPickerState.kind === "layer"
        ? "l"
        : "d";
  const params = new URLSearchParams({
    kind: kindToken,
    q: contextPickerState.query || "",
  });

  try {
    const data = await api(`/api/sessions/${sessionId}/picker?${params.toString()}`);
    if (!contextPickerState.open || requestId !== contextPickerState.requestId) return;

    contextPickerState.items = data.items || [];
    if (contextPickerState.activeIndex >= contextPickerState.items.length) {
      contextPickerState.activeIndex = 0;
    }

    const total = data.total ?? contextPickerState.items.length;
    contextPickerHeader.textContent =
      contextPickerState.kind === "mention"
        ? `Bağlam seçici · ${contextPickerState.items.length}/${total}`
        : contextPickerState.kind === "layer"
          ? `Katman seçici · ${contextPickerState.items.length}/${total}`
          : `Datastore seçici · ${contextPickerState.items.length}/${total}`;

    setContextPickerLoading(false);
    if (!contextPickerState.items.length) {
      contextPickerList.innerHTML = `<li class="context-picker-empty">Sonuç bulunamadı</li>`;
      return;
    }
    renderContextPickerList();
  } catch (err) {
    if (requestId !== contextPickerState.requestId) return;
    setContextPickerLoading(false);
    throw err;
  }
}

function applyContextPickerSelection() {
  const item = contextPickerState.items[contextPickerState.activeIndex];
  if (!item || !contextPickerState.open) return false;

  if (contextPickerState.mode === "mention") {
    insertMentionToken(item);
    return true;
  }

  const command = buildPickerCommand(item, contextPickerState.kind);
  const displayText = buildPickerDisplayMessage(item, contextPickerState.kind);
  closeContextPicker();
  messageInput.value = "";
  sendMessage(command, { displayText });
  return true;
}

function handleContextPickerKeydown(event) {
  if (!contextPickerState.open) return false;

  if (event.key === "ArrowDown") {
    event.preventDefault();
    if (!contextPickerState.items.length) return true;
    contextPickerState.activeIndex =
      (contextPickerState.activeIndex + 1) % contextPickerState.items.length;
    renderContextPickerList();
    return true;
  }

  if (event.key === "ArrowUp") {
    event.preventDefault();
    if (!contextPickerState.items.length) return true;
    contextPickerState.activeIndex =
      (contextPickerState.activeIndex - 1 + contextPickerState.items.length) %
      contextPickerState.items.length;
    renderContextPickerList();
    return true;
  }

  if (event.key === "Escape") {
    event.preventDefault();
    closeContextPicker();
    return true;
  }

  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (contextPickerState.items.length) {
      applyContextPickerSelection();
    } else if (contextPickerState.mode === "prefix") {
      closeContextPicker();
      sendMessage();
    } else {
      closeContextPicker();
    }
    return true;
  }

  return false;
}

function handleAssistantResponse(data) {
  return handleAssistantResponseAsync(data);
}

async function handleAssistantResponseAsync(data, options = {}) {
  updatePhase(data.phase);

  if (data.dialog_context) {
    updateChatContextBar(data.dialog_context);
  }

  const messageText = data.message || "";
  let bubble;

  if (messageText) {
    bubble = addMessage("assistant", "");
    bubble.classList.add("decode-target");
    const isLive = liveDialog?.shouldResumeAfterReply?.();
    const shouldAwaitSpeech = options.awaitSpeech || isLive;

    if (shouldAwaitSpeech) {
      try {
        await presentAssistantMessage(bubble, messageText, {
          live: isLive,
          speak: true,
          onSpeakStart: () => {
            if (isLive && liveDialog?.active && speech.enabled) setVoiceStatus("Yanıtlıyorum…");
          },
        });
      } catch (err) {
        setVoiceStatus(`TTS: ${err.message || "OpenAI ses hatası"}`);
        telemetry.log("TTS hatası");
      }
    } else {
      await presentAssistantMessage(bubble, messageText, { live: false, speak: false });
      speech.speak(messageText).catch((err) => {
        setVoiceStatus(`TTS: ${err.message || "ses hatası"}`);
      });
    }
  } else {
    bubble = addMessage("assistant", "");
  }

  telemetry.recordResponse(data, options.latencyMs);

  if (messageText) {
    sessionTimeline.push("assistant", timelineLabel(messageText));
  } else if (data.type === "spatial_preview" || data.type === "filter_preview") {
    sessionTimeline.push("spatial", "Analiz sonucu");
  } else if (data.type === "search_results") {
    sessionTimeline.push("system", `${data.items?.length || 0} arama sonucu`);
  }

  if (data.type === "question" && data.question) {
    pendingQuestion = data.question;
    renderQuestion(bubble, data.question, (selectedId) => {
      handleQuestionAnswer(data.question.id, [selectedId]);
    });
  }

  if (data.type === "schema_proposal" && data.schema) {
    showSchema(data.schema);
  }

  if (data.publish_summary) {
    renderPublishSummary(bubble, data.publish_summary);
  }

  if (data.type === "excel_preview" && data.excel_preview) {
    renderExcelPreview(bubble, data);
  }

  if (data.type === "saved_commands_list" && data.saved_commands) {
    renderSavedCommandsList(bubble, data);
  }

  if (data.type === "file_upload_requested") {
    const hint = document.createElement("div");
    hint.className = "query-meta";
    hint.textContent = data.message || "Dosya seçin.";
    bubble.appendChild(hint);
    const uploadBtn = document.createElement("button");
    uploadBtn.type = "button";
    uploadBtn.className = "btn btn-secondary btn-sm";
    uploadBtn.textContent = data.import_kind === "shapefile" ? "Shapefile seç" : "Dosya seç";
    uploadBtn.addEventListener("click", () => {
      if (data.import_kind === "shapefile") {
        openShapefileUpload();
        return;
      }
      openDataFileUpload({ accept: data.accept || DATA_FILE_ACCEPT });
    });
    bubble.appendChild(uploadBtn);
  }

  if (data.type === "saved_sessions_list" && data.saved_sessions) {
    renderSavedSessionsList(bubble, data);
  }

  if (data.type === "session_resumed") {
    applySessionResume(data);
  }

  if (data.type === "session_saved" && data.session_save) {
    rememberSessionId(data.session_save.session_id || data.session_id);
    sessionTimeline.push("system", `Kayıtlı oturum: ${data.session_save.title}`);
  }

  if (data.type === "layer_delete_results" && data.delete) {
    const block = document.createElement("div");
    block.className = "query-meta";
    block.textContent = `Silindi: ${data.delete.item_title}`;
    bubble.appendChild(block);
  }

  if (data.type === "layer_rename_results" && data.rename) {
    const block = document.createElement("div");
    block.className = "query-meta";
    block.textContent = `${data.rename.old_title} → ${data.rename.new_title}`;
    bubble.appendChild(block);
  }

  if (data.type === "coordinate_mapping_required" && data.coordinate_mapping) {
    renderCoordinateMapping(bubble, data);
  }

  if (data.type === "column_mapping_required" && data.column_mapping) {
    renderColumnMapping(bubble, data);
  }

  if (data.type === "append_field_mapping" && data.field_mapping) {
    renderAppendFieldMapping(bubble, data);
  }

  if (data.type === "append_results" && data.append) {
    pendingFieldMapping = null;
    renderAppendResults(bubble, data);
  }

  if (data.type === "data_quality_results" && data.quality) {
    renderDataQualityResults(bubble, data);
  }

  if (data.type === "layer_summary_results" && data.summary) {
    renderLayerSummaryResults(bubble, data);
  }

  if (data.type === "field_breakdown_results" && data.breakdown) {
    renderFieldBreakdownResults(bubble, data);
  }

  if (data.type === "layer_export_results" && data.export) {
    renderLayerExportResults(bubble, data);
    if (data.map_preview) {
      openMapWindow(data);
      telemetry.log("Katman dışa aktarım haritası");
    }
  }

  if (data.type === "search_results") {
    renderSearchResults(bubble, data);
  }

  if (data.type === "datastore_list" && data.datastores) {
    renderDatastoreList(bubble, data);
  }

  if (data.type === "datastore_published_layers") {
    renderDatastorePublishedLayers(bubble, data);
  }

  if (data.type === "datastore_detail") {
    renderDatastoreDetail(bubble, data);
  }

  if (data.type === "layer_selected" || data.type === "datastore_selected") {
    renderContextSelection(bubble, data);
    if (data.dialog_context) {
      updateChatContextBar(data.dialog_context);
    }
  }

  if (data.type === "item_detail" && data.item) {
    renderItemDetail(bubble, data);
  }

  if (data.type === "query_results" && data.query) {
    renderQueryResults(bubble, data);
  }

  if (data.type === "seed_results" && data.seed) {
    renderSeedResults(bubble, data);
  }

  if (data.type === "field_update_results" && data.field_update) {
    renderFieldUpdateResults(bubble, data);
  }

  if (data.type === "poi_search_results" && data.poi_search) {
    renderPoiSearchResults(bubble, data);
    if (data.map_preview) {
      openMapWindow(data);
      telemetry.log("POI harita önizlemesi");
    }
  }

  if (data.type === "poi_lookup_results" && data.poi_lookup) {
    renderPoiLookupResults(bubble, data);
    if (data.map_preview) {
      openMapWindow(data);
      telemetry.log("POI konum vurgulandı");
    }
  }

  if (data.type === "poi_import_results" && data.poi_import) {
    renderPoiImportResults(bubble, data);
  }

  if (data.type === "osm_layer_results" && data.osm_layer) {
    renderOsmLayerResults(bubble, data);
    if (data.map_preview) {
      openMapWindow(data);
      telemetry.log("OSM katman harita önizlemesi");
    }
  }

  if (data.type === "filter_preview" && data.filter_preview) {
    renderFilterPreview(bubble, data);
    if (data.spatial_params) {
      rememberSpatialContext(data.filter_preview, data.spatial_params);
    }
  }

  if (data.type === "spatial_preview" && data.spatial_preview) {
    renderFilterPreview(bubble, data);
    if (data.spatial_params) {
      rememberSpatialContext(data.spatial_preview, data.spatial_params);
    }
  }

  if (data.type === "map_preview" && data.map_preview) {
    openMapWindow(data);
    addSystemMessage(data.message || "Harita penceresi açıldı.");
    telemetry.log("Harita penceresi açıldı");
  }

  if (data.confirmation && data.confirmation.question) {
    pendingQuestion = data.confirmation.question;
    if (data.confirmation.question.id === "publish_action") {
      renderPublishConfirmation(bubble, data.confirmation, (selectedId) => {
        handleConfirmation(selectedId);
      }).catch((err) => {
        addSystemMessage(`Yayın seçenekleri yüklenemedi: ${err.message}`, "error");
      });
    } else {
      renderQuestion(bubble, data.confirmation.question, (selectedId) => {
        handleConfirmation(selectedId);
      });
    }
  }

  if (data.type === "ready_to_publish") {
    publishSchema(data.publish_mode);
  }

  if (data.type === "cancelled") {
    addSystemMessage(data.message, "error");
    chatInputArea.classList.remove("hidden");
  }
}

async function handleQuestionAnswer(questionId, selectedIds) {
  if (isLoading || !sessionId) return;
  setLoading(true);

  const labels = selectedIds.join(", ");
  addMessage("user", `Seçim: ${labels}`);

  try {
    const data = await api(`/api/sessions/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ question_id: questionId, selected_ids: selectedIds }),
    });
    pendingQuestion = null;
    await handleAssistantResponseAsync(data);
  } catch (err) {
    addSystemMessage(`Hata: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

async function handleConfirmation(selectedId) {
  if (isLoading || !sessionId) return;
  setLoading(true);

  addMessage("user", `Seçim: ${selectedId}`);

  try {
    if (selectedId === "cancel") {
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "cancel" }),
      });
      await handleAssistantResponseAsync(data);
      return;
    }

    if (selectedId === "revise") {
      chatInputArea.classList.remove("hidden");
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "revise", revision_note: "Şemayı düzeltmek istiyorum." }),
      });
      showSchema(null);
      await handleAssistantResponseAsync(data);
      return;
    }

    if (selectedId === "arcgis" || selectedId === "postgis" || selectedId === "registered_db" || selectedId === "append") {
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "approve", publish_mode: selectedId }),
      });
      await handleAssistantResponseAsync(data);
      return;
    }
  } catch (err) {
    addSystemMessage(`Hata: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

async function publishSchema(publishMode) {
  setLoading(true);
  addSystemMessage("Katman yayınlanıyor, lütfen bekleyin...");

  try {
    const data = await api(`/api/sessions/${sessionId}/publish`, {
      method: "POST",
      body: JSON.stringify({ publish_mode: publishMode }),
    });

    updatePhase(data.phase);
    const imported = data.imported_count ? ` (${data.imported_count} kayıt aktarıldı)` : "";
    const liveSync = data.live_sync ? " Canlı DB senkronu aktif — yeni kayıtlar web'de anında görünür." : "";
    addSystemMessage(`Katman başarıyla yayınlandı!${imported}${liveSync}`, "success");

    if (data.message) {
      addSystemMessage(data.message, data.live_sync ? "success" : "info");
    }

    const urlEl = document.createElement("div");
    urlEl.className = "service-url";
    if (data.service_url) {
      urlEl.innerHTML = `Servis URL: <a href="${data.service_url}" target="_blank">${data.service_url}</a>`;
      chatMessages.appendChild(urlEl);
    } else if (data.publish_status === "pending_service" || data.publish_status === "db_only") {
      urlEl.innerHTML = "Servis URL henüz yok — veri PostGIS'te hazır. ArcGIS Pro ile referanslı yayın tamamlanmalı.";
      chatMessages.appendChild(urlEl);
    }
    scrollToBottom();
  } catch (err) {
    addSystemMessage(`Yayınlama hatası: ${err.message}`, "error");
    chatInputArea.classList.remove("hidden");
  } finally {
    setLoading(false);
  }
}

function normalizeCommandText(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/ı/g, "i")
    .replace(/ğ/g, "g")
    .replace(/ü/g, "u")
    .replace(/ö/g, "o")
    .replace(/ş/g, "s")
    .replace(/ç/g, "c");
}

function isMapCloseCommand(text) {
  const norm = normalizeCommandText(text);
  return (
    /\bharita(?:yi|yi)?\s+kapat/.test(norm) ||
    /\bharita\s+panelini\s+kapat/.test(norm) ||
    /\bkapat(?:ir)?(?:\s+misin|\s+mi)?\s*harita/.test(norm) ||
    /\bmap\s*(?:panelini\s*)?kapat/.test(norm) ||
    /\bharitayi\s+kapatir\s+misin/.test(norm)
  );
}

function isMapOpenCommand(text) {
  const norm = normalizeCommandText(text);
  return (
    /\bharita(?:yi|yi)?\s+(?:ac|goster|gosterir)/.test(norm) ||
    /\bharita\s+panelini\s+ac/.test(norm) ||
    /\bmap\s*(?:panelini\s*)?(?:ac|goster)/.test(norm)
  );
}

async function tryLocalUiCommand(text) {
  if (isMapCloseCommand(text)) {
    const splitOpen = document.body.classList.contains("split-map-active");
    closeMapSplit();
    if (window.arcgisAI?.closeMapWindows) {
      await window.arcgisAI.closeMapWindows().catch(() => {});
    }
    return {
      handled: true,
      message: splitOpen ? "Harita kapatıldı." : "Harita zaten kapalıydı.",
    };
  }

  if (isMapOpenCommand(text)) {
    if (document.body.classList.contains("split-map-active")) {
      return { handled: true, message: "Harita zaten açık." };
    }
    if (lastSpatialContext?.itemId) {
      await fetchAndOpenMap(lastSpatialContext);
      return { handled: true, message: "Harita açıldı." };
    }
    openMapSplit({ map_preview: { title: "Harita bekleniyor", layers: [] } });
    return { handled: true, message: "Harita paneli açıldı." };
  }

  return null;
}

async function presentLocalUiReply(message) {
  const bubble = addMessage("assistant", "");
  bubble.classList.add("decode-target");
  const isLive = liveDialog?.shouldResumeAfterReply?.();
  await presentAssistantMessage(bubble, message, {
    live: isLive,
    speak: speech.enabled,
    onSpeakStart: () => {
      if (isLive && liveDialog?.active && speech.enabled) setVoiceStatus("Yanıtlıyorum…");
    },
  });
}

async function sendMessage(fromVoiceText, options = {}) {
  const isPickerString = typeof fromVoiceText === "string";
  const text = (isPickerString ? fromVoiceText : messageInput.value).trim();
  const displayText =
    options.displayText || resolvePickerDisplayFromCommand(text) || text;
  if (!text || isLoading || !sessionId) return null;

  closeContextPicker();

  const localUi = await tryLocalUiCommand(text);
  if (localUi?.handled) {
    await sound.unlock().catch(() => {});
    if (typeof fromVoiceText !== "string") {
      await sound.playSend().catch(() => {});
    }
    flashCommand();
    messageInput.value = "";
    addMessage("user", displayText);
    maybeUpdateChatTitleFromUser(displayText);
    await presentLocalUiReply(localUi.message);
    syncSessionIndexEntry();
    await refreshChatSessionList();
    telemetry.log("Yerel UI komutu");
    if (liveDialog?.shouldResumeAfterReply?.() && !liveDialog.listening) {
      await liveDialog.resumeAfterAssistantReply();
    }
    return localUi;
  }

  await sound.unlock().catch(() => {});
  if (typeof fromVoiceText !== "string") {
    await sound.playSend().catch(() => {});
  }
  telemetry.recordCommand();

  flashCommand();
  setLoading(true);
  messageInput.value = "";
  addMessage("user", displayText);
  maybeUpdateChatTitleFromUser(displayText);

  const loadingBubble = addMessage("assistant", "");
  loadingBubble.classList.add("loading-dots");

  const start = performance.now();
  try {
    const data = await api(`/api/sessions/${sessionId}/message`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });

    loadingBubble.parentElement.remove();
    rememberRecentCommand(text);
    await handleAssistantResponseAsync(data, { latencyMs: performance.now() - start });
    syncSessionIndexEntry();
    await refreshChatSessionList();
    return data;
  } catch (err) {
    loadingBubble.parentElement.remove();
    addSystemMessage(`Hata: ${err.message}`, "error");
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
    if (liveDialog?.active) {
      setVoiceStatus("Hata — tekrar deneyin.");
    }
    throw err;
  } finally {
    setLoading(false);
    if (liveDialog?.shouldResumeAfterReply?.() && !liveDialog.listening) {
      await liveDialog.resumeAfterAssistantReply();
    }
  }
}

async function initSession() {
  setLoading(true);
  try {
    await speech.refreshStatus(true);
    speech.onEngineUsed = (engine, detail) => {
      if (engine === "openai") {
        telemetry.log(`TTS oynatıldı: OpenAI ${detail || "nova"}`);
      } else if (engine === "openai-error") {
        telemetry.log(`TTS hatası: ${detail}`);
      } else if (engine === "macos-say") {
        telemetry.log("TTS: macOS say (yedek)");
      } else if (engine === "web-speech") {
        telemetry.log("TTS: tarayıcı sesi (yedek)");
      }
    };

    const sttStatus = await api("/api/speech/status").catch(() => null);
    if (sttStatus?.whisper_configured) {
      telemetry.log("Whisper STT aktif");
    } else {
      telemetry.log("Whisper yok — Google STT yedek");
    }
    if (sttStatus?.tts_engine === "openai") {
      telemetry.log(`OpenAI TTS: ${sttStatus.tts_voice || "nova"}`);
    }

    let data = null;
    let skipGreeting = false;
    const savedId = localStorage.getItem("arcgis-session-id");
    if (savedId) {
      try {
        const info = await api(`/api/sessions/${savedId}`);
        sessionId = savedId;
        rememberSessionId(sessionId);
        updatePhase(info.phase);
        if (info.dialog_context) {
          updateChatContextBar(info.dialog_context);
        }
        if (renderTranscript(info.transcript)) {
          updateChatTitle(info.title);
          skipGreeting = true;
          data = { session_id: savedId, phase: info.phase };
          telemetry.log("Önceki sohbet yüklendi");
        } else {
          data = {
            session_id: savedId,
            phase: info.phase,
            message: "Önceki oturum devam ediyor.",
          };
          telemetry.log("Bellekteki oturum yenilendi");
        }
      } catch (_memErr) {
        try {
          const resumed = await api(`/api/sessions/resume/${savedId}`, { method: "POST" });
          sessionId = resumed.session_id;
          rememberSessionId(sessionId);
          updatePhase(resumed.phase);
          if (resumed.dialog_context) {
            updateChatContextBar(resumed.dialog_context);
          }
          if (renderTranscript(resumed.transcript)) {
            updateChatTitle(resumed.title);
            skipGreeting = true;
          }
          data = {
            session_id: resumed.session_id,
            phase: resumed.phase,
            message: `Oturum devam ediyor: ${resumed.title}`,
            type: "session_resumed",
            session_resume: resumed,
          };
          telemetry.log("Kayıtlı oturum yüklendi");
        } catch (_diskErr) {
          data = null;
        }
      }
    }
    if (!data) {
      data = await api("/api/sessions", { method: "POST" });
      sessionId = data.session_id;
      rememberSessionId(sessionId);
      telemetry.log("Yeni oturum başlatıldı");
    } else if (!sessionId) {
      sessionId = data.session_id;
      rememberSessionId(sessionId);
    }
    updatePhase(data.phase);
    if (data.type === "session_resumed") {
      applySessionResume(data);
      if (data.session_resume?.transcript?.length) {
        skipGreeting = true;
      }
    }
    if (!skipGreeting) {
      const bubble = addMessage("assistant", "");
      bubble.classList.add("decode-target");
      try {
        await presentAssistantMessage(bubble, data.message, { live: false, speak: speech.enabled });
      } catch (err) {
        setVoiceStatus(`TTS: ${err.message || "OpenAI bağlantı hatası"}`);
      }
    }

    if (liveDialog && localStorage.getItem("arcgis-live-dialog") === "1") {
      telemetry.log("Canlı diyalog başlatılıyor");
      await liveDialog.startDialogue();
    }

    if (sessionId) {
      syncSessionIndexEntry({ title: chatTitle?.textContent || "Yeni sohbet" });
    }
    await applyDefaultContextIfNeeded();
    await refreshChatSessionList();
  } catch (err) {
    addSystemMessage(
      `API bağlantısı kurulamadı: ${err.message}. Python backend çalışıyor mu?`,
      "error"
    );
    sound.playError().catch(() => {});
    telemetry.recordError(err.message);
  } finally {
    setLoading(false);
  }
}

function rememberRecentCommand(text) {
  try {
    const key = "arcgis-recent-cmds";
    const prev = JSON.parse(localStorage.getItem(key) || "[]");
    const next = [text, ...prev.filter((item) => item !== text)].slice(0, 8);
    localStorage.setItem(key, JSON.stringify(next));
    renderRecentCommands();
  } catch (_err) {
    /* ignore */
  }
}

function initCommandPalette() {
  commandPalette.onFreeText = (text) => {
    messageInput.value = text;
    sendMessage(text);
  };

  const presets = [
    {
      id: "shapefile-import",
      label: "Shapefile ekle",
      hint: "İçe aktarma",
      keywords: "shapefile shp zip katman koordinat",
      run: () => openShapefileUpload(),
    },
    {
      id: "saved-cmds-list",
      label: "Kayıtlı komutları göster",
      hint: "Kısayol",
      keywords: "kayitli komut hazir sik",
      run: () => sendMessage("kayıtlı komutları göster"),
    },
    {
      id: "portal-hunat",
      label: "Portalda hunat yollarını ara",
      hint: "Portal arama",
      keywords: "portal arama katman hunat",
      run: () => sendMessage("hunat yollarını portalda ara"),
    },
    {
      id: "mahalle-hunat-border",
      label: "Hunat mahalle sınırı",
      hint: "Mahalle",
      keywords: "mahalle sinir hunat harita",
      run: () => sendMessage("Hunat mahallesi sınırını haritada göster"),
    },
    {
      id: "mahalle-hunat-eczane",
      label: "Hunat eczaneleri",
      hint: "Mahalle POI",
      keywords: "mahalle eczane hunat poi",
      run: () => sendMessage("Hunat mahallesindeki eczaneleri göster"),
    },
    {
      id: "mahalle-erciyesevler-market",
      label: "Erciyesevler marketler",
      hint: "Mahalle POI",
      keywords: "mahalle market erciyesevler",
      run: () => sendMessage("Erciyesevler mahallesindeki marketleri göster"),
    },
    {
      id: "mahalle-kazimkarabekir",
      label: "Kazımkarabekir mahalle sınırı",
      hint: "Mahalle",
      keywords: "mahalle kazim karabekir sinir",
      run: () => sendMessage("Kazımkarabekir mahallesi sınırını haritada göster"),
    },
    {
      id: "spatial-long",
      label: "400m'den uzun yollar",
      hint: "Filtre analizi",
      keywords: "uzun yol filtre",
      run: () => sendMessage("400 metreden uzun yolları göster"),
    },
    {
      id: "spatial-buffer",
      label: "Melikgazi 100m tampon",
      hint: "Coğrafi analiz",
      keywords: "tampon buffer melikgazi",
      run: () => sendMessage("Melikgazi sınırına 100 metre tampon al ve kesişen yolları bul"),
    },
    {
      id: "map-show",
      label: "Sonucu haritada göster",
      hint: "Harita önizleme",
      keywords: "harita map",
      when: () => Boolean(lastSpatialContext?.itemId),
      run: () => fetchAndOpenMap(lastSpatialContext),
    },
    {
      id: "place-nav-museum",
      label: "Atatürk Evi Müzesi'ne yaklaş",
      hint: "Yer odaklanma",
      keywords: "yaklas git zoom muze ataturk harita konum",
      run: () => sendMessage("Atatürk Evi Müzesi'ne yaklaş"),
    },
    {
      id: "nearest-cafe-cincikli",
      label: "Cıncıklı Camii'ye en yakın kafe",
      hint: "En yakın POI",
      keywords: "en yakin kafe cami cincikli yakinindaki",
      run: () => sendMessage("Cıncıklı Camii'ye en yakın kafeyi göster"),
    },
    {
      id: "dialog-toggle",
      label: "Canlı diyaloğu aç/kapat",
      hint: "Sesli mod",
      keywords: "mikrofon diyalog ses",
      run: () => dialogToggleBtn?.click(),
    },
    {
      id: "theme-toggle",
      label: "Temayı değiştir (HUD / Klasik)",
      hint: "Görünüm",
      keywords: "tema arayuz klasik hud",
      run: () => cycleUiTheme(),
    },
    {
      id: "theme-hud",
      label: "HUD Intelligence teması",
      hint: "Görünüm",
      keywords: "tema hud cyber",
      run: () => setUiTheme("hud"),
    },
    {
      id: "theme-classic",
      label: "Klasik sade tema",
      hint: "Görünüm",
      keywords: "tema klasik sade minimal",
      run: () => setUiTheme("classic"),
    },
    {
      id: "split-map",
      label: "Harita panelini aç/kapat",
      hint: "Split view",
      keywords: "harita split",
      run: () => {
        if (document.body.classList.contains("split-map-active")) closeMapSplit();
        else if (lastSpatialContext) fetchAndOpenMap(lastSpatialContext);
        else openMapSplit({ map_preview: { title: "Harita", layers: [] } });
      },
    },
    {
      id: "reduce-motion",
      label: "Animasyonları azalt",
      hint: "Erişilebilirlik",
      keywords: "motion animasyon",
      run: () => toggleReduceMotion(),
    },
    {
      id: "fullscreen",
      label: "Tam ekran HUD",
      hint: "F11",
      keywords: "fullscreen tam ekran",
      run: () => toggleFullscreenHud(),
    },
    {
      id: "tts-toggle",
      label: "Sesli yanıtı aç/kapat",
      hint: "TTS",
      keywords: "ses konuş",
      run: () => ttsToggleBtn?.click(),
    },
  ];

  presets.forEach((cmd) => commandPalette.register(cmd));

  api("/api/commands/saved")
    .then((data) => {
      (data.commands || []).forEach((cmd) => {
        commandPalette.register({
          id: `saved-${cmd.id}`,
          label: cmd.label,
          hint: "Kayıtlı komut",
          keywords: `${cmd.text} ${cmd.category} ${cmd.action || ""}`,
          run: () => runSavedCommand(cmd),
        });
      });
    })
    .catch(() => {});

  try {
    const recent = JSON.parse(localStorage.getItem("arcgis-recent-cmds") || "[]");
    recent.forEach((text, i) => {
      commandPalette.register({
        id: `recent-${i}`,
        label: text.length > 52 ? `${text.slice(0, 52)}…` : text,
        hint: "Son komut",
        keywords: text,
        run: () => sendMessage(text),
      });
    });
  } catch (_err) {
    /* ignore */
  }

  commandPalette.bind();
}

async function runBootAndStart() {
  const cfg = await loadAppConfig();
  initServerSettings();
  if (cfg?.needsSetup || cfg?.isFirstRun) {
    setTimeout(() => openServerSettingsModal(), 400);
  }

  const bootOverlay = document.getElementById("bootOverlay");
  const bootLines = document.getElementById("bootLines");
  const bootProgressBar = document.getElementById("bootProgressBar");
  const bootStatus = document.getElementById("bootStatus");
  const bootStartBtn = document.getElementById("bootStartBtn");

  setScrollChat(scrollToBottom);
  telemetry.bind();
  systemHUD.bind();
  loadFullscreenHud();
  loadReduceMotion();
  loadMapSplit();
  sessionTimeline.bind();
  initCommandPalette();

  await runBootSequence((line, idx) => {
    bootLines.querySelectorAll(".boot-line").forEach((el, i) => {
      if (i < idx) el.classList.remove("active");
    });
    const el = document.createElement("div");
    el.className = "boot-line active";
    el.textContent = line;
    bootLines.appendChild(el);
  }, (progress) => {
    bootProgressBar.style.width = `${Math.round(progress * 100)}%`;
  });

  bootStatus.textContent = "HAZIR — SES İÇİN BAŞLAT";
  if (bootStartBtn) bootStartBtn.classList.add("visible");

  await new Promise((resolve) => {
    const launch = async () => {
      bootStartBtn?.removeEventListener("click", launch);
      document.removeEventListener("keydown", onEnter);
      bootStatus.textContent = "ONLINE";
      await sound.unlock().catch(() => {});
      await sound.playBoot().catch(() => {});
      bootOverlay.classList.add("hidden");
      document.body.classList.remove("boot-active");
      resolve();
    };

    function onEnter(e) {
      if (e.key === "Enter") launch();
    }

    bootStartBtn?.addEventListener("click", launch);
    document.addEventListener("keydown", onEnter);
  });

  await initSession();
  renderRecentCommands();
  refreshRegisteredDbPanel().catch(() => {});
}

sendBtn.addEventListener("click", sendMessage);

if (newChatBtn) {
  newChatBtn.addEventListener("click", startNewChat);
}

document.querySelectorAll(".starter-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    const prompt = btn.dataset.prompt || "";
    if (prompt === "l:") {
      messageInput.value = "l:";
      messageInput.dispatchEvent(new Event("input", { bubbles: true }));
      messageInput.focus();
      return;
    }
    sendMessage(prompt);
  });
});

if (excelUploadBtn && excelFileInput) {
  excelUploadBtn.addEventListener("click", () => {
    if (!isLoading) openDataFileUpload();
  });

  excelFileInput.addEventListener("change", async () => {
    const file = excelFileInput.files?.[0];
    excelFileInput.value = "";
    await handleUploadedDataFile(file);
  });
}

if (showMapBtn) {
  showMapBtn.addEventListener("click", () => {
    if (lastExcelMapPayload?.map_preview) {
      openMapWindow(lastExcelMapPayload);
      return;
    }
    fetchAndOpenMap(lastSpatialContext);
  });
}

function setVoiceStatus(text) {
  if (!voiceStatus) return;
  voiceStatus.textContent = text || "";
  voiceStatus.classList.toggle("hidden", !text);
}

if (dialogToggleBtn) {
  liveDialog = new LiveDialog(messageInput, {
    apiBase: API_BASE,
    onStatus: setVoiceStatus,
    canListen: () => !speech.speaking,
    idleTimeoutMs: 10000,
    onIdleEnd: async (msg) => {
      const bubble = addMessage("assistant", "");
      await presentAssistantMessage(bubble, msg, { live: false, speak: speech.enabled });
    },
    onAutoSend: async (text) => {
      messageInput.value = text;
      await sendMessage(text);
    },
  });
  liveDialog.bindToggle(dialogToggleBtn);
}

if (fullscreenBtn) {
  fullscreenBtn.addEventListener("click", () => toggleFullscreenHud());
}

if (splitMapBtn) {
  splitMapBtn.addEventListener("click", () => {
    if (document.body.classList.contains("split-map-active")) {
      closeMapSplit();
    } else if (lastSpatialContext?.itemId) {
      fetchAndOpenMap(lastSpatialContext);
    } else {
      openMapSplit({ map_preview: { title: "Harita bekleniyor", layers: [] } });
    }
  });
}

if (closeMapSplitBtn) {
  closeMapSplitBtn.addEventListener("click", () => closeMapSplit());
}

if (popoutMapBtn) {
  popoutMapBtn.addEventListener("click", () => popoutMapWindow(getLastMapPayload?.()));
}

if (reduceMotionBtn) {
  reduceMotionBtn.addEventListener("click", () => toggleReduceMotion());
}

if (soundToggleBtn) {
  soundToggleBtn.addEventListener("click", async () => {
    const enabled = sound.toggle();
    soundToggleBtn.classList.toggle("muted", !enabled);
    soundToggleBtn.setAttribute("aria-pressed", enabled ? "true" : "false");
    soundToggleBtn.title = enabled ? "Ses efektleri" : "Ses efektleri kapalı";
    if (enabled) {
      await sound.unlock().catch(() => {});
      await sound.test().catch(() => {});
    }
  });
}

if (ttsToggleBtn) {
  ttsToggleBtn.classList.toggle("muted", !speech.enabled);
  ttsToggleBtn.classList.toggle("active", speech.enabled);
  ttsToggleBtn.addEventListener("click", () => {
    const enabled = speech.toggle();
    ttsToggleBtn.classList.toggle("muted", !enabled);
    ttsToggleBtn.classList.toggle("active", enabled);
    if (enabled) {
      speech.speak("Sesli yanıt aktif. OpenAI neural ses kullanılıyor.").catch((err) => {
        setVoiceStatus(`TTS: ${err.message || "hata"}`);
      });
    } else {
      speech.stop();
    }
  });
}

messageInput.addEventListener("input", () => {
  const value = messageInput.value;
  const prefixParsed = parsePickerInput(value);
  if (prefixParsed && /^[ld]:/i.test(value)) {
    if (contextPickerState.open && contextPickerState.kind === prefixParsed.kind) {
      contextPickerState.query = prefixParsed.query;
      if (contextPickerTimer) clearTimeout(contextPickerTimer);
      contextPickerTimer = setTimeout(() => {
        refreshContextPicker().catch((err) => {
          contextPickerHeader.textContent = `Liste alınamadı: ${err.message}`;
        });
      }, 120);
      return;
    }
    openContextPicker(prefixParsed.kind, prefixParsed.query);
    return;
  }

  const mentionParsed = parseAtMentionInput(value);
  if (mentionParsed) {
    if (contextPickerState.open && contextPickerState.kind === "mention") {
      contextPickerState.query = mentionParsed.query;
      if (contextPickerTimer) clearTimeout(contextPickerTimer);
      contextPickerTimer = setTimeout(() => {
        refreshContextPicker().catch((err) => {
          contextPickerHeader.textContent = `Liste alınamadı: ${err.message}`;
        });
      }, 120);
      return;
    }
    openContextPicker("mention", mentionParsed.query);
    return;
  }

  closeContextPicker();
});

messageInput.addEventListener("keydown", (e) => {
  if (handleContextPickerKeydown(e)) {
    return;
  }
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});

runBootAndStart();
