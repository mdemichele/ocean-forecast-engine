import { timeChart, el, arrow, arrowHTML, polarSpectrum, niceMax, resetCharts, hideTooltip } from "./charts.js";
import { renderSwellMap, disposeSwellMap } from "./map.js";
import { renderDiveMap, disposeDiveMap } from "./divemap.js";
import { renderDiveLog } from "./divelog.js";

const app = document.getElementById("app");
const state = {
  scale: localStorage.getItem("scale") || "face",
  theme: localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  cache: new Map(),
  spots: null,
  selectedDay: null,
};

const MODEL_NAMES = {
  ecmwf_wam025: "ECMWF WAM 0.25°", ecmwf_wam: "ECMWF WAM", ncep_gfswave016: "NOAA WW3 0.16°",
  ncep_gfswave025: "NOAA WW3 0.25°", meteofrance_wave: "Météo-France MFWAM", dwd_ewam: "DWD EWAM",
};
const MODEL_ORDER = Object.keys(MODEL_NAMES);
const SWELL_TYPES = ["swell_1", "swell_2", "swell_3", "wind_wave"];
const SWELL_NAMES = { swell_1: "Primary swell", swell_2: "Secondary swell", swell_3: "Tertiary swell", wind_wave: "Wind sea" };
const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

// ---------- helpers ----------
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const compass = (d) => (d == null ? "–" : COMPASS[Math.round(((d % 360) + 360) % 360 / 22.5) % 16]);
const ms = (iso) => Date.parse(iso);
const esc = (v) => String(v).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const fmt = (v, d = 0) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d));

function ratingIndex(score, label) {
  if (label === "Flat" || score < 0.5) return 0;
  if (score < 2.5) return 1;
  if (score < 4.5) return 2;
  if (score < 6.5) return 3;
  if (score < 8.5) return 4;
  return 5;
}
const ratingColor = (r) => `var(--r${ratingIndex(r.score, r.label)})`;
function chip(r) {
  const i = ratingIndex(r.score, r.label);
  const ink = i >= 3 ? "var(--r-ink-dark)" : "var(--r-ink-light)";
  return `<span class="chip" style="background:var(--r${i});color:${ink}">${r.label}</span>`;
}
function windStatus(w) {
  if (!w) return "warning";
  if (w.score >= 0.8) return "good";
  if (w.score >= 0.6) return "warning";
  if (w.score >= 0.4) return "serious";
  return "critical";
}
const relHTML = (w) => (w ? `<span class="rel ${windStatus(w)}">${w.relation}</span>` : "–");

function surfRange(s) {
  const lo = state.scale === "face" ? s.face_ft_min : s.hawaiian_ft_min;
  const hi = state.scale === "face" ? s.face_ft_max : s.hawaiian_ft_max;
  if (hi < 1) return "Flat";
  const a = Math.max(0, Math.round(lo)), b = Math.max(a + 1, Math.round(hi));
  return `${a}–${b}<small> ft</small>`;
}
const surfMax = (s) => (state.scale === "face" ? s.face_ft_max : s.hawaiian_ft_max);
const surfMin = (s) => (state.scale === "face" ? s.face_ft_min : s.hawaiian_ft_min);

function tzFmt(tz, opts) { return new Intl.DateTimeFormat("en-US", { timeZone: tz, ...opts }); }
function localParts(tz, t) {
  const p = Object.fromEntries(tzFmt(tz, { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hour12: false }).formatToParts(new Date(t)).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, hour: Number(p.hour) % 24 };
}

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
async function forecast(id) {
  if (!state.cache.has(id)) state.cache.set(id, getJSON(`/api/forecast/${id}`).catch((e) => { state.cache.delete(id); throw e; }));
  return state.cache.get(id);
}
async function spots() {
  if (!state.spots) state.spots = await getJSON("/api/spots");
  return state.spots;
}

// ---------- routing ----------
function route() {
  hideTooltip();
  resetCharts();
  disposeSwellMap();
  disposeDiveMap();
  const m = location.pathname.match(/^\/spot\/([\w-]+)/);
  const bd = location.pathname.match(/^\/breakdown(?:\/([\w-]+))?\/?$/);
  const onMap = location.pathname === "/", onDives = location.pathname === "/dives", onLog = location.pathname === "/log";
  // Map heights are open-ocean and the breakdown describes sizes in words, so the face/Hawaiian switch does not apply.
  document.getElementById("scale-seg").hidden = onMap || onDives || onLog || !!bd;
  const page = onMap ? "map" : onDives ? "dives" : onLog ? "log" : bd ? "breakdown" : "spots";
  document.querySelectorAll("[data-nav]").forEach((a) => {
    if (a.dataset.nav === page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  if (bd) renderBreakdown(bd[1]);
  else if (m) renderSpot(m[1]);
  else if (onDives) renderDiveMap(app, { getJSON, compass, fmt, tzFmt, esc });
  else if (onLog) renderDiveLog(app, { tzFmt, esc });
  else if (onMap) renderSwellMap(app, { spots, getJSON, compass, fmt, tzFmt, openSpot: (id) => { history.pushState({}, "", `/spot/${id}`); route(); window.scrollTo(0, 0); } });
  else renderHome();
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-link]");
  if (a && !e.metaKey && !e.ctrlKey) { e.preventDefault(); history.pushState({}, "", a.getAttribute("href")); route(); window.scrollTo(0, 0); }
});
window.addEventListener("popstate", route);

// ---------- controls ----------
function applyTheme() { document.documentElement.dataset.theme = state.theme; }
function syncScaleButtons() {
  document.querySelectorAll("[data-scale]").forEach((b) => b.setAttribute("aria-checked", b.dataset.scale === state.scale));
}
document.querySelectorAll("[data-scale]").forEach((b) => b.addEventListener("click", () => {
  state.scale = b.dataset.scale; localStorage.setItem("scale", state.scale); syncScaleButtons(); route();
}));
document.getElementById("theme").addEventListener("click", () => {
  state.theme = state.theme === "dark" ? "light" : "dark"; localStorage.setItem("theme", state.theme); applyTheme(); route();
});
let resizeTimer;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (location.pathname.startsWith("/spot/")) route(); }, 200); });

