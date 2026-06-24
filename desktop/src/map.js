const STYLES = {
  reference: {
    color: "#a16207",
    weight: 2,
    fillColor: "#d97706",
    fillOpacity: 0.18,
    dashArray: "6 4",
  },
  results: {
    color: "#163d6b",
    weight: 2,
    opacity: 0.95,
    fillColor: "#2a6aab",
    fillOpacity: 0.32,
  },
};

const LEGEND_COLORS = {
  reference: "#a16207",
  results: "#163d6b",
};

const CLUSTER_MIN_POINTS = 15;
const MAHALLE_REF_KEY = "arcgis-map-mahalle-ref";

let mapInstance = null;
let managedLayers = [];
let measureControl = null;
let apiBase = "http://127.0.0.1:8765";
let mahalleReferenceEntry = null;
let mahalleReferenceData = null;
let mahalleFocusGroup = null;
let mahalleControlsBound = false;
let pendingMahalleHint = null;

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function popupContent(props) {
  if (!props || typeof props !== "object") {
    return "Kayıt";
  }

  const skipKeys = new Set(["label", "_theme_color"]);
  const rows = Object.entries(props)
    .filter(([key, value]) => !skipKeys.has(key) && value !== null && value !== undefined && String(value).trim() !== "")
    .map(([key, value]) => `<strong>${escapeHtml(key)}:</strong> ${escapeHtml(value)}`);

  return rows.length ? rows.join("<br>") : "Kayıt";
}

function isPointGeoJSON(geojson) {
  const features = geojson?.features || [];
  if (!features.length) {
    return false;
  }
  return features.every((feature) => {
    const type = feature.geometry?.type;
    return type === "Point" || type === "MultiPoint";
  });
}

function isClusterGroup(group) {
  return Boolean(group && typeof group.getChildCount === "function");
}

function pointStyle(style) {
  return {
    radius: 7,
    ...style,
    fillOpacity: 0.85,
  };
}

function bindFeaturePopup(feature, layer) {
  if (feature.properties) {
    layer.bindPopup(popupContent(feature.properties));
  }
}

function renderLegend(layers) {
  const legend = document.getElementById("mapLegend");
  const items = [];

  layers.forEach((layer) => {
    if (layer.thematic?.mode === "gradient" && layer.thematic.legend?.length >= 2) {
      const low = layer.thematic.legend[0];
      const high = layer.thematic.legend[layer.thematic.legend.length - 1];
      items.push(`
        <div class="legend-item legend-gradient">
          <span class="legend-gradient-bar" style="background:linear-gradient(90deg, ${low.color}, ${high.color})"></span>
          <span class="legend-gradient-labels">
            <em>${escapeHtml(low.value)}</em>
            <strong>${escapeHtml(layer.thematic.field || "")}</strong>
            <em>${escapeHtml(high.value)}</em>
          </span>
        </div>
      `);
      return;
    }

    if (layer.thematic?.legend?.length) {
      layer.thematic.legend.forEach((entry) => {
        const countLabel = entry.count != null ? ` <em>(${entry.count})</em>` : "";
        items.push(`
          <div class="legend-item">
            <span class="legend-swatch" style="background:${entry.color}"></span>
            <span>${escapeHtml(entry.value)}${countLabel}</span>
          </div>
        `);
      });
      return;
    }

    items.push(`
      <div class="legend-item">
        <span class="legend-swatch" style="background:${LEGEND_COLORS[layer.style] || "#3b82f6"}"></span>
        <span>${escapeHtml(layer.name)}${layer.cluster ? " (küme)" : ""}</span>
      </div>
    `);
  });

  legend.innerHTML = items.join("");
}

