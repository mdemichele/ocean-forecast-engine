// Maui dive map: good, fair or no-go at each site, hour by hour. Data: our own /api/dive-map.

const FT = 3.28084;
const EXTENT = [-156.98, 20.56, -156.2, 21.07];
const RATINGS = {
  good: { label: "Good", mark: "✓", color: "--good" },
  fair: { label: "Fair", mark: "~", color: "--warning" },
  no_go: { label: "No-go", mark: "✕", color: "--critical" },
};
const VIS = { clear: "Probably clear", mixed: "Probably mixed", murky: "Probably murky" };
// Long-term water sampling. Blues, not the rating colors, so it can't be read as good or no-go today.
const WATER = {
  murkiness: { label: "Murkiness", unit: "NTU", digits: 1 },
  nitrate: { label: "Nitrate", unit: "µg/L", digits: 0 },
  phosphorus: { label: "Phosphorus", unit: "µg/L", digits: 1 },
};
const LEVELS = { low: "Low", typical: "Middle", high: "High" };
const TRENDS = { rising: "Rising over the years", falling: "Falling over the years", none: "No clear trend" };
const view = { map: null, token: 0, time: null, site: null, data: null, loaded: 0 };

export function disposeDiveMap() {
  view.token++;
  view.map?.setTarget(null);
  view.map = null;
}

