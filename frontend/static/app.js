/* KuraklıkGözü – istemci tarafı */
"use strict";

const MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
  "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
// VCI sınıfları (backend/config.py VCI_CLASSES ile aynı)
const CLASSES = [
  { key: "saglikli", label: "Sağlıklı (VCI ≥ 50)", color: "#1a9850", min: 50 },
  { key: "hafif", label: "Hafif stres (35–50)", color: "#fddb6d", min: 35 },
  { key: "orta", label: "Orta kuraklık (20–35)", color: "#ef8a62", min: 20 },
  { key: "siddetli", label: "Şiddetli kuraklık (< 20)", color: "#b2182b", min: -1 },
];
const NO_DATA = { key: "veri_yok", label: "Veri yok", color: "#9e9e9e" };
const NDVI_RAMP = ["#a50026", "#d73027", "#f46d43", "#fdae61", "#fee08b",
  "#d9ef8b", "#a6d96a", "#66bd63", "#1a9850", "#006837"];
const CHANGE_RAMP = ["#b2182b", "#ef8a62", "#fddbc7", "#f7f7f7", "#d9f0d3", "#7fbf7b", "#1b7837"];
const DROUGHT_RAMP = ["#1a9850", "#a6d96a", "#fddb6d", "#ef8a62", "#b2182b"];
const DROUGHT_MAX = 60; // il haritasında %60 ve üstü en koyu kırmızı

const $ = (id) => document.getElementById(id);
const state = { status: null, regions: [], region: "tr", year: null, month: null, layer: "vci",
  mapData: null, playing: false, point: null, cells: [], grids: {}, ts: {}, dh: {} };
const charts = {};

// ---------------------------------------------------------------- yardımcılar
// Statik yayında (GitHub Pages) veriler önceden üretilmiş JSON dosyalarıdır; yerel Flask sunucusu
// aynı adresleri sunar. Yollar göreli: site bir alt klasörde de çalışır.
const STATIC = !!window.KG_STATIC;
const pad2 = (n) => String(n).padStart(2, "0");
const monthKey = (y, m) => `${y}-${pad2(m)}`;
const URLS = {
  status: () => "api/status.json",
  regions: () => "api/regions.json",
  places: () => "api/places.json",
  provinces: () => "api/provinces.geojson",
  cells: () => "api/cells.json",
  grid: (key) => `api/grid/${key}.json`,
  timeseries: (r) => `api/timeseries/${r}.json`,
  droughtHistory: (r) => `api/drought-history/${r}.json`,
  cell: (id) => `api/cell/${id}.json`,
  alerts: () => "api/alerts.json",
  subscriptions: () => "api/subscriptions",
};

async function api(path, opts) {
  const res = await fetch(path, opts);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `Veri alınamadı (${res.status})`);
  return body;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function hexToRgb(h) { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function ramp(colors, t) {
  t = Math.max(0, Math.min(1, t));
  const x = t * (colors.length - 1), i = Math.min(Math.floor(x), colors.length - 2), f = x - i;
  const a = hexToRgb(colors[i]), b = hexToRgb(colors[i + 1]);
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
}
const fmt = (v, d = 2) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));
const regionObj = (id = state.region) => state.regions.find((r) => r.id === id);
const isCountry = () => regionObj().kind === "ulke";
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const classify = (v) => (v === null || v === undefined ? NO_DATA : CLASSES.find((c) => v >= c.min));
const provinceName = (id) => (regionObj(id) || {}).name || "";

function cellColor(p) {
  if (state.layer === "ndvi") return p.ndvi === null ? NO_DATA.color : ramp(NDVI_RAMP, p.ndvi / 0.8);
  if (state.layer === "change") return p.ndvi_change === null ? NO_DATA.color : ramp(CHANGE_RAMP, (p.ndvi_change + 0.2) / 0.4);
  return p.color;
}

// ---------------------------------------------------------------- veri
// Kareler (api/cells.json) ve ayın değerleri (api/grid/YYYY-MM.json) aynı sıradadır.
async function loadCells() {
  const d = await api(URLS.cells());
  state.step = d.step;
  state.cells = d.cells.map(([id, lon, lat, il, crop]) => ({ id, lon, lat, il, crop }));
  state.lattice = new Map(state.cells.map((c, k) =>
    [`${Math.round(c.lon / d.step - 0.5)}_${Math.round(c.lat / d.step - 0.5)}`, k]));
}

async function getGrid(key) {
  if (!state.grids[key]) state.grids[key] = await api(URLS.grid(key));
  return state.grids[key];
}

