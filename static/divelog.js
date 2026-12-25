// Boat operator dive log. Reports are saved on this phone first and sent when there is a signal.

const TZ = "Pacific/Honolulu", OFFSET = "-10:00"; // Hawaii has no daylight saving time
const CODE = "divelog-code", NAME = "divelog-operator", QUEUE = "divelog-queue";
const CALLS = { good: "Good", fair: "Fair", no_go: "No-go" };
const CURRENT = { none: "None", mild: "Mild", strong: "Strong" };
const SURGE = { none: "None", some: "Some", heavy: "Heavy" };
const queue = () => { try { return JSON.parse(localStorage.getItem(QUEUE)) || []; } catch { return []; } };
const setQueue = (q) => localStorage.setItem(QUEUE, JSON.stringify(q));
const newId = () => crypto.randomUUID?.() ?? "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) => (+c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> +c / 4).toString(16)); // randomUUID needs https
let sending = null, refresh = null;

async function call(url, opts = {}) {
  const r = await fetch(url, { ...opts, headers: { "Content-Type": "application/json", "X-Operator-Code": localStorage.getItem(CODE) || "" } });
  if (r.ok) return r.status === 204 ? null : r.json();
  const { detail } = await r.json().catch(() => ({}));
  const e = new Error(Array.isArray(detail) ? detail.map((d) => d.msg.replace("Value error, ", "")).join(". ") : detail || r.statusText);
  e.status = r.status;
  throw e;
}

// Sends what is waiting. A report stays on the phone until the server confirms it.
function send() {
  sending ??= (async () => {
    const me = localStorage.getItem(NAME);
    if (!localStorage.getItem(CODE)) return;
    for (const item of queue()) {
      if (item.by !== me) continue; // logged by someone else on a shared phone
      let error = null;
      try {
        await call("/api/dive-log", { method: "POST", body: JSON.stringify(item.report) });
      } catch (e) {
        error = e.status ? e.message : "No signal";
        if (!e.status || e.status === 401 || e.status >= 500) { setQueue(queue().map((x) => (x.report.id === item.report.id ? { ...x, error } : x))); break; }
      }
      setQueue(error ? queue().map((x) => (x.report.id === item.report.id ? { ...x, error } : x)) : queue().filter((x) => x.report.id !== item.report.id));
    }
  })().finally(() => { sending = null; });
  return sending;
}
window.addEventListener("online", () => { if (queue().length) send().then(() => refresh?.()); });

