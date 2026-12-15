// Tiny dependency-free SVG time-series toolkit with synced crosshairs.
const NS = "http://www.w3.org/2000/svg";
const charts = new Set();
let tooltipEl;

export function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

function tooltip() {
  if (!tooltipEl) {
    tooltipEl = document.createElement("div");
    tooltipEl.className = "viz-tooltip";
    tooltipEl.setAttribute("role", "status");
    document.body.appendChild(tooltipEl);
  }
  return tooltipEl;
}

export function hideTooltip() {
  tooltip().style.opacity = 0;
  charts.forEach((c) => c.crosshair(null));
}

export function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/**
 * timeChart(container, opts)
 *   times: ms timestamps (shared x domain)
 *   yMax, yMin, ticks, unit
 *   draw(ctx): paint marks using ctx.x(ms), ctx.y(v), ctx.g (svg group)
 *   tip(i): HTML for hover index i (null to skip)
 *   dayBands: [{start, end, label, selected}] for background shading + labels
 *   shade: [{start, end}] night shading
 */
export function timeChart(container, opts) {
  container.innerHTML = "";
  const W = Math.max(container.clientWidth, 320);
  const H = opts.height || 180;
  const m = { l: 40, r: 12, t: 22, b: 22 };
  const svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "viz", role: "img", "aria-label": opts.label || "" }, container);
  const t0 = opts.times[0], t1 = opts.times[opts.times.length - 1];
  const yMin = opts.yMin ?? 0;
  const yMax = opts.yMax;
  const x = (t) => m.l + ((t - t0) / (t1 - t0 || 1)) * (W - m.l - m.r);
  const y = (v) => H - m.b - ((v - yMin) / (yMax - yMin || 1)) * (H - m.t - m.b);
  const g = el("g", {}, svg);

  // Night shading + day bands.
  for (const s of opts.shade || []) {
    const a = Math.max(x(s.start), m.l), b = Math.min(x(s.end), W - m.r);
    if (b > a) el("rect", { x: a, y: m.t, width: b - a, height: H - m.t - m.b, class: "night" }, g);
  }
  for (const d of opts.dayBands || []) {
    const a = Math.max(x(d.start), m.l), b = Math.min(x(d.end), W - m.r);
    if (b <= a) continue;
    if (d.selected) el("rect", { x: a, y: m.t, width: b - a, height: H - m.t - m.b, class: "day-selected" }, g);
    el("line", { x1: a, x2: a, y1: m.t, y2: H - m.b, class: "day-line" }, g);
    if (b - a > 26) {
      const tx = el("text", { x: (a + b) / 2, y: 13, class: "axis-label", "text-anchor": "middle" }, g);
      tx.textContent = d.label;
    }
  }

  // Recessive grid + y axis.
  const ticks = opts.ticks || 4;
  for (let k = 0; k <= ticks; k++) {
    const v = yMin + ((yMax - yMin) * k) / ticks;
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: k === 0 ? "baseline" : "grid" }, g);
    const tx = el("text", { x: m.l - 6, y: y(v) + 4, class: "axis-label", "text-anchor": "end" }, g);
    tx.textContent = (Math.round(v * 10) / 10) + (k === ticks && opts.unit ? opts.unit : "");
  }

  const marks = el("g", {}, svg);
  opts.draw({ x, y, g: marks, W, H, m });

  const cross = el("line", { y1: m.t, y2: H - m.b, class: "crosshair", visibility: "hidden" }, svg);
  const hit = el("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" }, svg);

  const chart = {
    crosshair(t) {
      if (t == null) return cross.setAttribute("visibility", "hidden");
      cross.setAttribute("x1", x(t)); cross.setAttribute("x2", x(t));
      cross.setAttribute("visibility", "visible");
    },
  };
  charts.add(chart);

  const nearest = (px) => {
    const t = t0 + ((px - m.l) / (W - m.l - m.r)) * (t1 - t0);
    let lo = 0, hi = opts.times.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; (opts.times[mid] < t ? (lo = mid) : (hi = mid)); }
    return Math.abs(opts.times[lo] - t) < Math.abs(opts.times[hi] - t) ? lo : hi;
  };
  const move = (ev) => {
    const r = svg.getBoundingClientRect();
    const i = nearest(ev.clientX - r.left);
    const t = opts.times[i];
    charts.forEach((c) => c.crosshair(t));
    const html = opts.tip ? opts.tip(i) : null;
    const tt = tooltip();
    if (!html) { tt.style.opacity = 0; return; }
    tt.innerHTML = html;
    tt.style.opacity = 1;
    const tw = tt.offsetWidth, th = tt.offsetHeight;
    let left = ev.clientX + 14, top = ev.clientY - th - 10;
    if (left + tw > window.innerWidth - 8) left = ev.clientX - tw - 14;
    if (top < 8) top = ev.clientY + 16;
    tt.style.left = left + "px"; tt.style.top = top + "px";
  };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerleave", hideTooltip);
  if (opts.onClick) hit.addEventListener("click", (ev) => {
    const r = svg.getBoundingClientRect();
    opts.onClick(nearest(ev.clientX - r.left));
  });
  return chart;
}