function featureThematicStyle(feature, fallbackStyle) {
  const color = feature?.properties?._theme_color || fallbackStyle.color || "#3b82f6";
  const geomType = feature?.geometry?.type;
  const isPolygon = geomType === "Polygon" || geomType === "MultiPolygon";
  const isPoint = geomType === "Point" || geomType === "MultiPoint";

  if (isPoint) {
    return {
      radius: 7,
      color,
      weight: 2,
      opacity: 0.95,
      fillColor: color,
      fillOpacity: 0.85,
    };
  }

  return {
    color,
    weight: 2,
    opacity: 0.9,
    fillColor: color,
    fillOpacity: isPolygon ? 0.42 : 0.2,
  };
}

function scaleStyleOpacity(style, opacity) {
  const factor = Math.max(0, Math.min(1, opacity));
  return {
    ...style,
    opacity: (style.opacity ?? 0.95) * factor,
    fillOpacity: (style.fillOpacity ?? 0.32) * factor,
  };
}

function applyLayerOpacity(entry, opacity) {
  entry.opacity = opacity;
  const group = entry.group;
  if (!group) return;

  if (isClusterGroup(group)) {
    const pane = group._map?.getPane("markerPane");
    if (pane) {
      pane.style.opacity = String(opacity);
    }
    return;
  }

  if (!group.eachLayer) return;

  group.eachLayer((layer) => {
    if (layer.feature?.geometry) {
      const geomType = layer.feature.geometry.type;
      const isPoint = geomType === "Point" || geomType === "MultiPoint";
      const base = entry.thematic
        ? featureThematicStyle(layer.feature, entry.baseStyle)
        : isPoint
          ? pointStyle(entry.baseStyle)
          : entry.baseStyle;
      const next = scaleStyleOpacity(base, opacity);
      if (layer.setStyle) {
        layer.setStyle(next);
      }
      return;
    }
    if (layer.setStyle && layer.options) {
      layer.setStyle(scaleStyleOpacity(layer.options, opacity));
    }
  });
}

function setLayerVisibility(entry, visible) {
  entry.visible = visible;
  if (!mapInstance || !entry.group) return;
  if (visible) {
    if (!mapInstance.hasLayer(entry.group)) {
      entry.group.addTo(mapInstance);
    }
    applyLayerOpacity(entry, entry.opacity);
  } else {
    mapInstance.removeLayer(entry.group);
  }
}

function renderLayerPanel() {
  const panel = document.getElementById("mapLayerPanel");
  const list = document.getElementById("mapLayerList");
  if (!panel || !list) return;

  if (!managedLayers.length) {
    list.innerHTML = "";
    updateLayerPanelVisibility();
    return;
  }

  updateLayerPanelVisibility();
  list.innerHTML = managedLayers
    .map((entry) => {
      const swatch = LEGEND_COLORS[entry.styleKey] || entry.baseStyle?.color || "#3b82f6";
      const opacityControl = entry.isCluster
        ? ""
        : `<label class="map-layer-opacity">
            <span class="map-layer-opacity-label">Opaklık</span>
            <input type="range" min="0" max="100" value="${Math.round(entry.opacity * 100)}"
              data-layer-id="${entry.id}" aria-label="${escapeHtml(entry.name)} opaklığı" />
          </label>`;
      return `
        <li class="map-layer-item" data-layer-id="${entry.id}">
          <label class="map-layer-toggle">
            <input type="checkbox" data-layer-id="${entry.id}" ${entry.visible ? "checked" : ""} />
            <span class="map-layer-swatch" style="background:${swatch}"></span>
            <span class="map-layer-name">${escapeHtml(entry.name)}</span>
          </label>
          ${opacityControl}
        </li>
      `;
    })
    .join("");

  list.querySelectorAll('input[type="checkbox"][data-layer-id]').forEach((input) => {
    input.addEventListener("change", () => {
      const entry = managedLayers.find((item) => item.id === input.dataset.layerId);
      if (entry) setLayerVisibility(entry, input.checked);
    });
  });

  list.querySelectorAll('input[type="range"][data-layer-id]').forEach((input) => {
    input.addEventListener("input", () => {
      const entry = managedLayers.find((item) => item.id === input.dataset.layerId);
      if (entry) applyLayerOpacity(entry, Number(input.value) / 100);
    });
  });
}