export async function renderDiveMap(app, { getJSON, compass, fmt, tzFmt, esc }) {
  const token = view.token;
  document.title = "Maui dive map · Ocean Forecast Engine";
  app.innerHTML = `<p class="muted pad">Checking the dive sites…</p>`;
  let ol, coast;
  try {
    const fresh = view.data && Date.now() - view.loaded < 10 * 60e3;
    [ol, coast, view.data] = await Promise.all([
      import("./vendor/ol.js"), getJSON("/static/geo/hawaii-coast.geojson"), fresh ? view.data : getJSON("/api/dive-map"),
    ]);
    if (!fresh) view.loaded = Date.now();
  } catch (e) {
    if (token === view.token) app.innerHTML = `<p class="error pad">Dive map unavailable: ${esc(e.message)}</p>`;
    return;
  }
  if (token !== view.token) return;

  const { sites, alerts, advisories, reports, tz, water_info: info } = view.data;
  const dayF = tzFmt(tz, { weekday: "short", month: "short", day: "numeric" });
  const hourF = tzFmt(tz, { hour: "numeric" });
  const hour = (t) => hourF.format(new Date(t));
  const times = [...new Set(sites.flatMap((s) => s.hours.map((h) => h.time)))].sort();
  const dateOf = Object.fromEntries(sites.flatMap((s) => s.hours.map((h) => [h.time, h.date])));
  const dates = [...new Set(times.map((t) => dateOf[t]))];
  const at = new Map(sites.map((s) => [s.id, new Map(s.hours.map((h) => [h.time, h]))]));
  if (!times.includes(view.time)) view.time = times[0];

  const { outlook } = view.data;
  const names = Object.fromEntries(sites.map((s) => [s.id, s.name]));
  app.innerHTML = `
    <div class="map-head"><h1>Maui dive map</h1><div id="when" class="when" aria-live="polite"></div></div>
    <div id="alerts">${alertHTML()}${advisoryHTML()}</div>
    ${outlookHTML()}
    <div class="map-layout dive-layout">
      <div>
        <div id="map" class="map" role="img" aria-label="Map of Maui dive sites marked good, fair or no-go. The list beside it has the same ratings as text."></div>
        <div class="timebar"><span class="muted" id="t0"></span><input id="time" type="range" min="0" aria-label="Time of day"><span class="muted" id="t1"></span></div>
        <div class="daybar">${dates.map((d) => `<button data-d="${d}">${dayF.format(new Date(times.find((t) => dateOf[t] === d)))}</button>`).join("")}</div>
        ${weekHTML()}
      </div>
      <aside class="panel map-side">
        <h2>Dive sites</h2>
        <div id="sites"></div>
        <p class="note">Boat reports are from the <a href="/log" data-link>dive log</a>. They show for two days and don't change the ratings.</p>
        <p class="note">A forecast guide, not a safety call. The limits are estimates that nobody has checked against real dives yet.
        Currents and boat traffic aren't included, and wind can be stronger than forecast near Māʻalaea and Molokini.
        Visibility is a guess from waves, wind and rain. Look before you get in, and never dive alone.</p>
        <p class="note">An open state water advisory makes the sites it covers no-go today and no better than fair after that.
        Stay out of brown water even without one. Check the <a href="https://health.hawaii.gov/cwb/">Clean Water Branch</a> and
        <a href="https://www.weather.gov/hfo/">NWS Honolulu</a>.</p>
      </aside>
      ${waterHTML()}
    </div>`;

  // ---------- week at a glance ----------
  function outlookHTML() {
    if (!outlook) return `<p class="outlook"><b>Every site is no-go for the whole forecast.</b></p>`;
    const o = outlook, day = tzFmt(tz, { weekday: "long", month: "short", day: "numeric" }).format(new Date(o.start)), n = o.sites.length;
    const lead = o.rating === "good" ? `${n} ${n === 1 ? "site looks" : "sites look"} good` : `Nothing looks good this week. ${n} ${n === 1 ? "site is" : "sites are"} fair`;
    return `<p class="outlook"><b>${lead} on ${day}.</b> ${n === 1 ? "Best time" : "Longest window"}: <button class="link" data-go="${o.site}" data-t="${o.start}">${esc(names[o.site])}, ${hour(o.start)} to ${hour(o.end)}</button>.${o.rating === "good" && !o.first_day ? " Nothing looks good before then." : ""}</p>`;
  }
  function weekHTML() {
    const short = (t) => hour(t).replace(" ", "").toLowerCase();
    const head = tzFmt(tz, { weekday: "short", day: "numeric" });
    const cell = (s, d) => {
      const b = s.best[d], hours = s.hours.filter((h) => h.date === d);
      if (!hours.length) return `<td class="muted">No data</td>`;
      const r = b ? RATINGS[b.rating] : RATINGS.no_go;
      const text = !b ? "None" : new Date(b.end) - new Date(b.start) === hours.length * 3600e3 ? "All day" : `${short(b.start)}–${short(b.end)}`;
      const said = `${s.name}, ${dayF.format(new Date(hours[0].time))}: ${b ? `${r.label.toLowerCase()} ${hour(b.start)} to ${hour(b.end)}` : "no-go all day"}`;
      return `<td><button class="week-cell ${b ? b.rating : "no_go"}" data-go="${s.id}" data-t="${b ? b.start : hours[0].time}" aria-label="${esc(said)}"><span>${r.mark}</span>${text}</button></td>`;
    };
    return `<section class="panel week" aria-labelledby="week-h"><h2 id="week-h">Best time each day</h2>
      <div class="table-wrap"><table><thead><tr><th scope="col">Site</th>${dates.map((d) => `<th scope="col">${head.format(new Date(times.find((t) => dateOf[t] === d)))}</th>`).join("")}</tr></thead>
      <tbody>${sites.map((s) => `<tr><th scope="row">${esc(s.name)}</th>${dates.map((d) => cell(s, d)).join("")}</tr>`).join("")}</tbody></table></div>
      <p class="note">Tap a time to see it on the map. ✓ good, ~ fair, ✕ no-go. Daylight hours only, and the last few days are the least certain.</p></section>`;
  }

  // ---------- reef water report card ----------
  function monthYear(d) { return new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(d)); }
  function levelTag(m) { return m.level ? `<span class="water-level ${m.level}">${LEVELS[m.level]}</span>` : `<span class="muted">Not enough samples</span>`; }
  function waterHTML() {
    const rows = sites.map((s) => `<tr><th scope="row">${esc(s.name)}</th>${s.water
      ? Object.keys(WATER).map((k) => `<td>${levelTag(s.water.measures[k])}</td>`).join("")
      : `<td colspan="3" class="muted">Not sampled</td>`}</tr>`).join("");
    return `<section class="panel water-card" aria-labelledby="water-h">
      <h2 id="water-h">Reef water report card</h2>
      <p>How the water at the nearest sampled beach compares with ${info.beaches_compared} Maui beaches since ${monthYear(info.since)}. Low is better for all three.</p>
      <div class="table-wrap"><table><thead><tr><th scope="col">Site</th>${Object.values(WATER).map((w) => `<th scope="col">${w.label}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
      <ul class="note">
        <li>Murky water often means mud or sand, which blocks light and can smother coral. Nitrate and phosphorus feed the seaweed that competes with coral. Fresh groundwater carries some of both naturally.</li>
        <li>This is not a swimming safety check. It doesn't cover bacteria, the last samples are from ${monthYear(info.last)}, and it doesn't change the ratings above.</li>
        <li>Volunteers sample knee-deep at the beach, so water over the reef can be different. High means high for Maui, not that it breaks a state limit.</li>
        <li>${info.phosphorus_results_left_out} phosphorus results from April 2024 are left out because they look like a lab calculation error.</li>
        <li>Data: <a href="https://doi.org/10.5281/zenodo.1173717">Hui O Ka Wai Ola</a>, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>, summarized here.</li>
      </ul></section>`;
  }
  function waterDetail(s) {
    if (!s.water) return `<div class="water-detail"><h3>Water over the years</h3><p class="muted">No beach near this site is sampled.</p></div>`;
    const w = s.water, first = +w.first.slice(0, 4), last = +w.last.slice(0, 4);
    const span = Array.from({ length: last - first + 1 }, (_, i) => first + i);
    return `<div class="water-detail"><h3>Water over the years</h3>
      <p class="muted">Sampled at ${esc(w.beach)}, ${fmt(w.km * 0.621371, 1)} mi away.</p>
      ${Object.entries(WATER).map(([k, d]) => {
        const m = w.measures[k], top = Math.max(...Object.values(m.years));
        const said = span.map((y) => `${y}: ${m.years[y] == null ? "no value" : fmt(m.years[y], d.digits)}`).join(", ");
        return `<div class="water-row"><div><b>${d.label}</b> ${levelTag(m)}</div>
          <div class="water-bars" role="img" aria-label="${d.label} by year in ${d.unit}. ${said}">${span.map((y) => m.years[y] == null ? `<i class="gap" title="${y}: not enough samples"></i>` : `<i style="height:${Math.max(6, 100 * m.years[y] / top)}%" title="${y}: ${fmt(m.years[y], d.digits)} ${d.unit}"></i>`).join("")}</div>
          <div class="water-years" aria-hidden="true"><span>${first}</span><span>${last}</span></div>
          <span class="muted">${m.value == null ? "" : `Typically ${fmt(m.value, d.digits)} ${d.unit} lately. `}${m.trend ? TRENDS[m.trend] : "Too few years for a trend"}.</span></div>`;
      }).join("")}</div>`;
  }

  function alertHTML() {
    if (alerts === null) return `<p class="alert">Couldn't check for weather alerts. Look at <a href="https://www.weather.gov/hfo/">NWS Honolulu</a> before you go.</p>`;
    const endF = tzFmt(tz, { weekday: "short", hour: "numeric" });
    return alerts.map((a) => `<p class="alert"><b>${esc(a.event)}</b>${a.ends ? ` until ${endF.format(new Date(a.ends))}` : ""}. <span class="muted">${esc(a.area)}.</span> The site ratings don't include this alert.</p>`).join("");
  }

  function advisoryHTML() {
    if (advisories === null) return `<p class="alert">Couldn't check the state's water advisories, so the ratings don't include them. Look at the <a href="https://health.hawaii.gov/cwb/">Clean Water Branch</a> before you go.</p>`;
    return advisories.map((a) => {
      const hit = sites.filter((s) => s.advisories.some((x) => x.id === a.id && x.rated)).map((s) => s.name);
      const covers = a.scope === "all" ? "Every shoreline site is no-go today." : a.scope === "unknown" ? "We can't tell which sites it covers, so check the map in the link."
        : hit.length ? `Covers ${hit.join(", ")}, no-go today.` : "Not near any site on this map.";
      return `<p class="alert"><b><a href="${esc(a.url)}">${esc(a.title)}</a></b>${a.posted ? `, posted ${esc(a.posted.replaceAll("-", "/"))}` : ""}. ${esc(covers)}</p>`;
    }).join("");
  }

  // ---------- map ----------
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const lonlat = (p) => ol.fromLonLat(p);
  const small = document.getElementById("map").clientWidth < 600;
  const land = new ol.VectorLayer({
    source: new ol.VectorSource({ features: new ol.GeoJSON().readFeatures(coast, { featureProjection: "EPSG:3857" }) }),
    style: new ol.Style({ fill: new ol.Fill({ color: css("--land") }), stroke: new ol.Stroke({ color: css("--shore"), width: 1 }) }),
  });
  land.getSource().setAttributions("Coastline: GSHHG");
  const font = (w, px) => `${w} ${px}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  const halo = new ol.Stroke({ color: css("--surface-1"), width: 3 });
  const pins = new ol.VectorSource();
  for (const s of sites) {
    const f = new ol.Feature(new ol.Point(lonlat([s.lon, s.lat])));
    f.set("site", s.id);
    pins.addFeature(f);
  }
  const extent = ol.transformExtent(small ? [-156.85, 20.58, -156.22, 21.06] : EXTENT, "EPSG:4326", "EPSG:3857");
  const map = view.map = new ol.Map({
    target: "map",
    layers: [land, new ol.VectorLayer({ source: pins })],
    controls: ol.defaultControls({ attributionOptions: { collapsible: false } }).extend([new ol.ScaleLine({ units: "us" })]),
    interactions: ol.defaultInteractions({ mouseWheelZoom: false }),
    view: new ol.View({ extent: ol.transformExtent([-158, 19.9, -155.2, 21.7], "EPSG:4326", "EPSG:3857"), maxZoom: 14 }),
  });
  map.getView().fit(extent);
  const siteAt = (px) => map.forEachFeatureAtPixel(px, (f) => f.get("site"), { hitTolerance: 8 });
  map.on("click", (e) => { const id = siteAt(e.pixel); if (id) pick(id, true); });
  map.on("pointermove", (e) => { if (!e.dragging) map.getTargetElement().style.cursor = siteAt(e.pixel) ? "pointer" : ""; });

  function drawPins() {
    for (const f of pins.getFeatures()) {
      const s = sites.find((x) => x.id === f.get("site")), h = at.get(s.id).get(view.time), on = s.id === view.site;
      const r = h && RATINGS[h.rating];
      // Names go over the water. On a phone, close neighbors take opposite sides.
      const side = s.id === "molokini" ? 0 : small && ["honolua-bay", "coral-gardens", "makena"].includes(s.id) ? 1 : -1;
      f.setStyle([
        new ol.Style({
          zIndex: on ? 9 : 1,
          image: new ol.Circle({ radius: on ? 14 : 11, fill: new ol.Fill({ color: r ? css(r.color) : css("--axis") }), stroke: new ol.Stroke({ color: on ? css("--text-primary") : css("--surface-1"), width: 2.5 }) }),
          text: new ol.Text({ text: r ? r.mark : "?", font: font(800, 13), fill: new ol.Fill({ color: h?.rating === "no_go" ? "#fff" : "#191919" }) }),
        }),
        new ol.Style({
          zIndex: 5,
          text: new ol.Text({ text: small && s.id === "makena" ? "Turtle Town" : s.name, font: font(600, small ? 11 : 12), textAlign: side < 0 ? "right" : side ? "left" : "center", offsetX: 19 * side, offsetY: side ? 0 : 24, fill: new ol.Fill({ color: css("--text-primary") }), stroke: halo }),
        }),
      ]);
    }
  }

  // ---------- list ----------
  const badge = (r) => `<span class="dive-badge ${r}">${RATINGS[r].mark} ${RATINGS[r].label}</span>`;
  function bestText(s, date) {
    const b = s.best[date];
    if (!b) return "No good time this day";
    return `${b.rating === "good" ? "Good" : "Best, but only fair"} ${hour(b.start)} to ${hour(b.end)}`;
  }
  const REPORT_WORDS = { current: { none: "no current", mild: "mild current", strong: "strong current" }, surge: { none: "no surge", some: "some surge", heavy: "heavy surge" } };
  function reportHTML(s) {
    const r = reports?.[s.id];
    if (!r) return "";
    const whenF = tzFmt(tz, { weekday: "short", hour: "numeric", minute: "2-digit" });
    const bits = [r.visibility_ft == null ? null : `${r.visibility_ft} ft visibility`, REPORT_WORDS.current[r.current], REPORT_WORDS.surge[r.surge]].filter(Boolean).join(", ");
    return `<span class="boat-report"><b>Boat report, ${whenF.format(new Date(r.dived_at))}:</b> ${RATINGS[r.call].label.toLowerCase()}, ${bits}. ${esc(r.operator)}</span>`;
  }
  function detail(s, h) {
    const day = s.hours.filter((x) => x.date === h.date);
    const facts = [
      ["Surf at the site", `${fmt(h.surf_ft, 1)} ft sets`],
      ["Main swell", `${fmt(h.swell.hs_m * FT, 1)} ft at ${fmt(h.swell.tp_s)} s from ${compass(h.swell.dir)}`],
      ["Wind", h.wind_kn == null ? "Not available" : `${fmt(h.wind_kn)} kn from ${compass(h.wind_dir)}`],
      ["Tide", h.tide_ft == null ? "Not available" : `${fmt(h.tide_ft, 1)} ft, ${h.tide_trend}`],
      ...(s.id === "molokini" ? [] : [["Rain, last 3 days", h.rain_in == null ? "Not available" : `${fmt(h.rain_in, 1)} in`]]),
      ["Visibility (a guess)", VIS[h.visibility] || "Unknown"],
      ...s.advisories.map((a) => [a.rated ? "State advisory" : "Island-wide advisory (not counted here)", `<a href="${esc(a.url)}">${esc(a.title)}</a>`]),
      ["Access", s.access[0].toUpperCase() + s.access.slice(1)],
    ];
    return `<div class="dive-detail">
      <div class="dive-strip" aria-hidden="true">${day.map((x) => `<i class="${x.rating}${x.time === h.time ? " now" : ""}"></i>`).join("")}</div>
      <dl>${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>${waterDetail(s)}</div>`;
  }
  function drawList() {
    const rank = (s) => { const h = at.get(s.id).get(view.time); return h ? ["good", "fair", "no_go"].indexOf(h.rating) : 3; };
    document.getElementById("sites").innerHTML = [...sites].sort((a, b) => rank(a) - rank(b)).map((s) => {
      const h = at.get(s.id).get(view.time), on = s.id === view.site;
      if (!h) return `<div class="dive-row"><b>${s.name}</b> <span class="muted">No data for this time</span></div>`;
      return `<div class="dive-row" id="row-${s.id}">
        <button data-site="${s.id}" aria-expanded="${on}"><span><b>${s.name}</b>${badge(h.rating)}</span>
        <span class="muted">${h.reasons.length ? h.reasons.join(". ") : "Small surf, light wind, little rain"}.</span>
        <span class="muted">${bestText(s, h.date)}</span>${reportHTML(s)}</button>${on ? detail(s, h) : ""}</div>`;
    }).join("");
  }

  function draw() {
    const date = dateOf[view.time], day = times.filter((t) => dateOf[t] === date), t = new Date(view.time);
    const slider = document.getElementById("time");
    slider.max = day.length - 1; slider.value = day.indexOf(view.time); slider.disabled = day.length < 2;
    slider.setAttribute("aria-valuetext", hour(view.time));
    document.getElementById("t0").textContent = hour(day[0]);
    document.getElementById("t1").textContent = hour(day.at(-1));
    document.getElementById("when").textContent = `${dayF.format(t)}, ${hour(view.time)}`;
    document.querySelectorAll("[data-d]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.d === date));
    drawPins(); drawList();
  }
  function pick(id, scroll) {
    view.site = view.site === id && !scroll ? null : id;
    draw();
    if (scroll) document.getElementById(`row-${id}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    else document.querySelector(`[data-site="${id}"]`)?.focus();
  }
  document.getElementById("time").addEventListener("input", (e) => { view.time = times.filter((t) => dateOf[t] === dateOf[view.time])[e.target.value]; draw(); });
  document.querySelector(".daybar").addEventListener("click", (e) => {
    const b = e.target.closest("[data-d]");
    if (!b) return;
    // Keep the same time of day where the new day has it.
    const day = times.filter((t) => dateOf[t] === b.dataset.d);
    view.time = day.find((t) => hour(t) === hour(view.time)) || day[0];
    draw();
  });
  document.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", () => {
    view.time = b.dataset.t;
    pick(b.dataset.go, true);
    if (small) document.getElementById("map").scrollIntoView({ block: "center", behavior: "smooth" });
  }));
  document.getElementById("sites").addEventListener("click", (e) => { const b = e.target.closest("[data-site]"); if (b) pick(b.dataset.site); });
  draw();
}