export function resetCharts() { charts.clear(); }

/** Direction arrow (meteorological "coming from" degrees) as an SVG group. */
export function arrow(parent, cx, cy, dirFrom, size = 8, cls = "arrow") {
  const gg = el("g", { transform: `translate(${cx},${cy}) rotate(${dirFrom})`, class: cls }, parent);
  // Points "down" (towards where it's going) when dirFrom = 0 (from north).
  // Shaft + head pointing in the direction of travel (down when coming from north).
  el("path", { d: `M${-size * 0.18},${-size} H${size * 0.18} V${size * 0.15} H${size * 0.55} L0,${size} L${-size * 0.55},${size * 0.15} H${-size * 0.18} Z` }, gg);
  return gg;
}

/** Inline arrow glyph for HTML (tables, tooltips). */
export function arrowHTML(dirFrom, cls = "") {
  if (dirFrom == null) return "";
  return `<svg class="inline-arrow ${cls}" viewBox="-10 -10 20 20" width="15" height="15" aria-hidden="true"><g transform="rotate(${dirFrom})"><path d="M-1.6,-9 H1.6 V1.5 H5 L0,9 L-5,1.5 H-1.6 Z"/></g></svg>`;
}

/** Polar plot of a directional spectrum E[f][theta] (theta = "coming from"). */
export function polarSpectrum(container, spec, { size = 260 } = {}) {
  container.innerHTML = "";
  const svg = el("svg", { width: size, height: size, viewBox: `0 0 ${size} ${size}`, class: "viz", role: "img", "aria-label": "Directional wave spectrum" }, container);
  const c = size / 2, R = size / 2 - 22;
  const freq = spec.freq, E = spec.E;
  const nd = E[0].length, dd = 360 / nd;
  // Radius = wave period (longer period outward), limited to 4-22 s.
  const pMin = 4, pMax = 22;
  const rOf = (f) => R * Math.min(Math.max((1 / f - pMin) / (pMax - pMin), 0), 1);
  let emax = 0;
  for (const row of E) for (const v of row) emax = Math.max(emax, v);
  const ramp = getComputedStyle(document.documentElement).getPropertyValue("--seq").split(",").map((s) => s.trim()).filter(Boolean);
  const color = (v) => ramp[Math.min(ramp.length - 1, Math.floor(Math.sqrt(v / emax) * ramp.length))];
  for (let i = 0; i < freq.length; i++) {
    if (1 / freq[i] < pMin || 1 / freq[i] > pMax + 2) continue;
    const fIn = i + 1 < freq.length ? freq[i + 1] : freq[i] * 1.05;
    const fOut = i > 0 ? freq[i - 1] : freq[i] * 0.95;
    const r1 = rOf((freq[i] + fIn) / 2), r2 = rOf((freq[i] + fOut) / 2);
    for (let j = 0; j < nd; j++) {
      const v = E[i][j];
      if (v < emax * 0.02) continue;
      const a1 = ((j * dd - dd / 2 - 90) * Math.PI) / 180, a2 = ((j * dd + dd / 2 - 90) * Math.PI) / 180;
      const p = (r, a) => `${c + r * Math.cos(a)},${c + r * Math.sin(a)}`;
      el("path", { d: `M${p(r1, a1)} L${p(r2, a1)} A${r2},${r2} 0 0 1 ${p(r2, a2)} L${p(r1, a2)} A${r1},${r1} 0 0 0 ${p(r1, a1)} Z`, fill: color(v) }, svg);
    }
  }
  for (const per of [8, 12, 16, 20]) {
    const r = R * (per - pMin) / (pMax - pMin);
    el("circle", { cx: c, cy: c, r, class: "grid", fill: "none" }, svg);
    const t = el("text", { x: c + 3, y: c - r - 2, class: "axis-label" }, svg); t.textContent = per + "s";
  }
  for (const [lab, a] of [["N", 0], ["E", 90], ["S", 180], ["W", 270]]) {
    const rad = ((a - 90) * Math.PI) / 180;
    const t = el("text", { x: c + (R + 12) * Math.cos(rad), y: c + (R + 12) * Math.sin(rad) + 4, class: "axis-label", "text-anchor": "middle" }, svg);
    t.textContent = lab;
  }
}