function cellAt(lat, lon) {
  // 1e-9: 37.6 / 0.1 = 375.999… gibi kayan nokta hatalarında sınırdaki nokta doğru kareye düşsün
  const k = state.lattice.get(`${Math.floor(lon / state.step + 1e-9)}_${Math.floor(lat / state.step + 1e-9)}`);
  return k === undefined ? null : k;
}

function summarize(props) {
  const counts = { siddetli: 0, orta: 0, hafif: 0, saglikli: 0, veri_yok: 0 };
  let sn = 0, nn = 0, sv = 0, nv = 0;
  for (const p of props) {
    counts[p.class] += 1;
    if (p.ndvi !== null) { sn += p.ndvi; nn += 1; }
    if (p.vci !== null) { sv += p.vci; nv += 1; }
  }
  const total = counts.siddetli + counts.orta + counts.hafif + counts.saglikli;
  const pct = (n) => (total ? Math.round((n / total) * 1000) / 10 : 0);
  return {
    cell_count: props.length,
    percent: { siddetli: pct(counts.siddetli), orta: pct(counts.orta), hafif: pct(counts.hafif), saglikli: pct(counts.saglikli) },
    drought_percent: pct(counts.siddetli + counts.orta),
    mean_ndvi: nn ? sn / nn : null, mean_vci: nv ? sv / nv : null,
  };
}

async function buildMapData() {
  const key = monthKey(state.year, state.month);
  const g = await getGrid(key);
  const h = state.step / 2;
  const features = regionObj().cells.map((k) => {
    const c = state.cells[k], v = g.vci[k], cls = classify(v);
    return {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[c.lon - h, c.lat - h], [c.lon + h, c.lat - h],
        [c.lon + h, c.lat + h], [c.lon - h, c.lat + h], [c.lon - h, c.lat - h]]] },
      properties: { id: c.id, lat: c.lat, lon: c.lon, il: provinceName(c.il), il_id: c.il,
        ndvi: g.ndvi[k], vci: v, ndvi_change: g.chg[k], class: cls.key, class_label: cls.label, color: cls.color },
    };
  });
  const props = features.map((f) => f.properties);
  // İllere göre özet (Türkiye haritasında iller bununla renklendirilir)
  const byIl = {};
  for (const p of props) (byIl[p.il_id] = byIl[p.il_id] || []).push(p);
  const provinces = {};
  for (const [id, list] of Object.entries(byIl)) {
    const s = summarize(list);
    const chg = list.filter((p) => p.ndvi_change !== null);
    s.mean_change = chg.length ? chg.reduce((a, p) => a + p.ndvi_change, 0) / chg.length : null;
    provinces[id] = s;
  }
  return { type: "FeatureCollection", features, summary: summarize(props), provinces, key };
}

// ---------------------------------------------------------------- harita
let map, gridLayer, outlineLayer, bordersLayer, rasterLayer, pointMarker, placeLayer;

function initMap() {
  map = L.map("map", { zoomControl: true, preferCanvas: true }).setView([39, 35], 6);
  const sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 18, attribution: "Uydu altlık © Esri" });
  const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 18, attribution: "© OpenStreetMap" });
  sat.addTo(map);
  // İl/ilçe adları ve sınırlar: kuraklık karelerinin üstünde dursun, tıklamayı engellemesin
  map.createPane("labels");
  map.getPane("labels").style.zIndex = 650;
  map.getPane("labels").style.pointerEvents = "none";
  map.createPane("borders");
  map.getPane("borders").style.zIndex = 640;
  map.getPane("borders").style.pointerEvents = "none";
  const labels = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
    { pane: "labels", maxZoom: 18, attribution: "Yer adları © Esri" });

  placeLayer = L.layerGroup().addTo(map);
  bordersLayer = L.layerGroup().addTo(map);
  L.control.layers({ "Uydu görüntüsü": sat, "Sokak haritası": osm },
    { "İl ve ilçe adları": placeLayer, "İl sınırları": bordersLayer, "Esri yer adları ve sınırlar": labels },
    { position: "topright" }).addTo(map);
  map.on("zoomend", updatePlaceVisibility);
  L.control.scale({ imperial: false }).addTo(map);
  map.on("click", (e) => loadPoint(e.latlng.lat, e.latlng.lng));
}

// İl adları her zaman, ilçe adları yakınlaşınca (zoom ≥ 9) görünür
function nearestPlace(lat, lon) {
  let best = null;
  for (const p of state.places || []) {
    const dx = (p.lon - lon) * 111.32 * Math.cos(lat * Math.PI / 180), dy = (p.lat - lat) * 110.57;
    const d = Math.hypot(dx, dy);
    if (!best || d < best.distance_km) best = { ...p, distance_km: Math.round(d * 10) / 10 };
  }
  return best && best.distance_km <= 25 ? best : null;
}