function clearManagedLayers() {
  managedLayers.forEach((entry) => {
    if (entry.group && mapInstance?.hasLayer(entry.group)) {
      mapInstance.removeLayer(entry.group);
    }
  });
  managedLayers = [];
  renderLayerPanel();
}

function normalizeMahalleKey(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/ı/g, "i")
    .replace(/ğ/g, "g")
    .replace(/ü/g, "u")
    .replace(/ö/g, "o")
    .replace(/ş/g, "s")
    .replace(/ç/g, "c")
    .replace(/[^a-z0-9]+/g, "");
}

function loadMahalleRefPreference() {
  const stored = localStorage.getItem(MAHALLE_REF_KEY);
  if (stored === null) return true;
  return stored === "1";
}

function saveMahalleRefPreference(enabled) {
  localStorage.setItem(MAHALLE_REF_KEY, enabled ? "1" : "0");
}

async function fetchMahalleReferenceData() {
  const res = await fetch(`${apiBase}/api/mahalleler/reference-layer`);
  if (!res.ok) {
    throw new Error("Mahalle katmanı alınamadı");
  }
  return res.json();
}

function populateMahalleSelect(names, selected) {
  const select = document.getElementById("mahalleFocusSelect");
  if (!select) return;
  select.innerHTML = '<option value="">Mahalle vurgula…</option>';
  (names || []).forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    if (selected && name === selected) {
      option.selected = true;
    }
    select.appendChild(option);
  });
  select.hidden = !(names || []).length;
}

function findMahalleFeature(name) {
  const features = mahalleReferenceData?.layer?.geojson?.features || [];
  const key = normalizeMahalleKey(name);
  return features.find((feature) => {
    const props = feature.properties || {};
    const candidates = [props.mahalle, props.name, props.label];
    return candidates.some((candidate) => normalizeMahalleKey(candidate) === key);
  });
}

function clearMahalleFocus() {
  if (mahalleFocusGroup && mapInstance) {
    mapInstance.removeLayer(mahalleFocusGroup);
    mahalleFocusGroup = null;
  }
}

function focusMahalle(name) {
  if (!name || !mapInstance) return;
  clearMahalleFocus();
  const feature = findMahalleFeature(name);
  if (!feature) return;

  mahalleFocusGroup = L.geoJSON(feature, {
    style: {
      color: "#b45309",
      weight: 3,
      fillColor: "#f59e0b",
      fillOpacity: 0.14,
      dashArray: "5 4",
    },
  }).addTo(mapInstance);

  try {
    const bounds = mahalleFocusGroup.getBounds();
    if (bounds.isValid()) {
      mapInstance.fitBounds(bounds, { padding: [48, 48], maxZoom: 16 });
    }
  } catch (_err) {
    /* boş geometri */
  }
}

function updateLayerPanelVisibility() {
  const panel = document.getElementById("mapLayerPanel");
  if (!panel) return;
  const showReference = Boolean(document.getElementById("mapReferenceControls"));
  panel.hidden = !managedLayers.length && !showReference;
}

