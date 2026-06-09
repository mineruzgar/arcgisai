const API_BASE = window.arcgisAI?.apiBaseUrl || "http://127.0.0.1:8765";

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

const { sound, speech, telemetry, systemHUD, commandPalette, particleField, sessionTimeline, flashCommand, toggleFullscreenHud, loadFullscreenHud, toggleReduceMotion, loadReduceMotion, loadUiTheme, cycleUiTheme, getCurrentUiTheme, setUiTheme, openMapSplit, closeMapSplit, loadMapSplit, getLastMapPayload, typewriter, decodeTypewriter, presentAssistantMessage, LiveDialog, runBootSequence, setScrollChat, sleep } =
  window.HUD;

let sessionId = null;
let isLoading = false;
let pendingQuestion = null;
let lastFilterPreview = null;
let lastSpatialContext = null;
let lastExcelMapPayload = null;

const PHASE_LABELS = {
  chatting: "SOHBET MODU",
  schema_review: "ŞEMA ANALİZİ",
  publishing: "YAYINLANIYOR",
  done: "TAMAMLANDI",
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

async function uploadExcelFile(file) {
  if (!sessionId) {
    throw new Error("Oturum henüz hazır değil.");
  }
  const form = new FormData();
  form.append("file", file);
  return api(`/api/sessions/${sessionId}/excel`, {
    method: "POST",
    body: form,
  });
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

function scrollToBottom() {
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addMessage(role, text, extraClass = "") {
  const wrapper = document.createElement("div");
  wrapper.className = `message ${role} ${extraClass}`;

  const label = document.createElement("div");
  label.className = "message-label";
  label.textContent = role === "user" ? "OPERATÖR" : "SİSTEM";

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = text;

  wrapper.appendChild(label);
  wrapper.appendChild(bubble);
  chatMessages.appendChild(wrapper);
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
  schemaPanelTitle.textContent = "Excel Katman Önizleme";

  const fieldLabels = {};
  (schema?.fields || []).forEach((field) => {
    fieldLabels[field.name] = field.alias || field.name;
  });

  filterPreviewStats.innerHTML = [
    `<strong>${excelPreview.filename}</strong>`,
    `Koordinat: ${excelPreview.lat_column} / ${excelPreview.lon_column}`,
    `${excelPreview.imported_count} / ${excelPreview.row_count} kayıt içe aktarıldı`,
    excelPreview.skipped_count ? `${excelPreview.skipped_count} satır atlandı` : null,
    schema?.service_name ? `Servis: ${schema.service_name}` : null,
  ]
    .filter(Boolean)
    .join("<br>");

  const rows = excelPreview.preview_rows || [];
  const columns = ["_lat", "_lon", ...Object.keys(fieldLabels)];
  const thead = filterPreviewPanel.querySelector("thead tr");
  if (thead) {
    thead.innerHTML = columns
      .map((col) => {
        if (col === "_lat") return "<th>ENLEM</th>";
        if (col === "_lon") return "<th>BOYLAM</th>";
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
  mapBtn.innerHTML = '<span class="btn-text">HARİTADA GÖSTER</span>';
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
    if (item.url) {
      const link = document.createElement("a");
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = item.title;
      title.appendChild(link);
    } else {
      title.textContent = item.title;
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
}

function handleAssistantResponse(data) {
  return handleAssistantResponseAsync(data);
}

async function handleAssistantResponseAsync(data, options = {}) {
  updatePhase(data.phase);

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

  if (data.type === "excel_preview" && data.excel_preview) {
    renderExcelPreview(bubble, data);
  }

  if (data.type === "search_results") {
    renderSearchResults(bubble, data);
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
    renderQuestion(bubble, data.confirmation.question, (selectedId) => {
      handleConfirmation(selectedId);
    });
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

    if (selectedId === "arcgis" || selectedId === "postgis") {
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
    addSystemMessage(`Katman başarıyla yayınlandı!${imported}`, "success");

    const urlEl = document.createElement("div");
    urlEl.className = "service-url";
    urlEl.innerHTML = `Servis URL: <a href="${data.service_url}" target="_blank">${data.service_url}</a>`;
    chatMessages.appendChild(urlEl);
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

async function sendMessage(fromVoiceText) {
  const text = (typeof fromVoiceText === "string" ? fromVoiceText : messageInput.value).trim();
  if (!text || isLoading || !sessionId) return null;

  const localUi = await tryLocalUiCommand(text);
  if (localUi?.handled) {
    await sound.unlock().catch(() => {});
    if (typeof fromVoiceText !== "string") {
      await sound.playSend().catch(() => {});
    }
    flashCommand();
    sessionTimeline.push("user", timelineLabel(text));
    messageInput.value = "";
    addMessage("user", text);
    await presentLocalUiReply(localUi.message);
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
  sessionTimeline.push("user", timelineLabel(text));
  messageInput.value = "";
  addMessage("user", text);

  const loadingBubble = addMessage("assistant", "Sistem yanıt veriyor");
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

let liveDialog = null;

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

    const data = await api("/api/sessions", { method: "POST" });
    sessionId = data.session_id;
    updatePhase(data.phase);
    const bubble = addMessage("assistant", "");
    bubble.classList.add("decode-target");
    try {
      await presentAssistantMessage(bubble, data.message, { live: false, speak: speech.enabled });
    } catch (err) {
      setVoiceStatus(`TTS: ${err.message || "OpenAI bağlantı hatası"}`);
    }
    telemetry.log("Oturum başlatıldı");
    sessionTimeline.push("system", "Oturum başladı");

    if (liveDialog && localStorage.getItem("arcgis-live-dialog") === "1") {
      telemetry.log("Canlı diyalog başlatılıyor");
      await liveDialog.startDialogue();
    }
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
    const next = [text, ...prev.filter((item) => item !== text)].slice(0, 5);
    localStorage.setItem(key, JSON.stringify(next));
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
      id: "portal-hunat",
      label: "Portalda hunat yollarını ara",
      hint: "Portal arama",
      keywords: "portal arama katman hunat",
      run: () => sendMessage("hunat yollarını portalda ara"),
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
}

sendBtn.addEventListener("click", sendMessage);

if (excelUploadBtn && excelFileInput) {
  excelUploadBtn.addEventListener("click", () => {
    if (!isLoading) excelFileInput.click();
  });

  excelFileInput.addEventListener("change", async () => {
    const file = excelFileInput.files?.[0];
    excelFileInput.value = "";
    if (!file || isLoading) return;

    setLoading(true);
    addMessage("user", `Excel yüklendi: ${file.name}`);
    sessionTimeline.push("user", `Excel: ${file.name}`);

    try {
      const data = await uploadExcelFile(file);
      await handleAssistantResponseAsync(data);
    } catch (err) {
      addSystemMessage(`Excel hatası: ${err.message}`, "error");
      sound.playError().catch(() => {});
      telemetry.recordError(err.message);
    } finally {
      setLoading(false);
    }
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
    soundToggleBtn.textContent = enabled ? "🔊" : "🔇";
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

messageInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});

runBootAndStart();
