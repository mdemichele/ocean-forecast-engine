// Maui swell map: which way each swell is coming from, drawn over a bundled coastline.
// No tile server or API key: the only network calls are our own
// /api/swell-map and /api/swell-map/heights.

const CENTER = [-156.35, 20.8];
const EXTENT = [-157.4, 20.08, -155.3, 21.52];
const FT = 3.28084;
// Period bands, short to long. Colors are --p0..--p3 in style.css.
const BANDS = [[0, "Under 8 s"], [8, "8–11 s"], [11, "11–15 s"], [15, "15 s and up"]];
const band = (tp) => BANDS.reduce((k, b, i) => (Math.round(tp) >= b[0] ? i : k), 0);
const PLACES = [
  ["Maui", -156.25, 20.745, 1], ["Molokaʻi", -157.0, 21.135, 1], ["Lānaʻi", -156.93, 20.83, 1],
  ["Kahoʻolawe", -156.61, 20.548, 1], ["Hawaiʻi", -155.72, 20.13, 1],
  ["Kahului", -156.47, 20.885, 0], ["Lahaina", -156.678, 20.875, 0], ["Kīhei", -156.446, 20.755, 0], ["Hāna", -155.99, 20.758, 0],
];

const view = { map: null, timer: null, token: 0, time: null, only: null, data: null, loaded: 0, heights: null, shade: true };

export function disposeSwellMap() {
  view.token++;
  clearInterval(view.timer);
  view.map?.setTarget(null);
  view.map = null;
}

async function load(getJSON) {
  if (!view.data || Date.now() - view.loaded > 30 * 60e3) {
    view.data = await getJSON("/api/swell-map");
    view.loaded = Date.now();
    view.heights = null;
  }
  return view.data;
}

// Point `km` from Maui's center toward compass bearing `deg`, shifted `side` km to its right.
function offset(deg, km, side = 0) {
  const a = (deg * Math.PI) / 180;
  const x = km * Math.sin(a) + side * Math.cos(a), y = km * Math.cos(a) - side * Math.sin(a);
  return [CENTER[0] + x / (111.32 * Math.cos((CENTER[1] * Math.PI) / 180)), CENTER[1] + y / 110.57];
}