async function setMahalleReferenceVisible(visible) {
  const toggle = document.getElementById("mahalleRefToggle");
  if (toggle) toggle.checked = visible;
  saveMahalleRefPreference(visible);

  if (!visible) {
    if (mahalleReferenceEntry?.group && mapInstance?.hasLayer(mahalleReferenceEntry.group)) {
      mapInstance.removeLayer(mahalleReferenceEntry.group);
    }
    clearMahalleFocus();
    updateLayerPanelVisibility();
    return;
  }

  try {
    if (!mahalleReferenceData) {
      mahalleReferenceData = await fetchMahalleReferenceData();
      populateMahalleSelect(mahalleReferenceData.mahalleler || [], pendingMahalleHint);
    }

    if (!mahalleReferenceEntry && mahalleReferenceData?.layer) {
      const style = STYLES.reference;
      const { group } = addGeoJsonLayer(mahalleReferenceData.layer, style);
      if (typeof group.bringToBack === "function") {
        group.bringToBack();
      }
      mahalleReferenceEntry = {
        id: "melikgazi_mahalleler",
        name: mahalleReferenceData.layer.name,
        group,
      };
    } else if (mahalleReferenceEntry?.group && !mapInstance.hasLayer(mahalleReferenceEntry.group)) {
      mahalleReferenceEntry.group.addTo(mapInstance);
      if (typeof mahalleReferenceEntry.group.bringToBack === "function") {
        mahalleReferenceEntry.group.bringToBack();
      }
    }

    if (pendingMahalleHint) {
      const select = document.getElementById("mahalleFocusSelect");
      if (select) select.value = pendingMahalleHint;
      focusMahalle(pendingMahalleHint);
    }
    updateLayerPanelVisibility();
  } catch (err) {
    console.warn("[map] mahalle reference", err);
    if (toggle) toggle.checked = false;
    saveMahalleRefPreference(false);
  }
}

function bindMahalleReferenceControls() {
  if (mahalleControlsBound) return;
  mahalleControlsBound = true;

  const toggle = document.getElementById("mahalleRefToggle");
  const select = document.getElementById("mahalleFocusSelect");
  toggle?.addEventListener("change", () => {
    setMahalleReferenceVisible(toggle.checked);
  });
  select?.addEventListener("change", () => {
    if (select.value) {
      focusMahalle(select.value);
    } else {
      clearMahalleFocus();
    }
  });
}

function detectMahalleHint(data) {
  if (data?.mahalle_hint) return data.mahalle_hint;
  const ref = data?.analysis?.reference;
  if (ref?.type === "mahalle" && ref.mahalle) return ref.mahalle;
  for (const layer of data?.layers || []) {
    if (layer.id === "mahalle_boundary") {
      return String(layer.name || "").replace(/\s+Mahallesi$/i, "").trim() || null;
    }
  }
  return null;
}

function applyMahalleContext(data) {
  bindMahalleReferenceControls();
  pendingMahalleHint = detectMahalleHint(data);
  const preferOn = loadMahalleRefPreference() || Boolean(pendingMahalleHint);
  const toggle = document.getElementById("mahalleRefToggle");
  if (toggle) toggle.checked = preferOn;
  if (preferOn) {
    if (pendingMahalleHint) saveMahalleRefPreference(true);
    setMahalleReferenceVisible(true);
  } else {
    updateLayerPanelVisibility();
  }
}

function registerManagedLayer(layerDef, group, style, { isCluster = false } = {}) {
  const entry = {
    id: layerDef.id || `layer-${managedLayers.length + 1}`,
    name: layerDef.name || `Katman ${managedLayers.length + 1}`,
    group,
    visible: true,
    opacity: 1,
    styleKey: layerDef.style || "results",
    baseStyle: { ...style },
    thematic: layerDef.thematic,
    isCluster,
  };
  managedLayers.push(entry);
  return entry;
}

