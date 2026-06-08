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
    weight: 4,
    opacity: 0.9,
  },
};

const LEGEND_COLORS = {
  reference: "#f59e0b",
  results: "#3b82f6",
};

let mapInstance = null;
let layerGroups = [];

function popupContent(props) {
  const rows = [];
  if (props.ad) rows.push(`<strong>${props.ad}</strong>`);
  if (props.yol_tipi) rows.push(`Tip: ${props.yol_tipi}`);
  if (props.uzunluk_m != null) rows.push(`Uzunluk: ${props.uzunluk_m} m`);
  if (props.mesafe_m != null) rows.push(`Mesafe: ${props.mesafe_m} m`);
  if (props.label) rows.push(props.label);
  return rows.join("<br>") || "Kayıt";
}

function renderLegend(layers) {
  const legend = document.getElementById("mapLegend");
  legend.innerHTML = layers
    .map(
      (layer) => `
      <div class="legend-item">
        <span class="legend-swatch" style="background:${LEGEND_COLORS[layer.style] || "#3b82f6"}"></span>
        <span>${layer.name}</span>
      </div>
    `
    )
    .join("");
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
  }

  const bounds = [];

  layers.forEach((layerDef) => {
    const style = STYLES[layerDef.style] || STYLES.results;
    const group = L.geoJSON(layerDef.geojson, {
      style: () => style,
      pointToLayer: (_feature, latlng) =>
        L.circleMarker(latlng, {
          radius: 7,
          ...style,
          fillOpacity: 0.85,
        }),
      onEachFeature: (feature, layer) => {
        if (feature.properties) {
          layer.bindPopup(popupContent(feature.properties));
        }
      },
    }).addTo(mapInstance);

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

  if (bounds.length) {
    const combined = bounds.reduce((acc, b) => acc.extend(b));
    mapInstance.fitBounds(combined, { padding: [40, 40], maxZoom: 17 });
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