// ---------- home ----------
async function renderHome() {
  document.title = "All spots · Ocean Forecast Engine";
  let list;
  try { list = await spots(); } catch (e) { app.innerHTML = `<p class="error pad">Could not load spots: ${e.message}</p>`; return; }
  if (location.pathname !== "/spots") return;
  const islands = [...new Set(list.map((s) => s.island))];
  app.innerHTML = islands.map((isl) => `
    <section class="island">
      <h3>${isl}</h3>
      <div class="spot-grid">
        ${list.filter((s) => s.island === isl).map((s) => `
          <a class="spot-card" href="/spot/${s.id}" data-link id="card-${s.id}">
            <div class="row"><span class="name">${s.name}</span><span class="muted" style="font-size:12px">${s.region}</span></div>
            <div class="size muted">…</div>
            <div class="meta">Loading forecast</div>
            <div class="minibar"></div>
          </a>`).join("")}
      </div>
    </section>`).join("");

  // Fetch with limited concurrency.
  const queue = [...list];
  const worker = async () => {
    while (queue.length) {
      const s = queue.shift();
      try { fillCard(s, await forecast(s.id)); }
      catch (e) { const c = document.getElementById(`card-${s.id}`); if (c) c.querySelector(".meta").innerHTML = `<span class="error">Unavailable</span>`; }
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
}

function fillCard(spot, f) {
  const card = document.getElementById(`card-${spot.id}`);
  if (!card || !f.hours.length) return;
  const h = f.hours[0];
  const prim = h.swells[0];
  card.querySelector(".size").classList.remove("muted");
  card.querySelector(".size").innerHTML = `${surfRange(h.surf)} <span style="vertical-align:4px">${chip(h.rating)}</span>`;
  card.querySelector(".meta").innerHTML = [
    prim ? `${fmt(prim.hs_m * 3.28084, 1)} ft @ ${fmt(prim.tp_s)}s ${compass(prim.dir)}` : "No swell",
    h.wind ? `${fmt(h.wind.speed_kn)} kt ${compass(h.wind.dir)} · ${h.wind.relation}` : "",
  ].filter(Boolean).join(" · ");
  const days = f.days.slice(0, 10);
  const mx = Math.max(...days.map((d) => (state.scale === "face" ? d.face_ft_max : d.face_ft_max / 2)), 1);
  card.querySelector(".minibar").innerHTML = days.map((d) => {
    const v = state.scale === "face" ? d.face_ft_max : d.face_ft_max / 2;
    return `<span title="${d.date}: ${d.best.label}" style="height:${Math.max(8, (v / mx) * 100)}%;background:${ratingColor(d.best)}"></span>`;
  }).join("");
}

// ---------- spot ----------
async function renderSpot(id) {
  app.innerHTML = `<p class="muted pad">Running ensemble forecast…</p>`;
  let f;
  try { f = await forecast(id); } catch (e) { if (location.pathname !== `/spot/${id}`) return; app.innerHTML = `<p class="error pad">Forecast unavailable: ${e.message}</p>`; return; }
  if (location.pathname !== `/spot/${id}`) return;
  const s = f.spot, tz = s.tz;
  document.title = `${s.name} · Ocean Forecast Engine`;
  const hours = f.hours;
  const times = hours.map((h) => ms(h.time));
  if (!state.selectedDay || !f.days.some((d) => d.date === state.selectedDay) || state.selectedSpot !== id) {
    state.selectedDay = f.days[0]?.date; state.selectedSpot = id;
  }

  const now = hours[0];
  const nextTides = f.tides.filter((t) => ms(t.time) > Date.now()).slice(0, 2);
  const timeF = tzFmt(tz, { hour: "numeric", minute: "2-digit" });
  const buoy = f.buoy;

  app.innerHTML = `
    <div class="spot-head">
      <div>
        <div class="crumbs"><a href="/spots" data-link>All spots</a> · ${s.island} · ${s.region}</div>
        <h1>${s.name}</h1>
        <a class="bd-link" href="/breakdown/${s.id}" data-link>Read the plain-English breakdown →</a>
      </div>
      <div class="muted" style="font-size:12px">Updated ${tzFmt(tz, { weekday: "short", hour: "numeric", minute: "2-digit" }).format(new Date(f.generated_at))} · faces ${s.facing}° · ${s.break_type}</div>
    </div>
    <div class="tiles">
      <div class="tile"><div class="label">Surf now (${state.scale === "face" ? "face" : "Hawaiian"})</div>
        <div class="value">${surfRange(now.surf)}</div><div class="sub">${chip(now.rating)} ${fmt(now.rating.score, 1)}/10</div></div>
      <div class="tile"><div class="label">Primary swell</div>
        ${now.swells[0] ? `<div class="value">${fmt(now.swells[0].hs_m * 3.28084, 1)}<small> ft</small> ${fmt(now.swells[0].tp_s)}<small> s</small></div>
        <div class="sub">${arrowHTML(now.swells[0].dir)} ${compass(now.swells[0].dir)} ${fmt(now.swells[0].dir)}° · exposure ${fmt(now.swells[0].exposure * 100)}%</div>` : `<div class="value">–</div>`}</div>
      <div class="tile"><div class="label">Wind</div>
        ${now.wind ? `<div class="value">${fmt(now.wind.speed_kn)}<small> kt</small> ${arrowHTML(now.wind.dir)}<small>${compass(now.wind.dir)}</small></div>
        <div class="sub">${relHTML(now.wind)} · gusts ${fmt(now.wind.gust_kn)} kt</div>` : `<div class="value">–</div>`}</div>
      <div class="tile"><div class="label">Tide</div>
        ${now.tide ? `<div class="value">${fmt(now.tide.ft, 1)}<small> ft ${now.tide.trend}</small></div>
        <div class="sub">${nextTides.map((t) => `${t.type === "H" ? "High" : "Low"} ${timeF.format(new Date(t.time))} (${fmt(t.ft, 1)} ft)`).join(" · ")}</div>` : `<div class="value">–</div>`}</div>
      <div class="tile"><div class="label">Water temp</div>
        <div class="value">${now.sst_c != null ? fmt(now.sst_c * 9 / 5 + 32) : buoy?.latest?.wtmp_c != null ? fmt(buoy.latest.wtmp_c * 9 / 5 + 32) : "–"}<small> °F</small></div>
        <div class="sub">Wave power ${fmt(now.power_kw_m)} kW/m</div></div>
      <div class="tile"><div class="label">Buoy ${buoy ? buoy.id : "–"}</div>
        ${buoy?.latest ? `<div class="value">${fmt(buoy.latest.hs_m * 3.28084, 1)}<small> ft</small> ${fmt(buoy.latest.tp_s)}<small> s</small></div>
        <div class="sub">${arrowHTML(buoy.latest.dir)} ${compass(buoy.latest.dir)} · ${timeF.format(new Date(buoy.latest.time))}</div>` : `<div class="value">–</div><div class="sub">No nearby buoy</div>`}</div>
    </div>

    <section class="panel">
      <div class="days" id="days"></div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Surf height (${state.scale === "face" ? "wave face" : "Hawaiian scale"}, ft)</h2>
        <div class="legend">${["Flat", "Poor", "Poor–Fair", "Fair–Good", "Good", "Epic"].map((l, i) => `<span><i style="background:var(--r${i})"></i>${l}</span>`).join("")}</div></div>
      <div class="chart" id="c-surf"></div>
      <div class="note">Bars show the set-wave height; the notch marks the average (significant) breaking height. Shaded columns are night.</div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Swell components (deep water, ft)</h2>
        <div class="legend">${SWELL_TYPES.map((t, i) => `<span><i class="line" style="background:var(--series-${i + 1})"></i>${SWELL_NAMES[t]}</span>`).join("")}</div></div>
      <div class="chart" id="c-swell"></div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Wind (kt), multi-model ensemble</h2>
        <div class="legend"><span><i class="line" style="background:var(--series-1)"></i>Speed</span><span><i class="line" style="background:var(--text-secondary)"></i>Gusts</span>
        <span class="rel good">offshore / light</span><span class="rel warning">cross</span><span class="rel serious">cross-onshore</span><span class="rel critical">onshore</span></div></div>
      <div class="chart" id="c-wind"></div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Tide (ft, MLLW)</h2><span class="muted" style="font-size:12px">NOAA station ${s.tide_station}</span></div>
      <div class="chart" id="c-tide"></div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2 id="table-title">Hourly detail</h2></div>
      <div class="table-wrap" id="hourly"></div>
    </section>

    <div class="two-col">
      <section class="panel">
        <div class="panel-head"><h2>Model ensemble vs. buoy (Hs, ft)</h2></div>
        <div class="legend" id="plume-legend"></div>
        <div class="chart" id="c-plume"></div>
        <div class="table-wrap" id="skill"></div>
      </section>
      <section class="panel">
        <div class="panel-head"><h2>Buoy ${buoy ? buoy.id : ""} spectral analysis</h2>
          <span class="muted" style="font-size:12px">${buoy?.spectrum_time ? tzFmt(tz, { weekday: "short", hour: "numeric", minute: "2-digit" }).format(new Date(buoy.spectrum_time)) : ""}</span></div>
        <div id="buoy"></div>
      </section>
    </div>

    <section class="panel">
      <details><summary>How this forecast is made</summary>${methodology()}</details>
    </section>`;

  // Day bands & night shading shared by all time charts.
  const bands = [];
  let cur = null;
  hours.forEach((h, i) => {
    const d = localParts(tz, times[i]).date;
    if (!cur || cur.date !== d) {
      if (cur) cur.end = times[i];
      cur = { date: d, start: times[i] };
      bands.push(cur);
    }
  });
  if (cur) cur.end = times[times.length - 1];
  const dayLabel = (d) => tzFmt("UTC", { weekday: "short", day: "numeric" }).format(new Date(d + "T12:00Z"));
  const dayBands = () => bands.map((b) => ({ ...b, label: dayLabel(b.date), selected: b.date === state.selectedDay }));
  const shade = [];
  for (let i = 0; i < f.sun.length; i++) {
    const set = ms(f.sun[i].sunset), rise = f.sun[i + 1] ? ms(f.sun[i + 1].sunrise) : set + 13 * 3600e3;
    shade.push({ start: set, end: rise });
    if (i === 0) shade.push({ start: ms(f.sun[0].sunrise) - 11 * 3600e3, end: ms(f.sun[0].sunrise) });
  }
  const selectByIndex = (i) => { state.selectedDay = localParts(tz, times[i]).date; drawAll(); };

  const tipHead = (i) => `<div class="tt-title">${tzFmt(tz, { weekday: "short", month: "short", day: "numeric", hour: "numeric" }).format(new Date(times[i]))}</div>`;
  const row = (k, v) => `<div class="tt-row"><span class="muted">${k}</span><span>${v}</span></div>`;

  function drawDays() {
    const box = document.getElementById("days");
    box.innerHTML = f.days.map((d) => `
      <button class="day" data-date="${d.date}" aria-pressed="${d.date === state.selectedDay}">
        <div class="dname">${dayLabel(d.date)}</div>
        <div class="dsize">${state.scale === "face" ? `${Math.round(d.face_ft_min)}–${Math.max(Math.round(d.face_ft_min) + 1, Math.round(d.face_ft_max))}` : `${Math.round(d.face_ft_min / 2)}–${Math.max(Math.round(d.face_ft_min / 2) + 1, Math.round(d.face_ft_max / 2))}`}<small class="muted"> ft</small></div>
        <div class="muted" style="font-size:11px">${d.best.label}</div>
        <div class="ampm">${["am", "pm"].map((k) => `<span title="${k.toUpperCase()}: ${d[k]?.label || "–"}" style="background:${d[k] ? ratingColor(d[k]) : "var(--r0)"}"></span>`).join("")}</div>
      </button>`).join("");
    box.querySelectorAll(".day").forEach((b) => b.addEventListener("click", () => { state.selectedDay = b.dataset.date; drawAll(); }));
  }

  function drawSurf() {
    const ymax = niceMax(Math.max(...hours.map((h) => surfMax(h.surf)), 2));
    const step = 3;
    timeChart(document.getElementById("c-surf"), {
      times, yMax: ymax, height: 210, dayBands: dayBands(), shade, label: "Surf height forecast",
      onClick: selectByIndex,
      draw: ({ x, y, g }) => {
        const bw = Math.max(2, (x(times[0] + step * 3600e3) - x(times[0])) - 2);
        for (let i = 0; i < hours.length; i += step) {
          const h = hours[i], top = y(surfMax(h.surf)), base = y(0);
          if (base - top < 0.5) continue;
          const r = Math.min(4, bw / 2);
          const x0 = x(times[i]) - bw / 2;
          el("path", { d: `M${x0},${base} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + bw - r} Q${x0 + bw},${top} ${x0 + bw},${top + r} V${base} Z`, fill: ratingColor(h.rating) }, g);
          el("line", { x1: x0, x2: x0 + bw, y1: y(surfMin(h.surf)), y2: y(surfMin(h.surf)), stroke: "var(--surface-1)", "stroke-width": 2 }, g);
        }
      },
      tip: (i) => {
        const h = hours[i];
        return tipHead(i) + row("Surf", surfRange(h.surf).replace(/<[^>]+>/g, "") + " ft") + row("Rating", `${h.rating.label} (${fmt(h.rating.score, 1)})`)
          + h.swells.slice(0, 3).map((p) => row(SWELL_NAMES[p.type], `${fmt(p.hs_m * 3.28084, 1)} ft ${fmt(p.tp_s)}s ${compass(p.dir)}`)).join("")
          + (h.wind ? row("Wind", `${fmt(h.wind.speed_kn)} kt ${compass(h.wind.dir)} ${h.wind.relation}`) : "")
          + (h.tide ? row("Tide", `${fmt(h.tide.ft, 1)} ft ${h.tide.trend}`) : "");
      },
    });
  }

  function drawSwell() {
    const ser = SWELL_TYPES.map((t) => hours.map((h) => { const p = h.swells.find((q) => q.type === t); return p ? p.hs_m * 3.28084 : null; }));
    const ymax = niceMax(Math.max(...ser.flat().filter((v) => v != null), 2));
    timeChart(document.getElementById("c-swell"), {
      times, yMax: ymax, height: 190, dayBands: dayBands(), shade, label: "Swell partitions", onClick: selectByIndex,
      draw: ({ x, y, g }) => {
        ser.forEach((vals, k) => {
          let d = "", pen = false;
          vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(times[i]).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
          el("path", { d, fill: "none", stroke: `var(--series-${k + 1})`, "stroke-width": 2, "stroke-linejoin": "round" }, g);
        });
        // Direction arrows for the primary (most surf-producing) swell every 12 h.
        for (let i = 0; i < hours.length; i += 12) {
          const p = hours[i].swells[0];
          if (p) arrow(g, x(times[i]), 32, p.dir, 7);
        }
      },
      tip: (i) => tipHead(i) + hours[i].swells.map((p) =>
        row(`<span class="swatch" style="display:inline-block;width:8px;height:8px;border-radius:2px;background:var(--series-${SWELL_TYPES.indexOf(p.type) + 1})"></span> ${SWELL_NAMES[p.type]}`,
          `${fmt(p.hs_m * 3.28084, 1)} ft ${fmt(p.tp_s)}s ${compass(p.dir)} → ${fmt(state.scale === "face" ? p.face_ft : p.face_ft / 2, 1)} ft`)).join("")
        + `<div class="note">Partition source: ${MODEL_NAMES[hours[i].partition_model] || "–"}</div>`,
    });
  }

  function drawWind() {
    const sp = hours.map((h) => h.wind?.speed_kn ?? null), gu = hours.map((h) => h.wind?.gust_kn ?? null);
    const ymax = niceMax(Math.max(...gu.filter((v) => v != null), ...sp.filter((v) => v != null), 10));
    timeChart(document.getElementById("c-wind"), {
      times, yMax: ymax, height: 180, dayBands: dayBands(), shade, label: "Wind forecast", onClick: selectByIndex,
      draw: ({ x, y, g }) => {
        const line = (vals, attrs) => {
          let d = "", pen = false;
          vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(times[i]).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
          el("path", { d, fill: "none", "stroke-width": 2, "stroke-linejoin": "round", ...attrs }, g);
        };
        line(gu, { stroke: "var(--text-secondary)", "stroke-dasharray": "3 3", "stroke-width": 1.5 });
        line(sp, { stroke: "var(--series-1)" });
        for (let i = 0; i < hours.length; i += 6) {
          const w = hours[i].wind; if (!w) continue;
          const a = arrow(g, x(times[i]), 32, w.dir, 7, "");
          a.querySelector("path").setAttribute("fill", `var(--${windStatus(w)})`);
        }
      },
      tip: (i) => { const w = hours[i].wind; return w ? tipHead(i) + row("Wind", `${fmt(w.speed_kn)} kt ${compass(w.dir)} (${fmt(w.dir)}°)`) + row("Gusts", `${fmt(w.gust_kn)} kt`) + row("Relation", relHTML(w)) + row("Model spread", `±${fmt(w.spread_kn, 1)} kt (${w.n_members} models)`) : null; },
    });
  }

  function drawTide() {
    const tv = hours.map((h) => h.tide?.ft ?? null);
    const valid = tv.filter((v) => v != null);
    if (!valid.length) { document.getElementById("c-tide").innerHTML = `<p class="muted">No tide data.</p>`; return; }
    const ymin = Math.floor(Math.min(...valid, 0)), ymax = Math.ceil(Math.max(...valid));
    const sel = bands.find((b) => b.date === state.selectedDay);
    timeChart(document.getElementById("c-tide"), {
      times, yMin: ymin, yMax: Math.max(ymax, ymin + 1), height: 150, dayBands: dayBands(), shade, label: "Tide", onClick: selectByIndex, ticks: 2,
      draw: ({ x, y, g, W, m }) => {
        let d = "", pen = false, first = null, last = null;
        tv.forEach((v, i) => { if (v == null) return; d += `${pen ? "L" : "M"}${x(times[i]).toFixed(1)},${y(v).toFixed(1)}`; pen = true; first ??= i; last = i; });
        el("path", { d: d + `L${x(times[last])},${y(ymin)} L${x(times[first])},${y(ymin)} Z`, fill: "var(--series-1)", opacity: 0.12 }, g);
        el("path", { d, fill: "none", stroke: "var(--series-1)", "stroke-width": 2 }, g);
        if (sel) for (const t of f.tides) {
          const tt = ms(t.time); if (tt < sel.start || tt > sel.end) continue;
          el("circle", { cx: x(tt), cy: y(t.ft), r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }, g);
          const nearLeft = x(tt) - m.l < 45, nearRight = W - m.r - x(tt) < 45;
          const lab = el("text", { x: x(tt), y: y(t.ft) + (t.type === "H" ? -9 : 16), class: "axis-label", "text-anchor": nearLeft ? "start" : nearRight ? "end" : "middle" }, g);
          lab.textContent = `${timeF.format(new Date(tt))} ${fmt(t.ft, 1)}`;
        }
      },
      tip: (i) => hours[i].tide ? tipHead(i) + row("Tide", `${fmt(hours[i].tide.ft, 2)} ft`) + row("Trend", hours[i].tide.trend) : null,
    });
  }

  function drawTable() {
    const rows = hours.map((h, i) => ({ h, i })).filter(({ i }) => localParts(tz, times[i]).date === state.selectedDay);
    document.getElementById("table-title").textContent = `Hourly detail · ${dayLabel(state.selectedDay)}`;
    const hourF = tzFmt(tz, { hour: "numeric" });
    document.getElementById("hourly").innerHTML = `<table>
      <thead><tr><th>Time</th><th>Surf</th><th>Rating</th><th>Swells (ft · s · dir)</th><th>Wind</th><th></th><th>Tide</th></tr></thead>
      <tbody>${rows.map(({ h, i }) => `<tr>
        <td>${hourF.format(new Date(times[i]))}</td>
        <td><b>${surfRange(h.surf)}</b></td>
        <td>${chip(h.rating)}</td>
        <td>${h.swells.slice(0, 3).map((p) => `<span class="swell-cell"><span class="swatch" style="background:var(--series-${SWELL_TYPES.indexOf(p.type) + 1})"></span>${fmt(p.hs_m * 3.28084, 1)} · ${fmt(p.tp_s)} · ${arrowHTML(p.dir)}${compass(p.dir)}</span>`).join("")}</td>
        <td>${h.wind ? `${fmt(h.wind.speed_kn)}–${fmt(h.wind.gust_kn)} kt ${arrowHTML(h.wind.dir)} ${compass(h.wind.dir)}` : "–"}</td>
        <td>${relHTML(h.wind)}</td>
        <td>${h.tide ? `${fmt(h.tide.ft, 1)} ft ${h.tide.trend === "rising" ? "↑" : "↓"}` : "–"}</td>
      </tr>`).join("")}</tbody></table>`;
  }

  function drawPlume() {
    const v = f.ensemble.verification;
    const vt = v.times.map(ms);
    const models = MODEL_ORDER.filter((m) => v.members[m]);
    const obs = Object.entries(v.obs).map(([t, val]) => [ms(t), val]);
    // Ensemble mean (forecast part) from hours.
    const all = [...models.flatMap((m) => v.members[m]), ...obs.map((o) => o[1])].filter((x) => x != null).map((x) => x * 3.28084);
    const ymax = niceMax(Math.max(...all, 3));
    document.getElementById("plume-legend").innerHTML = models.map((m) =>
      `<span><i class="line" style="background:var(--series-${MODEL_ORDER.indexOf(m) + 1})"></i>${MODEL_NAMES[m]}${f.ensemble.stats[m]?.rejected ? " (rejected)" : ""}</span>`).join("")
      + `<span><i class="line" style="background:var(--text-primary);height:3px"></i>Ensemble</span>${obs.length ? `<span><i class="dot" style="background:var(--text-primary)"></i>Buoy</span>` : ""}`;
    const nowT = Date.now();
    timeChart(document.getElementById("c-plume"), {
      times: vt, yMax: ymax, height: 220, label: "Model plume vs buoy",
      draw: ({ x, y, g, H, m }) => {
        el("line", { x1: x(nowT), x2: x(nowT), y1: m.t, y2: H - m.b, stroke: "var(--text-secondary)", "stroke-width": 1 }, g);
        const lab = el("text", { x: x(nowT) + 4, y: m.t + 10, class: "axis-label" }, g); lab.textContent = "now";
        models.forEach((mm) => {
          let d = "", pen = false;
          v.members[mm].forEach((val, i) => { if (val == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(vt[i]).toFixed(1)},${y(val * 3.28084).toFixed(1)}`; pen = true; });
          el("path", { d, fill: "none", stroke: `var(--series-${MODEL_ORDER.indexOf(mm) + 1})`, "stroke-width": 1.5, opacity: 0.85 }, g);
        });
        // Uncertainty band + mean (forecast period).
        const up = hours.map((h, i) => `${x(times[i]).toFixed(1)},${y(h.hs_hi_m * 3.28084).toFixed(1)}`);
        const dn = hours.map((h, i) => `${x(times[i]).toFixed(1)},${y(h.hs_lo_m * 3.28084).toFixed(1)}`).reverse();
        el("path", { d: `M${up.join("L")}L${dn.join("L")}Z`, fill: "var(--text-primary)", opacity: 0.08 }, g);
        el("path", { d: "M" + hours.map((h, i) => `${x(times[i]).toFixed(1)},${y(h.hs_m * 3.28084).toFixed(1)}`).join("L"), fill: "none", stroke: "var(--text-primary)", "stroke-width": 2.5 }, g);
        obs.forEach(([t, val]) => el("circle", { cx: x(t), cy: y(val * 3.28084), r: 2.2, fill: "var(--text-primary)" }, g));
      },
      tip: (i) => {
        const t = vt[i];
        const hi = hours.findIndex((h) => ms(h.time) === t);
        const ob = v.obs[v.times[i]];
        return tipHead2(t) + models.map((mm) => v.members[mm][i] != null ? row(MODEL_NAMES[mm], `${fmt(v.members[mm][i] * 3.28084, 1)} ft`) : "").join("")
          + (hi >= 0 ? row("<b>Ensemble</b>", `<b>${fmt(hours[hi].hs_m * 3.28084, 1)} ft</b> (${fmt(hours[hi].hs_lo_m * 3.28084, 1)}–${fmt(hours[hi].hs_hi_m * 3.28084, 1)})`) : "")
          + (ob != null ? row("Buoy", `${fmt(ob * 3.28084, 1)} ft`) : "");
      },
    });
    const st = f.ensemble.stats;
    document.getElementById("skill").innerHTML = `<table style="margin-top:10px">
      <thead><tr><th>Model</th><th>n</th><th>Bias</th><th>RMSE raw → corrected</th><th>Weight</th></tr></thead>
      <tbody>${models.map((mm) => `<tr><td><span class="swatch" style="background:var(--series-${MODEL_ORDER.indexOf(mm) + 1})"></span>${MODEL_NAMES[mm]}</td>
        <td>${st[mm].n}</td><td>${st[mm].mean_error != null ? (st[mm].mean_error > 0 ? "+" : "") + fmt(st[mm].mean_error * 3.28084, 1) + " ft" : "–"}</td>
        <td>${st[mm].rmse_raw != null ? `${fmt(st[mm].rmse_raw * 3.28084, 1)} → ${fmt(st[mm].rmse_corrected * 3.28084, 1)} ft` : "unverified"}</td>
        <td>${st[mm].rejected ? "rejected (QC)" : fmt(st[mm].weight * 100) + "%"}</td></tr>`).join("")}</tbody></table>
      <div class="note">${f.ensemble.nudge ? `Nowcast: latest buoy reading ${fmt(f.ensemble.nudge.obs_hs * 3.28084, 1)} ft blended into the first ~24 h (×${fmt(f.ensemble.nudge.ratio, 2)}).` : "No buoy observations: members equally weighted, no bias correction."}
      Grid point ${fmt(f.model_grid.lat, 2)}, ${fmt(f.model_grid.lon, 2)}.</div>`;
  }
  const tipHead2 = (t) => `<div class="tt-title">${tzFmt(tz, { weekday: "short", month: "short", day: "numeric", hour: "numeric" }).format(new Date(t))}</div>`;

  function drawBuoy() {
    const box = document.getElementById("buoy");
    if (!buoy) { box.innerHTML = `<p class="muted">This spot has no nearby directional buoy configured.</p>`; return; }
    if (!buoy.spectrum) { box.innerHTML = `<p class="muted">No recent spectral data from buoy ${buoy.id}.</p>`; return; }
    box.innerHTML = `<div class="buoy-wrap"><div id="polar" style="margin:0 auto"></div><div class="table-wrap" style="flex:1 1 100%">
      <table><thead><tr><th>Observed train</th><th>Height</th><th>Period</th><th>Dir</th><th>Spread</th></tr></thead>
      <tbody>${buoy.partitions.map((p, k) => `<tr><td>${k + 1}${p.tp >= 9 ? " · swell" : " · wind sea"}</td><td>${fmt(p.hs * 3.28084, 1)} ft</td><td>${fmt(p.tp, 1)} s</td>
        <td>${arrowHTML(p.dir)} ${compass(p.dir)} ${fmt(p.dir)}°</td><td>±${fmt(p.spread)}°</td></tr>`).join("")}</tbody></table>
      <div class="note">Directional spectrum reconstructed with the Maximum Entropy Method from the buoy's Fourier coefficients, then split into individual wave trains by watershed partitioning. Polar plot: direction waves come from; radius = period (longer period outward); darker = more energy.</div>
    </div></div>`;
    polarSpectrum(document.getElementById("polar"), buoy.spectrum, { size: 260 });
  }

  function drawAll() {
    resetCharts();
    drawDays(); drawSurf(); drawSwell(); drawWind(); drawTide(); drawTable();
  }
  drawAll(); drawPlume(); drawBuoy();
}

// ---------- plain-English breakdown ----------
const breakdownCache = new Map();
async function renderBreakdown(id) {
  let list;
  try { list = await spots(); } catch (e) { app.innerHTML = `<p class="error pad">Could not load spots: ${e.message}</p>`; return; }
  let last = null;
  try { last = localStorage.getItem("breakdownSpot"); } catch {}
  if (!id || !list.some((s) => s.id === id)) {
    id = list.some((s) => s.id === last) ? last : list[0].id;
    history.replaceState({}, "", `/breakdown/${id}`);
  }
  try { localStorage.setItem("breakdownSpot", id); } catch {}
  const path = `/breakdown/${id}`;
  const spot = list.find((s) => s.id === id);
  document.title = `${spot.name} breakdown · Ocean Forecast Engine`;
  const islands = [...new Set(list.map((s) => s.island))];
  const picker = `<label class="bd-pick"><span class="muted">Spot</span>
    <select id="bd-spot">${islands.map((isl) => `<optgroup label="${esc(isl)}">${list.filter((s) => s.island === isl).map((s) =>
      `<option value="${s.id}"${s.id === id ? " selected" : ""}>${esc(s.name)}</option>`).join("")}</optgroup>`).join("")}</select></label>`;
  const head = `<div class="spot-head">
      <div><div class="crumbs">Plain-English breakdown · ${esc(spot.island)} · ${esc(spot.region)}</div><h1>${esc(spot.name)}</h1></div>
      ${picker}
    </div>`;
  app.innerHTML = head + `<p class="muted pad">Reading the forecast…</p>`;
  const bindPicker = () => document.getElementById("bd-spot").addEventListener("change", (e) => {
    history.pushState({}, "", `/breakdown/${e.target.value}`); route();
  });
  bindPicker();

  if (!breakdownCache.has(id)) breakdownCache.set(id, getJSON(`/api/breakdown/${id}`).catch((e) => { breakdownCache.delete(id); throw e; }));
  let b;
  try { b = await breakdownCache.get(id); } catch (e) {
    if (location.pathname !== path) return;
    app.innerHTML = head + `<p class="error pad">Breakdown unavailable: ${esc(e.message)}</p>`; bindPicker(); return;
  }
  if (location.pathname !== path) return;
  const tz = spot.tz;
  const updated = tzFmt(tz, { weekday: "short", hour: "numeric", minute: "2-digit" }).format(new Date(b.generated_at));
  app.innerHTML = head + `
    <section class="panel bd-hero">
      ${b.label ? `<div>${chip({ score: b.score, label: b.label })}</div>` : ""}
      <h2 class="bd-headline">${esc(b.headline)}</h2>
      <p class="bd-summary">${esc(b.summary)}</p>
      ${b.best_window ? `<p class="bd-window"><span class="muted">Best window</span> <b>${esc(b.best_window.text)}</b></p>` : ""}
      <div class="muted bd-meta">Updated ${updated} · <a href="/spot/${id}" data-link>Full forecast and charts →</a></div>
    </section>
    <div class="bd-grid">
      ${b.sections.map((s) => `<section class="panel bd-section">
        <h2>${esc(s.title)}</h2>
        <ul>${s.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>
      </section>`).join("")}
    </div>
    ${b.outlook.length ? `<section class="panel">
      <h2>Next 7 days</h2>
      <div class="table-wrap"><table class="bd-week">
        <thead><tr><th>Day</th><th>Rating</th><th>Size</th><th>Best window</th></tr></thead>
        <tbody>${b.outlook.map((o) => `<tr><td><b>${esc(o.name)}</b></td><td>${chip(o)}</td><td>${esc(o.size)}</td><td>${esc(o.window || "–")}</td></tr>`).join("")}</tbody>
      </table></div>
    </section>` : ""}
    <p class="note">This is written automatically from the model forecast. Always check conditions in person before you paddle out.</p>`;
  bindPicker();
}

function methodology() {
  return `<div class="note" style="font-size:13px;line-height:1.6">
  <p><b>1. Multi-model wave guidance.</b> Spectral wave models from ECMWF (WAM), NOAA (WAVEWATCH III, 0.16° and 0.25°) and Météo-France (MFWAM)
  are sampled at a deep-water point off the break, with 3 days of hindcast.</p>
  <p><b>2. Buoy verification &amp; bias correction.</b> Each model's hindcast is paired with the nearest NDBC buoy. A multiplicative bias
  (least-squares ratio, shrunk toward 1) is removed and relaxes with lead time. Members that fail quality control are dropped.</p>
  <p><b>3. Skill-weighted ensemble.</b> Members are weighted by inverse corrected mean-square error. The uncertainty band combines member spread with verified error, growing with lead time.</p>
  <p><b>4. Nowcast blending.</b> The latest buoy reading nudges the first hours of the forecast (12 h e-folding) for a seamless obs→model transition.</p>
  <p><b>5. Swell partitions → surf.</b> Wind sea and up to 3 swell trains are rescaled to the ensemble energy, passed through the break's swell window and
  refraction/obliquity factor (integrated over directional spread), then broken with the Komar–Gaudiano (1979) breaker formula, which captures the
  period dependence of breaking height. Partitions combine in energy.</p>
  <p><b>6. Wind &amp; tide.</b> A wind ensemble of 8 global models including ECMWF's machine-learning AIFS, classified against the break's offshore direction.
  NOAA harmonic tide predictions, cosine-interpolated between highs and lows.</p>
  <p><b>7. Rating.</b> A weighted geometric mean of size (vs. the break's ideal range), wind quality, swell period and tide preference.</p>
  </div>`;
}

applyTheme();
syncScaleButtons();
route();