function drawPlaces(ilceler) {
  state.places = ilceler;
  const label = (lat, lon, name, type) => L.marker([lat, lon], {
    interactive: false, keyboard: false, pane: "labels",
    icon: L.divIcon({ className: `place-label ${type}`, html: `<span>${esc(name)}</span>`, iconSize: null }),
  }).addTo(placeLayer);
  state.regions.filter((r) => r.kind === "il").forEach((r) => label(r.label[1], r.label[0], r.name, "il"));
  ilceler.forEach((p) => label(p.lat, p.lon, p.name, "ilce"));
  updatePlaceVisibility();
}

function updatePlaceVisibility() {
  const z = map.getZoom();
  map.getContainer().classList.toggle("show-ilce", z >= 9);
  map.getContainer().classList.toggle("zoom-low", z <= 6);
}

function drawBorders() {
  bordersLayer.clearLayers();
  L.geoJSON(state.provinces, { pane: "borders", interactive: false,
    style: { color: "#ffffff", weight: 0.8, opacity: 0.55, fill: false } }).addTo(bordersLayer);
}

function provinceStyle(id) {
  const s = state.mapData.provinces[id];
  let color = NO_DATA.color;
  if (s && s.cell_count) {
    if (state.layer === "ndvi") color = s.mean_ndvi === null ? NO_DATA.color : ramp(NDVI_RAMP, s.mean_ndvi / 0.8);
    else if (state.layer === "change") color = s.mean_change === null ? NO_DATA.color : ramp(CHANGE_RAMP, (s.mean_change + 0.2) / 0.4);
    else color = ramp(DROUGHT_RAMP, s.drought_percent / DROUGHT_MAX);
  }
  return { color: "#ffffff", weight: 1, opacity: 0.9, fillColor: color, fillOpacity: 0.72 };
}

function drawGrid() {
  if (gridLayer) gridLayer.remove();
  if (isCountry()) {
    // Türkiye görünümü: her il, kurak tarım alanı oranına göre renklenir; tıklayınca o ile geçilir
    gridLayer = L.geoJSON(state.provinces, {
      style: (f) => provinceStyle(f.properties.id),
      onEachFeature: (f, layer) => {
        const id = f.properties.id, s = state.mapData.provinces[id];
        layer.bindTooltip(s && s.cell_count
          ? `<b>${esc(f.properties.name)}</b><br>Kurak tarım alanı: <b>%${s.drought_percent}</b>` +
            `<br>Ort. VCI: ${fmt(s.mean_vci, 0)} · NDVI: ${fmt(s.mean_ndvi)}<br><i>Ayrıntı için tıklayın</i>`
          : `<b>${esc(f.properties.name)}</b><br>Tarım alanı verisi yok`, { sticky: true });
        layer.on("click", (e) => { L.DomEvent.stopPropagation(e); selectRegion(id); });
      },
    }).addTo(map);
  } else {
    gridLayer = L.geoJSON(state.mapData, {
      style: (f) => ({ color: cellColor(f.properties), weight: 0.4, fillColor: cellColor(f.properties),
        fillOpacity: $("raster").checked ? 0.0 : 0.62, opacity: $("raster").checked ? 0.3 : 0.8 }),
      onEachFeature: (f, layer) => {
        const p = f.properties;
        layer.bindTooltip(
          `<b>${esc(p.class_label)}</b> · ${esc(p.il)}<br>NDVI: ${fmt(p.ndvi)} · VCI: ${fmt(p.vci, 0)}` +
          (p.ndvi_change !== null ? `<br>Geçen yıla göre: ${p.ndvi_change > 0 ? "+" : ""}${fmt(p.ndvi_change)}` : ""),
          { sticky: true });
        layer.on("click", (e) => { L.DomEvent.stopPropagation(e); loadPoint(e.latlng.lat, e.latlng.lng); });
      },
    }).addTo(map);
  }
  drawLegend();
}

function drawRaster() {
  if (rasterLayer) { rasterLayer.remove(); rasterLayer = null; }
  if (!$("raster").checked) return;
  // Statik yayında yalnızca havzaların son ayı için 10 m görüntü vardır
  const ri = (state.status.raster || {})[state.region];
  if (!ri || ri.period !== monthKey(state.year, state.month)) return;
  rasterLayer = L.imageOverlay(state.layer === "ndvi" ? ri.ndvi : ri.vci, ri.bounds,
    { opacity: 0.85, attribution: "Sentinel-2 / Google Earth Engine" }).addTo(map);
  if (gridLayer) gridLayer.bringToFront();
}

