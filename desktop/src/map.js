const STYLES = {
  reference: {
    color: "#f59e0b",
    weight: 2,
    fillColor: "#f59e0b",
    fillOpacity: 0.15,
    dashArray: "6 4",
  },
  results: {
    color: "#3b82f6",
    weight: 2,
    opacity: 0.95,
    fillColor: "#3b82f6",
    fillOpacity: 0.28,
  },
};

const LEGEND_COLORS = {
  reference: "#f59e0b",
  results: "#3b82f6",
};

const CLUSTER_MIN_POINTS = 15;

let mapInstance = null;
let layerGroups = [];
let measureControl = null;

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

  const skipKeys = new Set(["label"]);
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
  legend.innerHTML = layers
    .map(
      (layer) => `
      <div class="legend-item">
        <span class="legend-swatch" style="background:${LEGEND_COLORS[layer.style] || "#3b82f6"}"></span>
        <span>${layer.name}${layer.cluster ? " (küme)" : ""}</span>
      </div>
    `
    )
    .join("");
}

function addGeoJsonLayer(layerDef, style) {
  const geojson = layerDef.geojson;
  const useCluster =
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
        const marker = L.circleMarker(latlng, pointStyle(style));
        bindFeaturePopup(feature, marker);
        return marker;
      },
    }).eachLayer((layer) => cluster.addLayer(layer));

    cluster.addTo(mapInstance);
    return cluster;
  }

  const group = L.geoJSON(geojson, {
    style: (feature) => {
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
      const marker = L.circleMarker(latlng, pointStyle(style));
      bindFeaturePopup(feature, marker);
      return marker;
    },
    onEachFeature: (feature, layer) => {
      if (feature.geometry?.type !== "Point" && feature.geometry?.type !== "MultiPoint") {
        bindFeaturePopup(feature, layer);
      }
    },
  }).addTo(mapInstance);

  return group;
}

function renderMap(payload) {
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
    layerGroups.forEach((group) => group.remove());
    layerGroups = [];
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
          activeColor: "#3b82f6",
          completedColor: "#f59e0b",
        })
        .addTo(mapInstance);
    }
  }

  const bounds = [];

  layers.forEach((layerDef) => {
    const style = STYLES[layerDef.style] || STYLES.results;
    const group = addGeoJsonLayer(layerDef, style);
    layerGroups.push(group);
    try {
      const layerBounds = group.getBounds();
      if (layerBounds.isValid()) {
        bounds.push(layerBounds);
      }
    } catch (_err) {
      /* boş katman */
    }
  });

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
}

if (window.mapApp) {
  window.mapApp.onData(renderMap);
}

window.addEventListener("message", (event) => {
  if (event.data?.type === "map-data" && event.data.payload) {
    renderMap(event.data.payload);
  }
});