export async function renderDiveLog(app, { tzFmt, esc }) {
  document.title = "Dive log · Ocean Forecast Engine";
  const here = () => location.pathname === "/log";
  const whenF = tzFmt(TZ, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const nowLocal = () => new Date(Date.now() - 10 * 3600e3).toISOString().slice(0, 16);
  const badge = (c) => `<span class="dive-badge ${c}">${CALLS[c]}</span>`;
  app.innerHTML = `<div class="map-head"><h1>Dive log <span class="beta">Beta</span></h1><a href="/api/dive-log.csv" download>Download CSV</a></div>
    <p class="muted">Boat operators record what the water was really like. Reports show on the <a href="/dives" data-link>dive map</a> for two days.</p>
    <div class="log-layout"><section class="panel" id="log-side" aria-label="Add a report"></section>
      <div><section class="panel" id="log-list" aria-label="Reports"><p class="muted">Loading reports…</p></section><section class="panel" id="log-score" hidden></section></div></div>`;
  const side = document.getElementById("log-side"), listEl = document.getElementById("log-list"), scoreEl = document.getElementById("log-score");
  let data = null, loadError = null;

  function drawSignIn(message = "") {
    side.innerHTML = `<h2>Add a report</h2><form class="log-form" id="signin">
      <div class="field"><label for="code">Operator code</label><input id="code" autocomplete="off" autocapitalize="characters" spellcheck="false" required></div>
      <p class="error" role="alert">${esc(message)}</p><button class="log-save">Continue</button>
      <p class="note">Codes come from whoever runs this app. The code is remembered on this device.</p></form>`;
    document.getElementById("signin").addEventListener("submit", async (e) => {
      e.preventDefault();
      localStorage.setItem(CODE, document.getElementById("code").value.trim());
      try {
        localStorage.setItem(NAME, (await call("/api/dive-log/me")).operator);
        if (here()) { drawForm(); if (queue().length) await send(); load(); }
      } catch (err) {
        localStorage.removeItem(CODE);
        if (here()) drawSignIn(err.status ? err.message : "No signal. Try again when you're connected.");
      }
    });
  }

  const choices = (name, title, options) => `<fieldset class="field"><legend>${title}</legend><div class="choices">${Object.entries(options).map(([v, t]) => `<label><input type="radio" name="${name}" value="${v}" required><span>${t}</span></label>`).join("")}</div></fieldset>`;
  function drawForm() {
    if (!data) { side.innerHTML = `<h2>Add a report</h2><p class="muted">${loadError ? "Open this page once with a signal, then it works without one while it stays open." : "Loading…"}</p>`; return; }
    side.innerHTML = `<h2>Add a report</h2><p class="muted">Logging as <b>${esc(localStorage.getItem(NAME) || "operator")}</b>. <button class="ghost" id="signout">Switch</button></p>
      <form class="log-form" id="report">
        <div class="field"><label for="site">Site</label><select id="site" required><option value="">Choose a site</option>${data.sites.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}</select></div>
        <div class="field"><label for="when">Time in the water (Hawaii time)</label><input id="when" type="datetime-local" value="${nowLocal()}" max="${nowLocal()}" required></div>
        ${choices("call", "Overall, how was it?", CALLS)}
        ${choices("current", "Current", CURRENT)}
        ${choices("surge", "Surge", SURGE)}
        <div class="pair"><div class="field"><label for="vis">Visibility (ft)</label><input id="vis" type="number" inputmode="numeric" min="0" max="200"></div>
          <div class="field"><label for="temp">Water (°F)</label><input id="temp" type="number" inputmode="numeric" min="60" max="95"></div></div>
        <div class="field"><label for="notes">Notes</label><textarea id="notes" rows="3" maxlength="500"></textarea>
          <p class="note">Everyone who can open this app can read these. Leave out guests' names. Pick No-go if you turned back.</p></div>
        <button class="log-save">Save report</button><p id="saved" role="status"></p></form>`;
    const form = document.getElementById("report"), num = (id) => (document.getElementById(id).value === "" ? null : Number(document.getElementById(id).value));
    // The page can stay open for hours, so the latest allowed time has to keep up.
    document.getElementById("when").addEventListener("focus", (e) => { e.target.max = nowLocal(); });
    document.getElementById("signout").addEventListener("click", () => { localStorage.removeItem(CODE); localStorage.removeItem(NAME); drawSignIn(); drawList(); });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const report = { id: newId(), site: document.getElementById("site").value, dived_at: `${document.getElementById("when").value}:00${OFFSET}`,
        call: form.elements.call.value, current: form.elements.current.value, surge: form.elements.surge.value, visibility_ft: num("vis"), water_temp_f: num("temp"), notes: document.getElementById("notes").value };
      try { setQueue([...queue(), { report, by: localStorage.getItem(NAME), error: null }]); } catch { document.getElementById("saved").textContent = "This phone couldn't store the report. Don't close the page."; return; }
      drawForm(); drawList();
      await send();
      if (!here()) return;
      const waiting = queue().find((x) => x.report.id === report.id), saved = document.getElementById("saved");
      if (saved) saved.textContent = waiting ? (waiting.error === "No signal" ? "Saved on this phone. It will send when there's a signal." : `Not sent: ${waiting.error}.`) : "Report saved.";
      load();
    });
  }

  const facts = (r) => [r.visibility_ft == null ? null : `${r.visibility_ft} ft visibility`, `current: ${CURRENT[r.current].toLowerCase()}`, `surge: ${SURGE[r.surge].toLowerCase()}`, r.water_temp_f == null ? null : `${r.water_temp_f}°F`].filter(Boolean).join(", ");
  function drawList() {
    const me = localStorage.getItem(CODE) && localStorage.getItem(NAME), names = Object.fromEntries((data?.sites || []).map((s) => [s.id, s.name]));
    const waiting = queue().map(({ report: r, error, by }) => `<div class="log-item"><div class="top"><b>${esc(names[r.site] || r.site)}</b>${badge(r.call)}</div>
      <p class="muted">${whenF.format(new Date(r.dived_at))}. ${facts(r)}</p>
      <p><b>Waiting to send.</b> ${esc(by !== me ? `Enter the code for ${by} to send it.` : error || "")} <button class="ghost" data-retry>Try now</button> <button class="ghost" data-drop="${r.id}">Discard</button></p></div>`).join("");
    const rows = (data?.reports || []).map((r) => `<div class="log-item"><div class="top"><b>${esc(r.site_name)}</b>${badge(r.call)}</div>
      <p class="muted">${whenF.format(new Date(r.dived_at))}, ${esc(r.operator)}. ${facts(r)}</p>${r.notes ? `<p>${esc(r.notes)}</p>` : ""}
      <p class="muted">${r.app ? `The app said ${CALLS[r.app.rating].toLowerCase()}${r.app.rating === r.call ? ", which matches" : ""}.` : "No app rating for this time."}${r.operator === me ? ` <button class="ghost" data-delete="${r.id}">Delete</button>` : ""}</p></div>`).join("");
    listEl.innerHTML = `<h2>Latest reports</h2>${loadError ? `<p class="error">Couldn't load reports: ${esc(loadError)}</p>` : ""}${waiting}${rows}${!waiting && !rows && !loadError ? `<p class="muted">No reports yet.</p>` : ""}`;
    const s = data?.score;
    scoreEl.hidden = !s?.compared;
    if (s?.compared) scoreEl.innerHTML = `<h2>Is the app right?</h2><p>It matched the operator's call on ${s.matched} of ${s.compared} reports. It was too optimistic on ${s.too_optimistic} and too cautious on ${s.too_cautious}.${s.compared < 20 ? " That's too few to judge yet." : ""}</p>
      <div class="table-wrap"><table><thead><tr><th scope="col">App said</th>${Object.values(CALLS).map((c) => `<th scope="col">Was ${c.toLowerCase()}</th>`).join("")}</tr></thead><tbody>${Object.keys(CALLS).map((a) => `<tr><th scope="row">${CALLS[a]}</th>${Object.keys(CALLS).map((o) => `<td>${s.table[a][o]}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <p class="note">Boats skip the worst days, so no-go days are undercounted.</p>`;
  }
  listEl.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.drop) { if (confirm("Discard this report? It hasn't been sent.")) { setQueue(queue().filter((x) => x.report.id !== b.dataset.drop)); drawList(); } return; }
    if ("retry" in b.dataset) { await send(); return load(); }
    if (b.dataset.delete && confirm("Delete this report for everyone?")) {
      try { await call(`/api/dive-log/${b.dataset.delete}`, { method: "DELETE" }); } catch (err) { alert(`Couldn't delete it: ${err.status ? err.message : "no signal"}`); }
      load();
    }
  });

  async function load() {
    const first = !data;
    try { data = await call("/api/dive-log"); loadError = null; } catch (e) { loadError = e.status ? e.message : "no signal"; }
    if (!here() || !listEl.isConnected) return;
    if (first && localStorage.getItem(CODE)) drawForm();
    drawList();
    const saved = document.getElementById("saved");
    if (saved?.textContent && !queue().length) saved.textContent = "Report saved.";
  }
  refresh = load;
  if (localStorage.getItem(CODE)) drawForm(); else drawSignIn();
  if (queue().length) await send();
  load();
}