function drawOutline() {
  if (outlineLayer) { outlineLayer.remove(); outlineLayer = null; }
  const r = regionObj();
  const style = { color: "#ffffff", weight: 2.5, dashArray: "6 4", fill: false, interactive: false, pane: "borders" };
  if (r.kind === "havza") {
    outlineLayer = L.polygon(r.polygon.map(([lon, lat]) => [lat, lon]), style).addTo(map);
  } else if (r.kind === "il") {
    const f = state.provinces.features.find((x) => x.properties.id === r.id);
    outlineLayer = L.geoJSON(f, { style, pane: "borders", interactive: false }).addTo(map);
  }
}

function fitRegion() {
  const [x0, y0, x1, y1] = regionObj().bbox;
  map.fitBounds([[y0, x0], [y1, x1]], { padding: [10, 10] });
}

function drawLegend() {
  const el = $("legend");
  if (isCountry() && state.layer === "vci") {
    el.innerHTML = `<b>Kurak tarım alanı oranı (il)</b><div class="ramp" style="background:linear-gradient(90deg,${DROUGHT_RAMP.join(",")})"></div>
      <div class="ends"><span>%0</span><span>%${DROUGHT_MAX}+</span></div><div class="hint">Bir ile tıklayın → kare kare ayrıntı</div>`;
  } else if (state.layer === "vci") {
    el.innerHTML = "<b>Kuraklık durumu (VCI)</b>" + CLASSES.map((c) =>
      `<div class="item"><span class="sw" style="background:${c.color}"></span>${c.label}</div>`).join("");
  } else if (state.layer === "ndvi") {
    el.innerHTML = `<b>NDVI (bitki örtüsü)${isCountry() ? " – il ortalaması" : ""}</b><div class="ramp" style="background:linear-gradient(90deg,${NDVI_RAMP.join(",")})"></div>
      <div class="ends"><span>0 çıplak toprak</span><span>0.8 yoğun bitki</span></div>`;
  } else {
    el.innerHTML = `<b>NDVI değişimi (geçen yılın aynı ayına göre)</b><div class="ramp" style="background:linear-gradient(90deg,${CHANGE_RAMP.join(",")})"></div>
      <div class="ends"><span>−0.2 kuruma</span><span>+0.2 iyileşme</span></div>`;
  }
}

function renderStats() {
  const s = state.mapData.summary;
  $("s-drought").textContent = s.cell_count ? `%${s.drought_percent}` : "–";
  $("s-vci").textContent = fmt(s.mean_vci, 0);
  $("s-ndvi").textContent = fmt(s.mean_ndvi);
  $("class-bars").innerHTML = CLASSES.slice().reverse().map((c) => {
    const pct = s.percent[c.key] ?? 0;
    return `<div class="bar"><span>${c.label.split(" (")[0]}</span>
      <div class="track"><div class="fill" style="width:${pct}%;background:${c.color}"></div></div>
      <span class="pct">%${pct}</span></div>`;
  }).join("");
  renderRanking();
}

// Türkiye görünümünde en kurak 10 il
function renderRanking() {
  const box = $("ranking");
  if (!isCountry()) { box.hidden = true; return; }
  const rows = Object.entries(state.mapData.provinces)
    .filter(([, s]) => s.cell_count >= 5)
    .sort((a, b) => b[1].drought_percent - a[1].drought_percent).slice(0, 10);
  box.hidden = false;
  $("ranking-list").innerHTML = rows.map(([id, s]) =>
    `<li><button class="link" data-il="${id}">${esc(provinceName(id))}</button><span>%${s.drought_percent}</span></li>`).join("");
}

async function loadMap() {
  $("map-loading").hidden = false;
  try {
    updateSeasonNote();
    state.mapData = await buildMapData();
    drawGrid();
    drawRaster();
    renderStats();
  } catch (e) {
    alert("Harita yüklenemedi: " + e.message);
  } finally {
    $("map-loading").hidden = true;
  }
}