function addGeoJsonLayer(layerDef, style) {
  const geojson = layerDef.geojson;
  const thematic = layerDef.thematic;
  const useCluster =
    !thematic &&
    Boolean(layerDef.cluster) &&
    typeof L.markerClusterGroup === "function" &&
    isPointGeoJSON(geojson) &&
    (geojson.features?.length || 0) >= CLUSTER_MIN_POINTS;

  if (useCluster) {
    const cluster = L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 50,
      spiderfyOnMaxZoom: true,
    });

    L.geoJSON(geojson, {
      pointToLayer: (feature, latlng) => {
        const marker = L.circleMarker(
          latlng,
          thematic ? featureThematicStyle(feature, style) : pointStyle(style)
        );
        bindFeaturePopup(feature, marker);
        return marker;
      },
    }).eachLayer((layer) => cluster.addLayer(layer));

    cluster.addTo(mapInstance);
    return { group: cluster, isCluster: true };
  }

  const group = L.geoJSON(geojson, {
    style: (feature) => {
      if (thematic) {
        return featureThematicStyle(feature, style);
      }
      const geomType = feature.geometry?.type;
      const isPolygon = geomType === "Polygon" || geomType === "MultiPolygon";
      if (!isPolygon) {
        return style;
      }
      return {
        ...style,
        fillColor: style.fillColor || style.color,
        fillOpacity: style.fillOpacity ?? 0.28,
      };
    },
    pointToLayer: (feature, latlng) => {
      const marker = L.circleMarker(
        latlng,
        thematic ? featureThematicStyle(feature, style) : pointStyle(style)
      );
      bindFeaturePopup(feature, marker);
      return marker;
    },
    onEachFeature: (feature, layer) => {
      if (feature.geometry?.type !== "Point" && feature.geometry?.type !== "MultiPoint") {
        bindFeaturePopup(feature, layer);
      }
    },
  }).addTo(mapInstance);

  return { group, isCluster: false };
}

function renderMap(payload) {
  if (payload?.apiBase) {
    apiBase = String(payload.apiBase).replace(/\/$/, "");
  }
  const title = payload.title || payload.map_preview?.title || "Harita Önizleme";
  const data = payload.map_preview || payload;
  const layers = data.layers || [];

  document.getElementById("mapTitle").textContent = title;
  document.getElementById("mapSubtitle").textContent = [
    data.analysis?.label,
    `${data.matched_count ?? 0} kayıt`,
    data.map_feature_count < data.matched_count
      ? `haritada ${data.map_feature_count} gösteriliyor`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  renderLegend(layers);

  if (mapInstance) {
    clearManagedLayers();
  } else {
    mapInstance = L.map("map", { zoomControl: true });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    }).addTo(mapInstance);
    if (typeof L.control.measure === "function" && !measureControl) {
      measureControl = L.control
        .measure({
          position: "topright",
          primaryLengthUnit: "meters",
          secondaryLengthUnit: "kilometers",
          primaryAreaUnit: "sqmeters",
          secondaryAreaUnit: "hectares",
          activeColor: "#163d6b",
          completedColor: "#a16207",
        })
        .addTo(mapInstance);
    }
  }

  const bounds = [];

  layers.forEach((layerDef) => {
    const style = STYLES[layerDef.style] || STYLES.results;
    const { group, isCluster } = addGeoJsonLayer(layerDef, style);
    registerManagedLayer(layerDef, group, style, { isCluster });
    try {
      const layerBounds = group.getBounds();
      if (layerBounds.isValid()) {
        bounds.push(layerBounds);
      }
    } catch (_err) {
      /* boş katman */
    }
  });

  renderLayerPanel();

  const focus = data.focus;
  if (
    focus &&
    Number.isFinite(focus.lat) &&
    Number.isFinite(focus.lon)
  ) {
    mapInstance.setView([focus.lat, focus.lon], focus.zoom ?? 17);
  } else if (bounds.length) {
    const combined = bounds.reduce((acc, b) => acc.extend(b));
    const singlePoint =
      bounds.length === 1 &&
      layers.length === 1 &&
      (layers[0].geojson?.features?.length || 0) === 1 &&
      isPointGeoJSON(layers[0].geojson);
    mapInstance.fitBounds(combined, {
      padding: [40, 40],
      maxZoom: singlePoint ? 18 : 17,
    });
  } else {
    mapInstance.setView([38.72, 35.48], 12);
  }

  applyMahalleContext(data);
}

if (window.mapApp) {
  window.mapApp.onData(renderMap);
}

window.addEventListener("message", (event) => {
  if (event.data?.type === "map-config" && event.data.apiBase) {
    apiBase = event.data.apiBase;
  }
  if (event.data?.type === "map-data" && event.data.payload) {
    renderMap(event.data.payload);
  }
});