export async function renderSwellMap(app, { spots, getJSON, compass, fmt, tzFmt, openSpot }) {
  const token = view.token;
  document.title = "Maui swell map · Ocean Forecast Engine";
  app.innerHTML = `<p class="muted pad">Loading the swell map…</p>`;
  let ol, data, coast, list;
  try {
    [ol, data, coast, list] = await Promise.all([
      import("./vendor/ol.js"), load(getJSON), getJSON("/static/geo/hawaii-coast.geojson"), spots(),
    ]);
  } catch (e) {
    if (token === view.token) app.innerHTML = `<p class="error pad">Swell map unavailable: ${e.message}</p>`;
    return;
  }
  if (token !== view.token) return;

  const { frames, points } = data;
  let idx = Math.max(0, frames.findIndex((f) => f.time === view.time));
  const dayF = tzFmt(data.tz, { weekday: "short", month: "short", day: "numeric" });
  const hourF = tzFmt(data.tz, { hour: "numeric" });
  const days = [];
  frames.forEach((f, i) => { const d = dayF.format(new Date(f.time)); if (days.at(-1)?.d !== d) days.push({ d, i }); });

  app.innerHTML = `
    <div class="map-head"><h1>Maui swell</h1><div id="when" class="when" aria-live="polite"></div></div>
    <div class="map-layout">
      <div>
        <div id="map" class="map" role="img" aria-label="Map of Maui with arrows showing the direction each swell travels. The list beside it has the same swells as text."></div>
        <div class="timebar">
          <button id="play" class="ghost">Play</button>
          <input id="time" type="range" min="0" max="${frames.length - 1}" value="${idx}" aria-label="Forecast time">
        </div>
        <div class="daybar">${days.map((d) => `<button data-i="${d.i}">${d.d}</button>`).join("")}</div>
      </div>
      <aside class="panel map-side">
        <h2>Swells in the water</h2>
        <div id="swells"></div>
        <div class="legend map-legend"><b>Period</b>${BANDS.map(([, l], i) => `<span><i style="background:var(--p${i})"></i>${l}</span>`).join("")}</div>
        <div id="heights" class="legend map-legend" hidden></div>
        <p class="note">Arrows point the way the waves travel. Longer small arrows mean bigger waves at that spot.
        Heights are open-ocean, from NOAA's GFS-Wave model, not breaking surf and not corrected against a buoy.</p>
      </aside>
    </div>`;

  // ---------- map ----------
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const C = { land: css("--land"), shore: css("--shore"), ink: css("--text-primary"), sub: css("--text-secondary"), halo: css("--surface-1"), accent: css("--accent"), p: BANDS.map((_, i) => css(`--p${i}`)) };
  const at = (lonlat) => ol.fromLonLat(lonlat);
  const font = (w, px) => `${w} ${px}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  const halo = new ol.Stroke({ color: C.halo, width: 3 });

  const land = new ol.VectorLayer({
    source: new ol.VectorSource({ features: new ol.GeoJSON().readFeatures(coast, { featureProjection: "EPSG:3857" }) }),
    style: new ol.Style({ fill: new ol.Fill({ color: C.land }), stroke: new ol.Stroke({ color: C.shore, width: 1 }) }),
  });
  const shade = new ol.VectorSource(), shadeLayer = new ol.VectorLayer({ source: shade });
  const beams = new ol.VectorSource(), field = new ol.VectorSource(), marks = new ol.VectorSource();
  const small = document.getElementById("map").clientWidth < 600;
  for (const [name, lon, lat, big] of PLACES.filter((p) => p[3] || !small)) {
    const f = new ol.Feature(new ol.Point(at([lon, lat])));
    f.setStyle(new ol.Style({
      text: new ol.Text({ text: name, font: font(big ? 600 : 400, big ? 13 : 11), fill: new ol.Fill({ color: big ? C.ink : C.sub }), stroke: halo }),
    }));
    marks.addFeature(f);
  }
  for (const s of list.filter((s) => s.island === "Maui")) {
    const f = new ol.Feature(new ol.Point(at([s.lon, s.lat])));
    f.set("spot", s.id);
    f.setStyle(new ol.Style({
      image: new ol.Circle({ radius: 6, fill: new ol.Fill({ color: C.accent }), stroke: new ol.Stroke({ color: C.halo, width: 2 }) }),
      text: new ol.Text({ text: s.name, font: font(600, 12), offsetY: -15, fill: new ol.Fill({ color: C.accent }), stroke: halo }),
    }));
    marks.addFeature(f);
  }

  const extent = ol.transformExtent(EXTENT, "EPSG:4326", "EPSG:3857");
  const map = view.map = new ol.Map({
    target: "map",
    layers: [shadeLayer, land, new ol.VectorLayer({ source: field }), new ol.VectorLayer({ source: beams }), new ol.VectorLayer({ source: marks })],
    controls: ol.defaultControls({ attributionOptions: { collapsible: false } }).extend([new ol.ScaleLine({ units: "us" })]),
    // Leave the wheel to the page, so scrolling past the map does not zoom it.
    interactions: ol.defaultInteractions({ mouseWheelZoom: false }),
    view: new ol.View({ extent: ol.transformExtent([-160.6, 18.6, -154, 22.6], "EPSG:4326", "EPSG:3857"), maxZoom: 13 }),
  });
  land.getSource().setAttributions("Coastline: GSHHG");
  map.getView().fit(small ? ol.transformExtent([-157.2, 20.12, -155.5, 21.5], "EPSG:4326", "EPSG:3857") : extent);
  const spotAt = (px) => map.forEachFeatureAtPixel(px, (f) => f.get("spot"), { hitTolerance: 6 });
  map.on("click", (e) => { const id = spotAt(e.pixel); if (id) openSpot(id); });
  map.on("pointermove", (e) => { if (!e.dragging) map.getTargetElement().style.cursor = spotAt(e.pixel) ? "pointer" : ""; });

  // ---------- drawing one forecast time ----------
  // A broad arrow from open water toward Maui, crossed by wave crests, labelled at its tail.
  function drawBeam(s) {
    const color = C.p[band(s.tp_s)];
    const ring = (pts) => [pts.map(([km, side]) => at(offset(s.dir, km, side)))];
    const add = (geom, style) => { const f = new ol.Feature(geom); f.setStyle(style); beams.addFeature(f); };
    add(new ol.Polygon(ring([[78, -7], [46, -7], [46, -12], [32, 0], [46, 12], [46, 7], [78, 7], [78, -7]])),
      new ol.Style({ fill: new ol.Fill({ color: color + "d9" }), stroke: new ol.Stroke({ color: C.halo, width: 1.5 }) }));
    for (let km = 52; km < 78; km += 6) {
      add(new ol.LineString([[km, -7], [km, 7]].map(([k, side]) => at(offset(s.dir, k, side)))),
        new ol.Style({ stroke: new ol.Stroke({ color: C.halo + "b0", width: 1.5 }) }));
    }
    add(new ol.Point(at(offset(s.dir, 62))), new ol.Style({
      zIndex: 10,
      text: new ol.Text({
        // On a phone the list below the map carries height and period.
        text: small ? compass(s.dir) : `${compass(s.dir)}  ${fmt(s.hs_m * FT, 1)} ft  ${fmt(s.tp_s)} s`, font: font(700, 13), padding: [4, 7, 3, 7],
        fill: new ol.Fill({ color: C.ink }), backgroundFill: new ol.Fill({ color: C.halo }), backgroundStroke: new ol.Stroke({ color, width: 2 }),
      }),
    }));
  }

  // Small arrow at a model point; it starts at the point and its length follows wave height.
  const icons = new Map();
  function arrowIcon(color, len) {
    const key = color + len;
    if (!icons.has(key)) {
      const c = document.createElement("canvas"), r = 2;
      c.width = 14 * r; c.height = len * r;
      const g = c.getContext("2d");
      g.scale(r, r); g.strokeStyle = g.fillStyle = color; g.lineWidth = 2.4;
      g.beginPath(); g.moveTo(7, len); g.lineTo(7, 7); g.stroke();
      g.beginPath(); g.moveTo(7, 0); g.lineTo(12, 9); g.lineTo(2, 9); g.fill();
      icons.set(key, c);
    }
    return icons.get(key);
  }
  function drawArrow(a, color) {
    const p = points[a.pt], len = Math.round(Math.min(44, 14 + a.hs_m * FT * 3) * (small ? 0.6 : 1));
    const f = new ol.Feature(new ol.Point(at([p.lon, p.lat])));
    f.setStyle(new ol.Style({
      image: new ol.Icon({ img: arrowIcon(color, len), scale: 0.5, anchor: [0.5, 1], rotation: ((a.dir + 180) * Math.PI) / 180, rotateWithView: true }),
    }));
    field.addFeature(f);
  }

  // Shading adds up every wave train, so it is hidden while one swell is followed.
  // The outline in the fill color hides hairline gaps between neighboring bands.
  const bandStyle = [0, 1, 2, 3, 4, 5].map((i) => {
    const color = css(`--h${i}`);
    return new ol.Style({ fill: new ol.Fill({ color }), stroke: new ol.Stroke({ color, width: 1 }) });
  });
  const geo = new ol.GeoJSON();
  let shadedTime = null;
  function drawShade(time, only) {
    const on = view.shade && only < 0 && !!view.heights;
    shadeLayer.setVisible(on);
    map.getTargetElement().classList.toggle("shaded", on);
    if (!view.heights || shadedTime === time) return;
    shadedTime = time;
    shade.clear();
    for (const b of view.heights.frames.find((h) => h.time === time)?.bands || []) {
      const f = new ol.Feature(geo.readGeometry(b.geometry, { featureProjection: "EPSG:3857" }));
      f.setStyle(bandStyle[b.band]);
      shade.addFeature(f);
    }
  }
  function showHeightLegend() {
    const L = view.heights.levels_ft, box = document.getElementById("heights");
    const label = (i) => (i === 0 ? `Under ${L[0]} ft` : i === L.length ? `${L.at(-1)} ft and up` : `${L[i - 1]}–${L[i]} ft`);
    box.innerHTML = `<label><input type="checkbox" id="shade" ${view.shade ? "checked" : ""}> Shade wave height</label>
      ${bandStyle.map((_, i) => `<span><i style="background:var(--h${i})"></i>${label(i)}</span>`).join("")}
      <span><i style="background:var(--h-none)"></i>No estimate</span>
      <span class="note">All swells and wind waves combined, estimated between model points. Gray water, like the channels
      west of Maui, is too far from one.</span>`;
    box.hidden = false;
    document.getElementById("shade").addEventListener("change", (e) => { view.shade = e.target.checked; draw(); });
  }

  const near = (a, b) => Math.abs(((a.dir - b.dir + 540) % 360) - 180) <= 35 && Math.abs(a.tp_s - b.tp_s) <= 3;
  function draw() {
    const f = frames[idx], t = new Date(f.time);
    view.time = f.time;
    // A picked swell is followed through time by its direction and period, which drift slowly.
    let only = view.only ? f.swells.findIndex((s) => near(s, view.only)) : -1;
    if (only >= 0) view.only = f.swells[only];
    const shown = (i) => only < 0 || i === only;

    beams.clear(); field.clear();
    drawShade(f.time, only);
    f.arrows.filter((a) => shown(a.train)).forEach((a) => drawArrow(a, C.p[band(f.swells[a.train].tp_s)]));
    f.swells.map((s, i) => ({ s, i })).filter(({ i }) => (only < 0 ? i < 4 : i === only)).reverse().forEach(({ s }) => drawBeam(s));

    document.getElementById("when").textContent = `${dayF.format(t)}, ${hourF.format(t)}`;
    document.getElementById("time").value = idx;
    document.getElementById("time").setAttribute("aria-valuetext", `${dayF.format(t)}, ${hourF.format(t)}`);
    document.querySelectorAll(".daybar button").forEach((b) => b.setAttribute("aria-pressed", b.textContent === dayF.format(t)));
    const box = document.getElementById("swells");
    box.innerHTML = f.swells.length ? f.swells.map((s, i) => `
      <button class="swell-row" data-s="${i}" aria-pressed="${i === only}" style="--c:var(--p${band(s.tp_s)})">
        <svg viewBox="-12 -12 24 24" width="34" height="34" aria-hidden="true"><path transform="rotate(${s.dir + 180})" d="M0,-11 L7,1 L2.2,1 L2.2,11 L-2.2,11 L-2.2,1 L-7,1 Z" fill="var(--c)"/></svg>
        <span><b>From the ${compass(s.dir)}</b> <span class="muted">${s.dir}°</span><br>${fmt(s.hs_m * FT, 1)} ft at ${fmt(s.tp_s)} s</span>
      </button>`).join("") + `<p class="note">${only >= 0 ? "Showing one swell. Click it again to show all." : "Click a swell to show only that one."}</p>`
      : `<p class="muted">No swell over half a foot at this time.</p>`;
  }

  // ---------- controls ----------
  const play = document.getElementById("play");
  const stop = () => { clearInterval(view.timer); view.timer = null; play.textContent = "Play"; };
  const go = (i) => { idx = i; draw(); };
  document.getElementById("time").addEventListener("input", (e) => { stop(); go(Number(e.target.value)); });
  document.querySelector(".daybar").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { stop(); go(Number(b.dataset.i)); } });
  play.addEventListener("click", () => {
    if (view.timer) return stop();
    play.textContent = "Pause";
    view.timer = setInterval(() => go((idx + 1) % frames.length), 700);
  });
  document.getElementById("swells").addEventListener("click", (e) => {
    const b = e.target.closest("[data-s]");
    if (!b) return;
    view.only = b.getAttribute("aria-pressed") === "true" ? null : frames[idx].swells[b.dataset.s];
    draw();
    document.querySelector(`[data-s="${b.dataset.s}"]`)?.focus();
  });
  draw();

  // Shading is an extra: the map is already usable, and stays so if this fails.
  try {
    view.heights ??= await getJSON("/api/swell-map/heights");
  } catch (e) {
    console.info(`No height shading: ${e.message}`);
    return;
  }
  if (token !== view.token) return;
  showHeightLegend();
  draw();
}