// Haritadaki kareleri QGIS'te açılabilir GeoJSON olarak indirir
function exportGeoJSON() {
  const fc = { type: "FeatureCollection", features: state.mapData.features };
  const url = URL.createObjectURL(new Blob([JSON.stringify(fc)], { type: "application/geo+json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${state.region}_${monthKey(state.year, state.month)}_kuraklik.geojson`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// ---------------------------------------------------------------- grafikler
function chartDefaults() {
  Chart.defaults.color = cssVar("--muted");
  Chart.defaults.borderColor = cssVar("--line");
  Chart.defaults.font.family = "system-ui, sans-serif";
  Chart.defaults.plugins.legend.labels.boxWidth = 12;
}

function setChart(id, config) {
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart($(id), config);
}

// Bölgenin zaman serisi (bir kez indirilir); en yeşil ay buradan, gerçek uydu verisinden hesaplanır
async function getTimeseries(region) {
  if (!state.ts[region]) state.ts[region] = await api(URLS.timeseries(region));
  return state.ts[region];
}

function peakMonth(region) {
  const ts = state.ts[region];
  return (ts && ts.phenology && ts.phenology.peak_month) || regionObj(region).peak_month;
}

// Büyüme mevsimi: zirveden 2 ay önce – 1 ay sonra (ör. Konya: Mart–Haziran)
function inSeason(region, month) {
  const d = (month - peakMonth(region) + 12) % 12;
  return d >= 10 || d <= 1;
}

// Bölgenin en yeşil ayını, verisi olan en son yıl için seçer
function goToPeak(region) {
  const pm = peakMonth(region), { year: ly, month: lm } = state.status.latest;
  state.month = pm;
  state.year = pm <= lm ? ly : ly - 1;
  fillYearMonth();
}

function updateSeasonNote() {
  const ok = inSeason(state.region, state.month);
  $("season-note").hidden = ok;
  if (ok) return;
  const pm = peakMonth(state.region);
  $("season-text").textContent = `⚠️ ${MONTHS[state.month - 1]}, ${regionObj().name} için büyüme mevsimi dışında ` +
    "(hasat sonrası veya ekim öncesi). Tarlaların çoğu boş olduğundan bu ayın kuraklık sonucu güvenilir değildir. " +
    `Bu bölgede bitkiler en yeşil hâline ${MONTHS[pm - 1]} ayında ulaşıyor.`;
  $("season-go").textContent = `${MONTHS[pm - 1]} ayına geç`;
}

async function loadTimeseries() {
  document.querySelectorAll(".region-name").forEach((el) => (el.textContent = regionObj().name));
  const ts = await getTimeseries(state.region);

  setChart("c-monthly", {
    type: "line",
    data: { labels: ts.monthly.map((r) => r.t),
      datasets: [{ label: "Ortalama NDVI", data: ts.monthly.map((r) => r.ndvi), borderColor: "#1a9850",
        backgroundColor: "rgba(26,152,80,.15)", fill: true, pointRadius: 0, tension: 0.3, spanGaps: true }] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { y: { min: 0, title: { display: true, text: "NDVI" } }, x: { ticks: { maxTicksLimit: 12 } } } },
  });

  const yrs = ts.yearly.map((r) => r.year);
  const t = ts.trend;
  setChart("c-yearly", {
    data: { labels: yrs, datasets: [
      { type: "bar", label: `Büyüme mevsimi NDVI (${ts.season_months.map((m) => MONTHS[m - 1].slice(0, 3)).join("–")})`,
        data: ts.yearly.map((r) => r.season_ndvi),
        backgroundColor: ts.yearly.map((r) => ramp(NDVI_RAMP, r.season_ndvi / 0.8)) },
      ...(t ? [{ type: "line", label: "Eğilim", data: yrs.map((y) => t.intercept + t.slope * y),
        borderColor: "#b2182b", borderDash: [6, 4], pointRadius: 0 }] : []),
    ] },
    options: { maintainAspectRatio: false, scales: { y: { min: 0 } } },
  });
  $("trend-text").textContent = t
    ? `Eğilim: yılda %${Math.abs(t.percent_per_year).toFixed(1)} ${t.percent_per_year < 0 ? "azalma" : "artış"} ` +
      `(R² = ${t.r2.toFixed(2)}, ${yrs[0]}–${yrs[yrs.length - 1]}).`
    : "Eğilim için yeterli yıl yok.";

  // Bu yıl vs. ortalama
  const ly = state.status.latest.year;
  const thisYear = Array.from({ length: 12 }, (_, i) => {
    const row = ts.monthly.find((r) => r.t === monthKey(ly, i + 1));
    return row ? row.ndvi : null;
  });
  setChart("c-clim", {
    type: "line",
    data: { labels: MONTHS.map((m) => m.slice(0, 3)), datasets: [
      { label: "Ortalama yıl (2017–)", data: ts.climatology, borderColor: "#7a8a7f", borderDash: [5, 4], pointRadius: 2 },
      { label: String(ly), data: thisYear, borderColor: "#b2182b", backgroundColor: "#b2182b", pointRadius: 3 },
    ] },
    options: { maintainAspectRatio: false, scales: { y: { min: 0 } } },
  });
  const p = ts.phenology;
  $("pheno-text").textContent = p && p.green_up_month
    ? `Bitki takvimi: yeşillenme ${MONTHS[p.green_up_month - 1]}, zirve ${MONTHS[p.peak_month - 1]}, ` +
      `hasat/kuruma ${MONTHS[p.senescence_month - 1]}.`
    : "Ortalama yıl ile bu yılın karşılaştırması.";
}

async function loadDroughtHistory() {
  $("dh-month").textContent = MONTHS[state.month - 1];
  const box = $("c-drought").parentElement;
  box.style.opacity = 0.5;
  try {
    if (!state.dh[state.region]) state.dh[state.region] = await api(URLS.droughtHistory(state.region));
    const rows = state.dh[state.region][String(state.month)] || [];
    setChart("c-drought", {
      type: "bar",
      data: { labels: rows.map((r) => r.year), datasets: [{ label: "Kurak tarım alanı (%)",
        data: rows.map((r) => r.drought_percent),
        backgroundColor: rows.map((r) => ramp(DROUGHT_RAMP, r.drought_percent / 100)) }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } },
        scales: { y: { min: 0, max: 100, ticks: { callback: (v) => `%${v}` } } } },
    });
  } finally {
    box.style.opacity = 1;
  }
}

// ---------------------------------------------------------------- kare (tarla) analizi
async function loadPoint(lat, lon) {
  state.point = { lat, lon };
  if (pointMarker) pointMarker.remove();
  pointMarker = L.marker([lat, lon]).addTo(map);
  const sec = $("tarla");
  sec.hidden = false;
  $("p-coord").textContent = `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
  $("p-place").textContent = "";
  $("p-status").innerHTML = "Uydu geçmişi getiriliyor…";
  $("p-status").style.background = "#7a8a7f";
  $("p-advice").innerHTML = "";
  sec.scrollIntoView({ behavior: "smooth", block: "nearest" });
  let r;
  try {
    const k = cellAt(lat, lon);
    if (k === null) throw new Error("Bu nokta Türkiye'deki izlenen tarım alanlarının dışında. Haritadaki renkli bir bölgeye tıklayın.");
    r = await api(URLS.cell(state.cells[k].id));
  } catch (e) {
    $("p-status").textContent = e.message;
    if (charts["p-chart"]) { charts["p-chart"].destroy(); delete charts["p-chart"]; }
    return;
  }
  // Rapor karenin merkezine göre üretilir; yakın yerleşimi tıklanan noktaya göre bul
  const np = nearestPlace(lat, lon);
  $("p-place").textContent = [r.il ? `${r.il} ili` : "", np ? `${np.name} yakını (${np.distance_km} km)` : ""]
    .filter(Boolean).join(" · ");
  const c = r.current;
  if (c) {
    const [y, m] = c.t.split("-").map(Number);
    $("p-status").style.background = c.color;
    $("p-status").style.color = c.class === "hafif" ? "#2a1d00" : "#fff";
    $("p-status").innerHTML = `<div>${MONTHS[m - 1]} ${y} durumu</div><div class="cls">${esc(c.class_label)}</div>
      <div class="nums"><span>NDVI <b>${fmt(c.ndvi)}</b></span><span>VCI <b>${fmt(c.vci, 0)}</b>/100</span>
      ${c.ndvi_change !== null ? `<span>Geçen yıl: <b>${c.ndvi_change > 0 ? "+" : ""}${fmt(c.ndvi_change)}</b></span>` : ""}</div>`;
  } else {
    $("p-status").textContent = "Bu nokta için yeterli bulutsuz görüntü yok.";
  }
  $("p-advice").innerHTML = (r.advice || []).map((t) => `<li>${esc(t)}</li>`).join("");
  setChart("p-chart", {
    type: "line",
    data: { labels: r.monthly.map((x) => x.t), datasets: [
      { label: "Bu karenin NDVI'si", data: r.monthly.map((x) => x.ndvi), borderColor: "#1a9850",
        pointRadius: 0, tension: 0.3, spanGaps: true },
      { label: "Aynı ayın ortalaması", data: r.monthly.map((x) => r.climatology[Number(x.t.slice(5)) - 1]),
        borderColor: "#7a8a7f", borderDash: [4, 4], pointRadius: 0 },
    ] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { y: { min: 0 }, x: { ticks: { maxTicksLimit: 10 } } } },
  });
}

// ---------------------------------------------------------------- uyarılar
async function loadSubscriptions() {
  if (STATIC) return;
  const subs = await api(URLS.subscriptions());
  $("sub-list").innerHTML = subs.length ? subs.map((s) => `<li>
      <div><b>${esc(s.field_name || "Tarla")}</b> – ${esc(s.name)}
        <div class="meta">${s.lat.toFixed(4)}, ${s.lon.toFixed(4)} · eşik VCI ${s.threshold}${s.email ? " · " + esc(s.email) : ""}</div></div>
      <span><button data-go="${s.lat},${s.lon}" class="secondary">Göster</button>
      <button data-del="${s.id}" class="secondary">Sil</button></span></li>`).join("")
    : `<li class="empty">Henüz abone tarla yok.</li>`;
}

async function loadAlerts() {
  const list = await api(URLS.alerts());
  // Statik yayında kişisel bilgi içermeyen özet gösterilir
  const text = (a) => a.message || `${a.place}: ${a.class_label} (VCI ${fmt(a.vci, 0)}, ${a.period})`;
  const when = (a) => (a.created_at || a.date || "").replace("T", " ");
  $("alert-list").innerHTML = list.length ? list.map((a) => `<li>${esc(text(a))}
      <div class="meta">${esc(when(a))} · iletim: ${esc(a.delivered)}</div></li>`).join("")
    : `<li class="empty">${STATIC ? "Henüz uyarı gönderilmedi. Abone tarlalar her ayın başında uydu verisiyle kontrol edilir."
      : 'Henüz uyarı yok. "Uyarıları şimdi kontrol et" ile abone tarlaları tarayın.'}</li>`;
}

// Google Formu bağlantısındaki ENLEM/BOYLAM yer tutucularını tıklanan noktayla doldurur
// Önceden doldurulmuş bağlantıdan yalnızca ENLEM/BOYLAM alanları tutulur; bağlantı alınırken
// başka kutulara yazılmış örnek değerler (ad, e-posta, KVKK onayı…) forma taşınmaz.
function formUrl(lat, lon) {
  const raw = state.status.subscribe_form_url;
  if (!raw) return null;
  let u;
  try { u = new URL(raw); } catch (e) { return null; }
  const keep = new URLSearchParams();
  for (const [k, v] of u.searchParams) {
    if (v === "ENLEM") { if (lat !== undefined) keep.append(k, lat.toFixed(5)); }
    else if (v === "BOYLAM") { if (lon !== undefined) keep.append(k, lon.toFixed(5)); }
    else if (!k.startsWith("entry.")) keep.append(k, v);
  }
  u.search = keep.toString();
  return u.toString();
}

function bindAlerts() {
  $("p-subscribe").addEventListener("click", () => {
    if (STATIC) {
      const u = formUrl(state.point.lat, state.point.lon);
      if (u) window.open(u, "_blank", "noopener");
      else alert("Abonelik formu henüz ayarlanmadı.");
      return;
    }
    const f = $("sub-form");
    f.lat.value = state.point.lat.toFixed(5);
    f.lon.value = state.point.lon.toFixed(5);
    $("uyari").scrollIntoView({ behavior: "smooth" });
    f.name.focus();
  });
  $("sub-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, msg = $("sub-msg");
    const body = Object.fromEntries(new FormData(f));
    try {
      await api("api/subscriptions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      msg.className = "msg ok";
      msg.textContent = "Abonelik oluşturuldu. Tarlanız her ay uydu verisiyle kontrol edilecek.";
      f.reset();
      loadSubscriptions();
    } catch (err) {
      msg.className = "msg err";
      msg.textContent = err.message;
    }
  });
  $("sub-list").addEventListener("click", async (e) => {
    const del = e.target.dataset.del, go = e.target.dataset.go;
    if (del && confirm("Abonelik silinsin mi?")) {
      await api(`api/subscriptions/${del}`, { method: "DELETE" });
      loadSubscriptions(); loadAlerts();
    } else if (go) {
      const [lat, lon] = go.split(",").map(Number);
      map.setView([lat, lon], 11);
      $("harita").scrollIntoView({ behavior: "smooth" });
      loadPoint(lat, lon);
    }
  });
  $("check-alerts").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true; btn.textContent = "Uydu verisi kontrol ediliyor…";
    try {
      const r = await api("api/alerts/check", { method: "POST" });
      btn.textContent = `${r.checked} tarla tarandı, ${r.new_alerts.length} yeni uyarı`;
      loadAlerts();
    } catch (err) {
      btn.textContent = "Hata: " + err.message;
    } finally {
      setTimeout(() => { btn.disabled = false; btn.textContent = "Uyarıları şimdi kontrol et"; }, 3500);
    }
  });
}

// ---------------------------------------------------------------- kontroller
function fillYearMonth() {
  const { year: ly, month: lm } = state.status.latest;
  $("year").innerHTML = "";
  for (let y = ly; y >= 2017; y--) $("year").add(new Option(y, y));
  $("year").value = state.year;
  $("month").innerHTML = "";
  MONTHS.forEach((m, i) => {
    const o = new Option(m, i + 1);
    o.disabled = state.year === ly && i + 1 > lm;
    $("month").add(o);
  });
  $("month").value = state.month;
}

function fillRegionSelect() {
  const sel = $("region");
  sel.innerHTML = "";
  const groups = [["ulke", "Türkiye"], ["havza", "Tarım havzaları"], ["il", "İller (81)"]];
  for (const [kind, title] of groups) {
    const og = document.createElement("optgroup");
    og.label = title;
    state.regions.filter((r) => r.kind === kind).forEach((r) => og.appendChild(new Option(r.name, r.id)));
    sel.appendChild(og);
  }
  sel.value = state.region;
}

async function play() {
  if (state.playing) { state.playing = false; return; }
  state.playing = true;
  $("play").textContent = "■ Durdur";
  const { year: ly, month: lm } = state.status.latest;
  for (let y = 2017; y <= ly && state.playing; y++) {
    if (y === ly && state.month > lm) break;
    state.year = y;
    fillYearMonth();
    await loadMap();
    await new Promise((r) => setTimeout(r, 1100));
  }
  state.playing = false;
  $("play").textContent = "▶ Yılları oynat";
}

// Bölge değişince: haritayı o bölgeye götür, en yeşil ayını seç, grafikleri yenile
async function selectRegion(id) {
  state.region = id;
  $("region").value = id;
  $("back-tr").hidden = id === "tr";
  fitRegion();
  drawOutline();
  await getTimeseries(id).catch(() => {});
  goToPeak(id);
  await loadMap();
  loadTimeseries();
  loadDroughtHistory();
}

function bindControls() {
  $("region").addEventListener("change", (e) => selectRegion(e.target.value));
  $("year").addEventListener("change", (e) => {
    state.year = Number(e.target.value);
    const { year: ly, month: lm } = state.status.latest;
    if (state.year === ly && state.month > lm) state.month = lm;
    fillYearMonth();
    loadMap();
  });
  $("month").addEventListener("change", (e) => {
    state.month = Number(e.target.value);
    loadMap();
    loadDroughtHistory();
  });
  document.querySelectorAll("input[name=layer]").forEach((el) => el.addEventListener("change", (e) => {
    state.layer = e.target.value;
    drawGrid(); drawRaster();
  }));
  $("raster").addEventListener("change", () => { drawGrid(); drawRaster(); });
  $("play").addEventListener("click", play);
  $("export").addEventListener("click", exportGeoJSON);
  $("back-tr").addEventListener("click", () => selectRegion("tr"));
  $("ranking-list").addEventListener("click", (e) => {
    const id = e.target.dataset.il;
    if (id) selectRegion(id);
  });
  $("season-go").addEventListener("click", () => {
    goToPeak(state.region);
    loadMap();
    loadDroughtHistory();
  });
}

async function init() {
  chartDefaults();
  initMap();
  bindControls();
  bindAlerts();
  [state.status, state.regions, state.provinces] = await Promise.all(
    [api(URLS.status()), api(URLS.regions()), api(URLS.provinces()), loadCells()]);
  drawBorders();
  api(URLS.places()).then(drawPlaces).catch(() => drawPlaces([]));
  const st = state.status;
  const badge = $("mode-badge");
  badge.textContent = st.label;
  badge.className = "badge " + st.mode;
  $("demo-banner").hidden = st.mode !== "demo";
  const cov = st.coverage;
  if (st.mode === "gee" && cov && !cov.complete) {
    $("coverage-banner").hidden = false;
    $("coverage-banner").textContent = `Geçmiş uydu verisi yükleniyor: ${cov.months_have}/${cov.months_expected} ay hazır. ` +
      "Tamamlanana kadar kuraklık (VCI) karşılaştırmaları eksik yıllara dayanır.";
  }
  $("raster-opt").hidden = !Object.keys(st.raster || {}).length;
  if (st.built_at) {
    $("updated").textContent = `Son güncelleme: ${new Date(st.built_at).toLocaleString("tr-TR")} · ` +
      `Uydu verisi: ${MONTHS[st.latest.month - 1]} ${st.latest.year} sonuna kadar.`;
  }
  if (STATIC) {
    $("sub-form").hidden = true;
    $("sub-static").hidden = false;
    $("check-alerts").hidden = true;
    $("sub-title").hidden = true;
    $("sub-list").hidden = true;
    $("sub-intro").hidden = true;
    const u = formUrl();
    if (u) $("form-link").href = u;
    else { $("form-link").hidden = true; $("form-missing").hidden = false; }
  }

  // Varsayılan: Türkiye geneli, en yeşil ay (kuraklığın en anlamlı ölçüldüğü dönem)
  fillRegionSelect();
  await selectRegion(state.region);
  loadSubscriptions();
  loadAlerts();
}

init().catch((e) => alert("Uygulama başlatılamadı: " + e.message));
