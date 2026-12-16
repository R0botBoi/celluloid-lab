// Ce[]uloid lab front end. Plain ES module, no build step. Every user-supplied string goes into the DOM through
// textContent (the h() / svg() helpers below never set innerHTML).

const $ = (sel, root = document) => root.querySelector(sel);
const SVGNS = "http://www.w3.org/2000/svg";
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") el.setAttribute("style", v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === undefined || kid === null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

function svg(tag, attrs = {}, parent = null) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null) continue;
    if (k === "text") el.textContent = v;
    else el.setAttribute(k, v);
  }
  if (parent) parent.append(el);
  return el;
}

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) };
  const res = await fetch(path, opt);
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === "string" ? d : d ? JSON.stringify(d) : `${res.status} ${res.statusText}`);
  }
  return data;
}

const f = (x, d = 3) => (x === null || x === undefined || Number.isNaN(x)) ? "–" : Number(x).toFixed(d);
const pct = (x, d = 1) => (x === null || x === undefined) ? "–" : `${(100 * x).toFixed(d)} %`;
const when = (iso) => iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit",
  minute: "2-digit", second: "2-digit" }) : "";

// ------------------------------------------------------------------------------------------------- tooltip
const tip = $("#tooltip");
function showTip(evt, title, rows) {
  tip.replaceChildren();
  if (title) tip.append(h("div", { class: "tn", text: title }));
  for (const r of rows) {
    tip.append(h("div", { class: "tr" },
      r.color ? h("span", { class: "tk", style: `border-color:${r.color}` }) : null,
      h("span", { class: "tv", text: r.value }), r.name ? h("span", { class: "tn", text: r.name }) : null));
  }
  tip.hidden = false;
  const x = Math.min(evt.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  const y = Math.min(evt.clientY + 14, window.innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };

// ------------------------------------------------------------------------------------------------- colours
function hexToRgb(hex) {
  const v = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16));
}
function seqColor(v) { // sequential blue ramp, 0 -> surface-ish, 1 -> darkest step
  const steps = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => hexToRgb(css(`--seq-${i}`)));
  const t = Math.max(0, Math.min(1, v)) * (steps.length - 1);
  const i = Math.min(Math.floor(t), steps.length - 2);
  const a = steps[i], b = steps[i + 1], u = t - i;
  return `rgb(${a.map((c, k) => Math.round(c + (b[k] - c) * u)).join(",")})`;
}
const inkOn = (v) => (v > 0.5 ? "#ffffff" : css("--text"));

// ------------------------------------------------------------------------------------------------- charts
function niceTicks(lo, hi, n = 4) {
  if (hi - lo < 1e-12) hi = lo + 1;
  const raw = (hi - lo) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function tickFmt(ticks) {
  const step = ticks.length > 1 ? ticks[1] - ticks[0] : 1;
  let d = 0;
  while (d < 6 && Math.abs(Math.round(step * 10 ** d) - step * 10 ** d) > 1e-6) d++;
  return (v) => Number(v).toFixed(d);
}

// Line chart with crosshair + one tooltip listing every series. xs: labels (strings or numbers).
function lineChart({ title, sub, xs, series, yMin, yMax, yFmt = null, xTitle }) {
  const W = 320, H = 180, L = 42, R = 12, T = 10, B = 34;
  const vals = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
  let lo = yMin ?? Math.min(0, ...vals), hi = yMax ?? Math.max(...vals, lo + 1e-6);
  if (yMax === undefined) hi = hi + (hi - lo) * 0.08;
  const ticks = niceTicks(lo, hi);
  const tickF = yFmt || tickFmt(ticks), valF = yFmt || ((v) => f(v, 3));
  hi = Math.max(hi, ticks[ticks.length - 1]);
  const X = (i) => L + (xs.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (xs.length - 1));
  const Y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title });
  for (const t of ticks) {
    svg("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), stroke: css("--grid"), "stroke-width": 1 }, root);
    svg("text", { x: L - 6, y: Y(t) + 4, "text-anchor": "end", "font-size": 10, fill: css("--text-2"), text: tickF(t) }, root);
  }
  svg("line", { x1: L, x2: W - R, y1: Y(lo), y2: Y(lo), stroke: css("--axis"), "stroke-width": 1 }, root);
  const every = Math.ceil(xs.length / 8);
  xs.forEach((x, i) => {
    if (i % every === 0 || i === xs.length - 1)
      svg("text", { x: X(i), y: H - B + 14, "text-anchor": "middle", "font-size": 10, fill: css("--text-2"), text: x }, root);
  });
  if (xTitle) svg("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", "font-size": 10, fill: css("--text-2"), text: xTitle }, root);
  for (const s of [...series].reverse()) {
    let d = "";
    s.values.forEach((v, i) => {
      if (v === null || v === undefined) return;
      d += `${d ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`;
    });
    svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round",
      "stroke-linecap": "round", "stroke-dasharray": s.dash ? "5 4" : null }, root);
    s.values.forEach((v, i) => {
      if (v === null || v === undefined) return;
      svg("circle", { cx: X(i), cy: Y(v), r: 4, fill: s.color, stroke: css("--surface"), "stroke-width": 2 }, root);
    });
  }
  const cross = svg("line", { y1: T, y2: H - B, stroke: css("--text-2"), "stroke-width": 1, visibility: "hidden" }, root);
  const hit = svg("rect", { x: L - 8, y: T, width: W - L - R + 16, height: H - T - B, fill: "transparent" }, root);
  const pick = (evt) => {
    const box = root.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * W;
    let best = 0;
    xs.forEach((_, i) => { if (Math.abs(X(i) - px) < Math.abs(X(best) - px)) best = i; });
    return best;
  };
  hit.addEventListener("pointermove", (evt) => {
    const i = pick(evt);
    cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
    showTip(evt, `${xTitle ? xTitle + " " : ""}${xs[i]}`, series.map((s) => ({ value: s.values[i] == null ? "–" : valF(s.values[i]), name: s.name, color: s.color })));
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  const box = h("div", { class: "chart" }, h("div", { class: "ctitle", text: title }), sub ? h("div", { class: "csub", text: sub }) : null);
  if (series.length > 1) box.append(legend(series.map((s) => ({ name: s.name, color: s.color, kind: "line", dash: s.dash }))));
  box.append(root);
  box.append(dataTable(["", ...series.map((s) => s.name)], xs.map((x, i) => [x, ...series.map((s) => s.values[i] == null ? "–" : valF(s.values[i]))]), "Table view"));
  return box;
}

// Column chart; bars from series[0], optional dot overlay from series[1]. Negative values grow down from zero.
function columnChart({ title, sub, labels, bars, dots, yMin, yMax, yFmt = null, colorFn, marks }) {
  const n = labels.length;
  const W = Math.max(440, 46 * n + 80), H = 220, L = 62, R = 10, T = 12, B = 64;
  const vals = [...bars.values, ...(dots ? dots.values : [])].filter((v) => v !== null && v !== undefined);
  let lo = yMin ?? Math.min(0, ...vals), hi = yMax ?? Math.max(0, ...vals);
  if (hi - lo < 1e-9) hi = lo + 1;
  const ticks = niceTicks(lo, hi);
  const tickF = yFmt || tickFmt(ticks), valF = yFmt || ((v) => f(v, 3));
  lo = Math.min(lo, ticks[0]); hi = Math.max(hi, ticks[ticks.length - 1]);
  const band = (W - L - R) / n;
  const bw = Math.min(24, band * 0.62);
  const X = (i) => L + band * (i + 0.5);
  const Y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title, style: `width:${W}px;max-width:none` });
  for (const t of ticks) {
    svg("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), stroke: css("--grid"), "stroke-width": 1 }, root);
    svg("text", { x: L - 6, y: Y(t) + 4, "text-anchor": "end", "font-size": 10, fill: css("--text-2"), text: tickF(t) }, root);
  }
  const y0 = Y(Math.max(lo, Math.min(0, hi)));
  labels.forEach((lab, i) => {
    const v = bars.values[i];
    const color = colorFn ? colorFn(v, i) : bars.color;
    if (v !== null && v !== undefined && Math.abs(Y(v) - y0) > 0.01) {
      const top = Math.min(Y(v), y0), hgt = Math.abs(Y(v) - y0), r = Math.min(4, hgt);
      const up = v >= 0;
      // 4px rounded data-end, square at the baseline
      const x0 = X(i) - bw / 2, x1 = X(i) + bw / 2;
      const d = up
        ? `M${x0},${y0}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x1 - r}Q${x1},${top} ${x1},${top + r}V${y0}Z`
        : `M${x0},${y0}V${top + hgt - r}Q${x0},${top + hgt} ${x0 + r},${top + hgt}H${x1 - r}Q${x1},${top + hgt} ${x1},${top + hgt - r}V${y0}Z`;
      svg("path", { d, fill: color }, root);
    }
    if (dots && dots.values[i] !== null && dots.values[i] !== undefined)
      svg("circle", { cx: X(i), cy: Y(dots.values[i]), r: 4, fill: dots.color, stroke: css("--surface"), "stroke-width": 2 }, root);
    if (marks && marks[i])
      svg("text", { x: X(i), y: Math.min(Y(Math.max(v, 0)), y0) - 6, "text-anchor": "middle", "font-size": 10, fill: css("--text"), text: marks[i] }, root);
    const tx = svg("text", { x: X(i), y: H - B + 12, "text-anchor": "end", "font-size": 10, fill: css("--text-2"),
      transform: `rotate(-40 ${X(i)} ${H - B + 12})`, text: lab }, root);
    tx.setAttribute("dx", "4");
    const hit = svg("rect", { x: X(i) - band / 2, y: T, width: band, height: H - T - B, fill: "transparent" }, root);
    hit.addEventListener("pointermove", (evt) => {
      const rows = [{ value: v == null ? "–" : valF(v), name: bars.name, color }];
      if (dots) rows.push({ value: dots.values[i] == null ? "–" : valF(dots.values[i]), name: dots.name, color: dots.color });
      showTip(evt, lab, rows);
    });
    hit.addEventListener("pointerleave", hideTip);
  });
  svg("line", { x1: L, x2: W - R, y1: y0, y2: y0, stroke: css("--axis"), "stroke-width": 1 }, root);
  const box = h("div", { class: "chart" }, h("div", { class: "ctitle", text: title }), sub ? h("div", { class: "csub", text: sub }) : null);
  if (dots) box.append(legend([{ name: bars.name, color: bars.color, kind: "rect" }, { name: dots.name, color: dots.color, kind: "dot" }]));
  box.append(h("div", { style: "overflow-x:auto" }, root));
  const head = ["", bars.name, ...(dots ? [dots.name] : [])];
  box.append(dataTable(head, labels.map((l, i) => [l, bars.values[i] == null ? "–" : valF(bars.values[i]), ...(dots ? [dots.values[i] == null ? "–" : valF(dots.values[i])] : [])]), "Table view"));
  return box;
}

function legend(items) {
  return h("div", { class: "legend" }, items.map((it) => h("span", { class: "key" },
    it.kind === "line" ? h("span", { class: "line", style: `border-color:${it.color};${it.dash ? "border-top-style:dashed" : ""}` })
      : it.kind === "dot" ? h("span", { class: "dot", style: `background:${it.color}` })
        : it.kind === "ring" ? h("span", { class: "dot", style: `border:2px solid ${it.color}` })
          : h("span", { class: "rect", style: `background:${it.color}` }),
    it.name)));
}

function dataTable(head, rows, label) {
  return h("details", { class: "log" }, h("summary", { text: label }),
    h("table", { class: "table compact" }, h("thead", {}, h("tr", {}, head.map((c) => h("th", { text: c })))),
      h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", { text: c })))))));
}

// ------------------------------------------------------------------------------------------------- register drawing
// reg: {coords, neighbours, N}; opts: {values (0..1 fill per atom), title, damage:Set, onClick(i), size}
function drawRegister(reg, opts = {}) {
  const pts = reg.coords;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const minx = Math.min(...xs), maxx = Math.max(...xs), miny = Math.min(...ys), maxy = Math.max(...ys);
  const span = Math.max(maxx - minx, maxy - miny, 1);
  const W = opts.size || 260, pad = 22;
  const sc = (W - 2 * pad) / span;
  const Hh = Math.max(2 * pad + (maxy - miny) * sc, 2 * pad + 4);
  const P = (p) => [pad + (p[0] - minx) * sc + ((W - 2 * pad) - (maxx - minx) * sc) / 2, pad + (p[1] - miny) * sc];
  const r = Math.max(7, Math.min(13, sc * 0.34));
  const root = svg("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": opts.title || "register" });
  for (const [i, j] of reg.neighbours) {
    const a = P(pts[i]), b = P(pts[j]);
    svg("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: css("--axis"), "stroke-width": 1 }, root);
  }
  pts.forEach((p, i) => {
    const [cx, cy] = P(p);
    const v = opts.values ? opts.values[i] : 0;
    const g = svg("g", { tabindex: opts.onClick ? 0 : null, style: opts.onClick ? "cursor:pointer" : null }, root);
    svg("circle", { cx, cy, r, fill: seqColor(v), stroke: css("--axis"), "stroke-width": 1 }, g);
    if (opts.damage && opts.damage.has(i)) {
      svg("circle", { cx, cy, r: r + 3, fill: "none", stroke: css("--critical"), "stroke-width": 2 }, g);
      svg("path", { d: `M${cx - r * 0.5},${cy - r * 0.5}L${cx + r * 0.5},${cy + r * 0.5}M${cx + r * 0.5},${cy - r * 0.5}L${cx - r * 0.5},${cy + r * 0.5}`, stroke: css("--critical"), "stroke-width": 2 }, g);
    } else if (r >= 9) {
      svg("text", { x: cx, y: cy + 3.5, "text-anchor": "middle", "font-size": 9, fill: inkOn(v), text: String(i) }, g);
    }
    const label = opts.label ? opts.label(i, v) : `atom ${i}`;
    g.addEventListener("pointermove", (evt) => showTip(evt, label, opts.tipRows ? opts.tipRows(i, v) : []));
    g.addEventListener("pointerleave", hideTip);
    if (opts.onClick) {
      g.addEventListener("click", () => opts.onClick(i));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); opts.onClick(i); } });
    }
  });
  return root;
}

function bitsView(bits, ref) {
  return h("span", { class: "bits" }, [...bits].map((b, i) => (ref && ref[i] !== b) ? h("span", { class: "err", text: b, title: `bit ${i} differs` }) : b));
}

// ------------------------------------------------------------------------------------------------- shared state
const state = { config: null, timers: {}, store: { run: null, retrieve: null }, net: { run: null, step: null, source: "cloud", probe: null, selected: null } };

function schedule(key, fn, ms = 3000) {
  clearTimeout(state.timers[key]);
  state.timers[key] = setTimeout(fn, ms);
}
const isActive = (run) => run && (run.status === "queued" || run.status === "running");

// ------------------------------------------------------------------------------------------------- tabs & routing
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  document.querySelectorAll(".tab").forEach((s) => { s.hidden = s.id !== `tab-${name}`; });
  if (name === "runs") loadRuns();
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => { location.hash = b.dataset.tab; }));
function route() {
  const [tab, id] = location.hash.replace("#", "").split("/");
  const name = ["store", "network", "runs", "about"].includes(tab) ? tab : "store";
  showTab(name);
  if (id && name === "store" && (!state.store.run || state.store.run.id !== id)) openStore(id);
  if (id && name === "network" && (!state.net.run || state.net.run.id !== id)) openNetwork(id);
}
window.addEventListener("hashchange", route);

// ------------------------------------------------------------------------------------------------- run status card
const STAGES = [["prepare", "Prepare (local)"], ["submit", "Send to Pasqal Cloud"], ["wait", "Cloud emulator"], ["analyze", "Analyse shots"], ["done", "Done"]];
function statusCard(run) {
  const idx = STAGES.findIndex(([k]) => k === run.stage);
  const stages = h("div", { class: "stages" }, STAGES.map(([k, label], i) => {
    let cls = "stage";
    if (run.status === "failed" && i === idx) cls += " fail";
    else if (i < idx || run.status === "done") cls += " done";
    else if (i === idx && isActive(run)) cls += " now";
    return h("span", { class: cls, text: label });
  }));
  const jobs = run.jobs && run.jobs.length ? h("div", { class: "jobs" }, run.jobs.map((j) => h("div", {},
    `job ${j.n} · ${j.spec.label} · `, h("b", { text: j.status }), j.job_id ? " · " : "", j.job_id ? h("code", { text: j.job_id }) : null,
    j.duration_ns ? ` · ${j.duration_ns} ns sequence` : ""))) : null;
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const troubled = isActive(run) ? (run.jobs || []).filter((j) => j.poll_error || j.submit_error) : [];
  const trouble = troubled.length ? h("div", { class: "callout warn", role: "status" }, troubled.map((j) => h("div", {
    title: j.poll_error || j.submit_error,
    text: j.poll_error
      ? `Job ${j.n}: Pasqal Cloud has not answered since ${clock(j.poll_failing_since)} (${j.poll_errors} failed status request${j.poll_errors > 1 ? "s" : ""}). The lab keeps retrying; the run fails after ${state.config.poll_give_up_minutes} min without an answer. The job itself keeps running on the cloud.`
      : `Job ${j.n} could not be sent yet (attempt ${j.submit_attempts}). Next try at ${clock(j.next_submit)}.`,
  }))) : null;
  const card = h("div", { class: "panel" },
    h("div", { class: "status-head" }, h("span", { class: "status-title", text: run.title || run.id }),
      h("span", {}, h("span", { class: `badge ${run.status}`, text: run.status }), " ", h("small", { class: "meta", text: run.id }))),
    stages, jobs, trouble,
    run.error ? h("p", { class: "error", text: run.error }) : null,
    h("details", { class: "log" }, h("summary", { text: `log (${run.log.length})` }),
      h("ol", {}, run.log.map(([t, m]) => h("li", {}, h("span", { text: `${when(t)} ` }), m)))));
  if (isActive(run)) {
    card.append(h("p", { class: "meta", text: "Pasqal Cloud jobs usually take from a few seconds to a few minutes, depending on the queue. This page updates by itself, and the run keeps going if you leave it." }),
      h("button", { class: "ghost small", type: "button", text: "Cancel run", onclick: async () => {
        try { await api(`/api/runs/${run.id}/cancel`, {}); } catch (e) { alert(e.message); }
      } }));
  }
  return card;
}

// ------------------------------------------------------------------------------------------------- key fields
function keyFields(container, { rule = "edge", steps = 4, omega, delta, onChange } = {}) {
  container.replaceChildren();
  const cfg = state.config;
  const sel = h("select", { "aria-label": "rule" }, cfg.rules.map((r) => h("option", { value: r.name, text: `${r.name}  (Ω ${r.omega}, Δ ${r.delta})` })), h("option", { value: "custom", text: "custom (Ω, Δ sliders)" }));
  sel.value = rule;
  const om = h("input", { type: "number", step: "0.05", min: cfg.omega_range[0], max: cfg.omega_range[1], "aria-label": "omega" });
  const de = h("input", { type: "number", step: "0.05", min: cfg.delta_range[0], max: cfg.delta_range[1], "aria-label": "delta" });
  const st = h("input", { type: "number", min: 1, max: cfg.max_steps, step: 1, value: steps, "aria-label": "steps" });
  const note = h("p", { class: "rule-note" });
  const sync = (fromSelect) => {
    const preset = cfg.rules.find((r) => r.name === sel.value);
    om.disabled = de.disabled = !!preset;
    if (preset && fromSelect) { om.value = preset.omega; de.value = preset.delta; }
    note.textContent = preset ? preset.summary : "Custom rule. The native echo reflects about the nearest facilitation resonance (0, 1 or 2 V_NN).";
    onChange && onChange();
  };
  if (omega !== undefined) { om.value = omega; de.value = delta; }
  sel.addEventListener("change", () => sync(true));
  [om, de, st].forEach((x) => x.addEventListener("input", () => onChange && onChange()));
  container.append(
    h("label", {}, "Rule", sel),
    h("div", { class: "row" }, h("label", {}, "Ω / V_NN", om), h("label", {}, "Δ / V_NN", de), h("label", {}, "Steps s (time s·π/Ω)", st)),
    note);
  sync(omega === undefined);
  return () => ({ rule: sel.value, omega: parseFloat(om.value), delta: parseFloat(de.value), steps: parseInt(st.value, 10) });
}

function hardwareText(hw) {
  if (!hw) return "";
  return `On Pasqal's AnalogDevice: spacing ${f(hw.spacing_um, 1)} µm (${hw.limited_by}-limited), ${f(hw.duration_us, 2)} µs of ${f(hw.max_duration_us, 0)} µs` +
    ` — ${hw.fits ? "fits the hardware" : "does NOT fit the hardware"} (at most ${f(hw.max_steps, 1)} steps).`;
}

// ================================================================================================= STORE
const storeForm = $("#store-form");
let storeKey = null;
const SIZES = { ring: [6, 7, 8, 9, 10, 11, 12, 14, 16], chain: [6, 7, 8, 9, 10, 11, 12, 14, 16], zigzag: [6, 7, 8, 9, 10, 11, 12, 14, 16], square: ["3x3", "4x3", "4x4"] };

function storeRegisterSpec() {
  const g = $("#store-geom").value, s = $("#store-size").value;
  return `${g}:${s}`;
}
function fillSizes() {
  const g = $("#store-geom").value, sel = $("#store-size"), prev = sel.value;
  sel.replaceChildren(...SIZES[g].map((s) => h("option", { value: s, text: String(s) })));
  sel.value = SIZES[g].map(String).includes(prev) ? prev : (g === "square" ? "3x3" : "10");
}
function storeBits() {
  const kind = storeForm.data_kind.value, data = $("#store-data").value;
  if (kind === "text") return [...new TextEncoder().encode(data)].map((b) => b.toString(2).padStart(8, "0")).join("");
  return data.replace(/\s+/g, "");
}
let previewTimer = null;
function storePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(async () => {
    const spec = storeRegisterSpec(), key = storeKey();
    const bits = storeBits();
    try {
      const q = new URLSearchParams({ register: spec, rule: key.rule, steps: key.steps });
      if (key.rule === "custom") { q.set("omega", key.omega); q.set("delta", key.delta); }
      const pv = await api(`/api/preview?${q}`);
      const N = pv.register.N;
      const blocks = Math.max(1, Math.ceil(bits.length / N));
      const first = bits.slice(0, N).padEnd(N, "0");
      $("#store-reg-preview").replaceChildren(drawRegister(pv.register, { values: [...first].map(Number), title: "first block", label: (i) => `atom ${i}: bit ${first[i]}` }));
      $("#store-reg-note").textContent = (pv.exact_retrieval ? `${N} atoms: exact and native retrieval available.` : `${N} atoms: Pasqal Cloud takes stored states of at most ${state.config.cloud_state_max_atoms} atoms, so only the native echo can retrieve.`) +
        " Fill shows block 1 (dark = 1 = Rydberg).";
      $("#store-bits").textContent = `${bits.length} bits → ${blocks} block${blocks > 1 ? "s" : ""} of ${N} atoms`;
      $("#store-plan").textContent = `Store = ${blocks} Pasqal Cloud job${blocks > 1 ? "s" : ""} (one per block, measured after each of ${key.steps} steps). Each retrieval = ${blocks} more. ` + hardwareText(pv.hardware);
      $("#store-go").disabled = blocks > state.config.max_blocks;
      $("#store-error").textContent = blocks > state.config.max_blocks ? `Too much data: at most ${state.config.max_blocks} blocks (${state.config.max_blocks * N} bits) per run.` : "";
    } catch (e) { $("#store-error").textContent = e.message; }
  }, 200);
}

storeForm.addEventListener("submit", async (evt) => {
  evt.preventDefault();
  $("#store-error").textContent = "";
  const key = storeKey();
  const body = { data_kind: storeForm.data_kind.value, data: $("#store-data").value, register: storeRegisterSpec(),
    rule: key.rule, omega: key.omega, delta: key.delta, steps: key.steps, shots: parseInt(storeForm.shots.value, 10) };
  $("#store-go").disabled = true;
  try {
    const run = await api("/api/store", body);
    location.hash = `store/${run.id}`;
  } catch (e) { $("#store-error").textContent = e.message; }
  finally { $("#store-go").disabled = false; }
});

async function openStore(id) {
  try {
    const run = await api(`/api/runs/${id}`);
    if (run.kind === "retrieve") { location.hash = `store/${run.parent}`; state.store.retrieve = run.id; return; }
    if (!state.store.run || state.store.run.id !== run.id) retrieveDamage = new Set();
    state.store.run = run;
    renderStore();
    if (isActive(run)) schedule("store", () => openStore(id));
  } catch (e) { $("#store-results").replaceChildren(h("div", { class: "empty", text: e.message })); }
}

function renderStore() {
  const run = state.store.run;
  const box = $("#store-results");
  const parts = [statusCard(run)];
  const s = run.summary || {}, res = run.results;
  if (s.register) {
    parts.push(h("div", { class: "panel" }, h("h2", { text: "Register and key" }),
      h("p", { class: "meta" }, `${s.register.spec} · ${s.blocks.length} block(s) · key ${s.key.rule.name} (Ω ${s.key.rule.omega}, Δ ${s.key.rule.delta}) × ${s.key.steps} steps · sequence ${s.sequence.duration_ns} ns at Ω = ${f(s.sequence.omega_rad_us, 2)} rad/µs`),
      h("p", { class: "meta", text: hardwareText(s.hardware) })));
  }
  if (res) parts.push(storeResults(run));
  if (run.status === "done") parts.push(retrievePanel(run));
  box.replaceChildren(...parts);
}

function storeResults(run) {
  const res = run.results, p = run.params;
  const last = res.blocks.map((b) => b.steps[b.steps.length - 1]);
  const meanP = last.reduce((a, b) => a + b.p_input, 0) / last.length;
  const xebOk = last.filter((b) => b.xeb !== undefined);
  const xebRatio = xebOk.length ? xebOk.reduce((a, b) => a + b.xeb / b.xeb_ideal, 0) / xebOk.length : null;
  const panel = h("div", { class: "panel" }, h("h2", { text: "What the register holds after storing" }),
    h("div", { class: "figures" },
      h("div", { class: "fig" }, h("div", { class: "label", text: "A reader without the key decodes" }),
        h("div", { class: "value" }, h("span", { class: "textbox", text: p.data_kind === "text" ? (res.eavesdrop_text || "∅") : res.eavesdrop_bits })),
        h("div", { class: "note", text: `${res.eavesdrop_bit_errors} of ${res.eavesdrop_bits.length} bits wrong (most frequent outcome per block)` })),
      h("div", { class: "fig" }, h("div", { class: "label", text: `Shots that still equal the input after ${res.steps} steps` }),
        h("div", { class: "value", text: pct(meanP) }), h("div", { class: "note", text: "Pasqal Cloud, mean over blocks" })),
      xebRatio !== null ? h("div", { class: "fig" }, h("div", { class: "label", text: "Cloud shots vs stored state (XEB ratio)" }),
        h("div", { class: "value", text: f(xebRatio, 2) }), h("div", { class: "note", text: "1 = the cloud sampled the same state that local emu-sv stored" })) : null));
  const blocks = h("div", { class: "blocks" });
  for (const b of res.blocks) {
    const xs = b.steps.map((st) => st.step);
    const cloudP = b.steps.map((st) => st.p_input), exP = b.steps.map((st) => st.exact_p_input ?? null);
    const cloudH = b.steps.map((st) => st.hamming), exH = b.steps.map((st) => st.exact_hamming ?? null);
    const reg = run.summary.register;
    const occ = b.occupation[b.occupation.length - 1];
    blocks.append(h("div", { class: "block" },
      h("h4", { text: `Block ${b.block}` }),
      h("div", { class: "meta" }, "input ", bitsView(b.input), h("br"), "most frequent outcome ", bitsView(b.eavesdrop_mode, b.input)),
      h("div", { class: "regview" }, drawRegister(reg, { values: occ, size: 220, title: "measured occupation", label: (i, v) => `atom ${i}: input ${b.input[i]}`, tipRows: (i, v) => [{ value: f(v, 3), name: "P(Rydberg) after storing, cloud" }] })),
      h("p", { class: "meta", text: "Fill: fraction of cloud shots with the atom in the Rydberg state after the last step." }),
      h("div", { class: "charts" },
        lineChart({ title: "P(measured = input)", xs, xTitle: "step", yMin: 0, yMax: 1, yFmt: (v) => f(v, 2),
          series: [{ name: "Pasqal Cloud", values: cloudP, color: css("--series-1") }, { name: "exact (local emu-sv)", values: exP, color: css("--series-2"), dash: true }] }),
        lineChart({ title: "Mean Hamming distance from input", xs, xTitle: "step", yMin: 0, yFmt: (v) => f(v, 1),
          series: [{ name: "Pasqal Cloud", values: cloudH, color: css("--series-1") }, { name: "exact (local emu-sv)", values: exH, color: css("--series-2"), dash: true }] })),
      dataTable(["bitstring", "count", "share", "bit errors"], b.top.map((t) => [t.bits, t.count, pct(t.frac), t.errors]), "Most frequent outcomes after the last step")));
  }
  panel.append(blocks);
  return panel;
}

// ---------------------------------------------------------------------------------- retrieval
let retrieveDamage = new Set();
function retrievePanel(storeRun) {
  const s = storeRun.summary;
  const reg = s.register;
  const exactOk = reg.N <= state.config.cloud_state_max_atoms;
  const panel = h("div", { class: "panel" }, h("h2", { text: "Retrieve" }),
    h("p", { class: "hint", text: "Give a key and a method. The pre-filled key is the one used to store. Change it to see what a wrong key gets." }));
  const method = h("div", { class: "seg", role: "radiogroup", "aria-label": "method" },
    h("label", {}, h("input", { type: "radio", name: "rmethod", value: "exact", checked: exactOk, disabled: !exactOk }), "exact (time-reversed on the emulator)"),
    h("label", {}, h("input", { type: "radio", name: "rmethod", value: "native", checked: !exactOk }), "native π-phase echo"));
  const keyBox = h("div", { class: "keyfields" });
  const k = s.key;
  const getKey = keyFields(keyBox, { rule: k.rule.name, steps: k.steps, omega: k.rule.omega, delta: k.rule.delta });
  const drift = h("input", { type: "range", min: 0, max: 0.05, step: 0.0025, value: 0, "aria-label": "drift" });
  const driftLab = h("div", { class: "meta", text: "0 % of the spacing" });
  drift.addEventListener("input", () => { driftLab.textContent = `${(drift.value * 100).toFixed(2)} % of the spacing (≈ ${(drift.value * (s.hardware?.spacing_um || 6.4) * 1000).toFixed(0)} nm)`; });
  const shots = h("input", { type: "number", min: 100, max: 2000, step: 100, value: storeRun.params.shots, "aria-label": "shots" });
  const dmgBox = h("div", { class: "regview" });
  const drawDmg = () => dmgBox.replaceChildren(drawRegister(reg, { values: [...s.blocks[0]].map(Number), damage: retrieveDamage, size: 220, title: "click atoms to damage",
    label: (i) => `atom ${i}${retrieveDamage.has(i) ? " (damaged)" : ""}`, onClick: (i) => { retrieveDamage.has(i) ? retrieveDamage.delete(i) : retrieveDamage.add(i); drawDmg(); } }));
  drawDmg();
  const err = h("p", { class: "error", role: "alert" });
  const go = h("button", { class: "primary", type: "button", text: "Retrieve on Pasqal Cloud" });
  go.addEventListener("click", async () => {
    err.textContent = "";
    const kk = getKey();
    const m = panel.querySelector("input[name=rmethod]:checked").value;
    go.disabled = true;
    try {
      const run = await api("/api/retrieve", { store_id: storeRun.id, method: m, rule: kk.rule, omega: kk.omega, delta: kk.delta, steps: kk.steps,
        damage: m === "exact" ? [...retrieveDamage] : [], drift: parseFloat(drift.value), shots: parseInt(shots.value, 10) });
      state.store.retrieve = run.id;
      loadRetrievals();
    } catch (e) { err.textContent = e.message; }
    finally { go.disabled = false; }
  });
  panel.append(h("div", { class: "retrieve-form" },
    h("div", { class: "wide" }, method),
    h("div", {}, h("b", { text: "Key" }), keyBox),
    h("div", {}, h("b", { text: "Damage (exact only)" }), h("p", { class: "meta", text: "Click atoms to flip them in the stored state (X error) before retrieving." }), dmgBox),
    h("div", {}, h("b", { text: "Atom drift" }), h("p", { class: "meta", text: "Every atom moves by a Gaussian amount between storing and retrieving (exact). For the native echo, the whole sequence runs on drifted atoms." }), drift, driftLab,
      h("label", { style: "margin-top:10px" }, "Shots", shots))),
    go, err, h("div", { id: "retrievals" }));
  setTimeout(loadRetrievals, 0);
  return panel;
}

async function loadRetrievals() {
  const holder = $("#retrievals");
  if (!holder || !state.store.run) return;
  const all = (await api("/api/runs")).filter((r) => r.kind === "retrieve" && r.parent === state.store.run.id);
  if (!all.length) { holder.replaceChildren(); return; }
  if (!state.store.retrieve || !all.find((r) => r.id === state.store.retrieve)) state.store.retrieve = all[0].id;
  const list = h("table", { class: "table" }, h("thead", {}, h("tr", {}, ["Retrieval", "Status", "Started"].map((c) => h("th", { text: c })))),
    h("tbody", {}, all.map((r) => h("tr", { class: "click", onclick: () => { state.store.retrieve = r.id; loadRetrievals(); } },
      h("td", {}, r.id === state.store.retrieve ? "▸ " : "", r.title), h("td", {}, h("span", { class: `badge ${r.status}`, text: r.status })), h("td", { text: when(r.created) })))));
  const run = await api(`/api/runs/${state.store.retrieve}`);
  holder.replaceChildren(h("h3", { text: "Retrievals of this store" }), list, statusCard(run), run.results ? retrieveResults(run) : h("div"));
  if (isActive(run) || all.some((r) => r.status === "running" || r.status === "queued")) schedule("retrieve", loadRetrievals);
}

function retrieveResults(run) {
  const r = run.results, s = run.summary;
  const ok = r.bit_errors === 0;
  const head = h("div", { class: "figures" },
    h("div", { class: "fig" }, h("div", { class: "label", text: "Recovered" }),
      h("div", { class: "value big" }, h("span", { class: "textbox", text: r.text !== undefined ? (r.text || "∅") : r.bits })),
      r.original_text !== undefined ? h("div", { class: "note" }, "stored: ", h("span", { class: "textbox", style: "font-size:13px", text: r.original_text })) : null),
    h("div", { class: "fig" }, h("div", { class: "label", text: "Bit errors" }),
      h("div", { class: "value", style: `color:${ok ? css("--good-text") : css("--critical")}`, text: `${ok ? "✓" : "✗"} ${r.bit_errors} of ${r.n_bits}` }),
      h("div", { class: "note", text: ok ? "exact match (most frequent outcome per block)" : `per-atom majority: ${r.bit_errors_majority} wrong` })),
    h("div", { class: "fig" }, h("div", { class: "label", text: "Key used" }),
      h("div", { class: "value", style: "font-size:16px", text: `${s.key.rule.name} × ${s.key.steps}` }),
      h("div", { class: "note", text: s.key_matches ? "same as the store key" : `store key was ${s.store_key.rule.name} × ${s.store_key.steps}` })));
  const blocks = h("div", { class: "blocks" });
  for (const b of r.blocks) {
    const xs = b.times.map((t) => (t.leg === "forward" ? `f${t.step}` : `r${t.step}`));
    blocks.append(h("div", { class: "block" }, h("h4", { text: `Block ${b.block}` }),
      h("div", { class: "meta" }, "stored ", bitsView(b.input), h("br"), "decoded ", bitsView(b.decoded, b.input), ` (${b.decoded_errors} wrong)`),
      h("div", { class: "charts" },
        lineChart({ title: "P(measured = stored data)", sub: s.method === "native" ? "f = forward (store) leg, r = π-phase reverse leg" : "r = steps of the time-reversed key evolution", xs, yMin: 0, yMax: 1,
          series: [{ name: "Pasqal Cloud", values: b.times.map((t) => t.p_input), color: css("--series-1") }, { name: "exact (local emu-sv)", values: b.times.map((t) => t.exact_p_input ?? null), color: css("--series-2"), dash: true }] }),
        lineChart({ title: "Mean Hamming distance", xs, yMin: 0, yFmt: (v) => f(v, 1),
          series: [{ name: "Pasqal Cloud", values: b.times.map((t) => t.hamming), color: css("--series-1") }, { name: "exact (local emu-sv)", values: b.times.map((t) => t.exact_hamming ?? null), color: css("--series-2"), dash: true }] })),
      dataTable(["bitstring", "count", "share", "bit errors"], b.top.map((t) => [t.bits, t.count, pct(t.frac), t.errors]), "Most frequent outcomes at the end")));
  }
  const last = r.blocks.map((b) => b.times[b.times.length - 1]).filter((t) => t.xeb !== undefined);
  const check = last.length ? h("p", { class: "meta", text: `Cross-check: cloud shots vs the local exact distribution, XEB ratio ${last.map((t) => f(t.xeb / t.xeb_ideal, 3)).join(", ")} (1 = same distribution).` }) : null;
  return h("div", {}, head, check, blocks);
}

// ================================================================================================= NETWORK
let netKey = null;
let netTokens = { tokens: [], seeds: [] };
let tokTimer = null;

async function tokenizeNow() {
  const text = $("#net-text").value;
  const out = await api("/api/tokenize", { text });
  // keep seed choices for tokens that did not change position
  const old = netTokens;
  netTokens = { tokens: out.tokens, seeds: out.tokens.map((t, i) => (old.tokens[i] === t ? old.seeds[i] : out.seeds[i])) };
  renderChips();
}
function renderChips() {
  const box = $("#net-chips");
  box.replaceChildren(...netTokens.tokens.map((t, i) => h("button", { type: "button", class: `chip${netTokens.seeds[i] ? " seed" : ""}`, "aria-pressed": String(!!netTokens.seeds[i]),
    onclick: () => { netTokens.seeds[i] = 1 - netTokens.seeds[i]; renderChips(); } }, h("span", { class: "ix", text: String(i) }), t)));
  const n = netTokens.tokens.length;
  const lim = state.config ? state.config.max_atoms : 25;
  $("#net-count").textContent = `${n} tokens → ${n} atoms · ${netTokens.seeds.reduce((a, b) => a + b, 0)} seeds` + (n > lim ? ` (too many: at most ${lim})` : n < 3 ? " (need at least 3)" : "");
  const key = netKey ? netKey() : { steps: 4 };
  $("#net-plan").textContent = `1 Pasqal Cloud job: ${n} atoms, measured after each of ${key.steps} steps, ${$("#net-shots").value} shots per step.`;
}
$("#net-text").addEventListener("input", () => { clearTimeout(tokTimer); tokTimer = setTimeout(tokenizeNow, 250); });
$("#net-shots").addEventListener("input", renderChips);

$("#net-form").addEventListener("submit", async (evt) => {
  evt.preventDefault();
  $("#net-error").textContent = "";
  const key = netKey();
  $("#net-go").disabled = true;
  try {
    const run = await api("/api/network", { text: $("#net-text").value, tokens: netTokens.tokens, seeds: netTokens.seeds, layout: $("#net-layout").value,
      rule: key.rule, omega: key.omega, delta: key.delta, steps: key.steps, shots: parseInt($("#net-shots").value, 10), exact: $("#net-exact").checked });
    location.hash = `network/${run.id}`;
  } catch (e) { $("#net-error").textContent = e.message; }
  finally { $("#net-go").disabled = false; }
});

async function openNetwork(id) {
  try {
    const run = await api(`/api/runs/${id}`);
    if (run.kind === "probe") { state.net.probe = run.id; location.hash = `network/${run.parent}`; return; }
    if (!state.net.run || state.net.run.id !== run.id) { state.net.step = null; state.net.source = "cloud"; state.net.selected = null; }
    state.net.run = run;
    renderNetwork();
    if (isActive(run)) schedule("net", () => openNetwork(id));
  } catch (e) { $("#net-results").replaceChildren(h("div", { class: "empty", text: e.message })); }
}

function renderNetwork() {
  const run = state.net.run;
  const parts = [statusCard(run)];
  const s = run.summary || {};
  if (s.register) parts.push(h("div", { class: "panel" }, h("h2", { text: "Register and rule" }),
    h("p", { class: "meta", text: `${s.register.spec} · rule ${run.params.rule.name} (Ω ${run.params.rule.omega}, Δ ${run.params.rule.delta}) × ${run.params.steps} steps · ${run.params.shots} shots per step · sequence ${s.sequence.duration_ns} ns` }),
    h("p", { class: "meta", text: hardwareText(s.hardware) })));
  if (run.results) parts.push(networkResults(run));
  $("#net-results").replaceChildren(...parts);
  if (run.results) loadProbes();
}

function edgesFor(run, k, source) {
  const st = run.results.steps[k];
  if (source === "cloud") return st.edges.map((e) => ({ ...e, w: e.mi }));
  const ex = run.summary.exact && run.summary.exact[k];
  if (!ex) return [];
  const M = source === "quantum" ? ex.quantum_mi : ex.classical_mi;
  const thr = st.threshold;
  const out = [];
  for (let i = 0; i < M.length; i++) for (let j = i + 1; j < M.length; j++)
    if (M[i][j] > thr) out.push({ i, j, w: M[i][j], mi: M[i][j], corr: st.corr[i][j] });
  return out;
}

function drawNetwork(run, k, source, probe) {
  const reg = run.summary.register, tokens = run.params.tokens, layout = run.params.layout;
  const st = run.results.steps[k];
  const act = source === "cloud" ? st.activation : run.summary.exact[k].activation;
  const edges = edgesFor(run, k, source);
  const W = 900, pad = layout === "ring" ? 90 : 40;
  const pts = reg.coords;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const minx = Math.min(...xs), maxx = Math.max(...xs), miny = Math.min(...ys), maxy = Math.max(...ys);
  const flat = maxy - miny < 1;
  const sc = Math.min((W - 2 * pad) / Math.max(maxx - minx, 1), flat ? (layout === "zigzag" ? 160 : 80) : 420 / Math.max(maxy - miny, 1));
  const arcRoom = flat ? Math.min(220, ((maxx - minx) * sc) / 3) : 30;
  const H = (maxy - miny) * sc + arcRoom + pad + 46;
  const P = (p) => [pad + (p[0] - minx) * sc + ((W - 2 * pad) - (maxx - minx) * sc) / 2, pad + arcRoom + (p[1] - miny) * sc];
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "token network" });
  // physical couplings (faint)
  for (const [i, j] of reg.neighbours) {
    const a = P(pts[i]), b = P(pts[j]);
    svg("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: css("--grid"), "stroke-width": 1 }, root);
  }
  const wmax = Math.max(1e-9, ...edges.map((e) => e.w));
  let top = Math.min(...pts.map((p) => P(p)[1])) - 42;
  for (const e of [...edges].sort((a, b) => a.w - b.w)) {
    const a = P(pts[e.i]), b = P(pts[e.j]);
    const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy);
    const physical = Math.hypot(pts[e.i][0] - pts[e.j][0], pts[e.i][1] - pts[e.j][1]);
    let d;
    if (layout === "ring" || physical < 1.01) d = `M${a[0]},${a[1]}L${b[0]},${b[1]}`;
    else {
      const bow = Math.min(0.42 * len, arcRoom + 10);
      let nx = dy / len, ny = -dx / len;
      if (ny > 0) { nx = -nx; ny = -ny; } // bow upwards
      const cy = (a[1] + b[1]) / 2 + ny * bow;
      d = `M${a[0]},${a[1]}Q${(a[0] + b[0]) / 2 + nx * bow},${cy} ${b[0]},${b[1]}`;
      top = Math.min(top, (a[1] + 2 * cy + b[1]) / 4 - 10);
    }
    const color = e.corr >= 0 ? css("--pos") : css("--neg");
    const path = svg("path", { d, fill: "none", stroke: color, "stroke-width": (1 + 5 * e.w / wmax).toFixed(2), "stroke-opacity": 0.85, "stroke-linecap": "round" }, root);
    const hit = svg("path", { d, fill: "none", stroke: "transparent", "stroke-width": 12 }, root);
    hit.addEventListener("pointermove", (evt) => {
      path.setAttribute("stroke-opacity", 1);
      showTip(evt, `${tokens[e.i]} — ${tokens[e.j]}`, [{ value: `${f(e.mi, 4)} bit`, name: "mutual information", color }, { value: f(e.corr, 4), name: "connected correlation" }, { value: String(Math.abs(e.i - e.j)), name: "tokens apart" }]);
    });
    hit.addEventListener("pointerleave", () => { path.setAttribute("stroke-opacity", 0.85); hideTip(); });
  }
  const reached = probe ? new Set(probe.reached) : new Set();
  const many = tokens.length > 12 && flat;
  const ringC = [xs.reduce((a, b) => a + b, 0) / xs.length, ys.reduce((a, b) => a + b, 0) / ys.length];
  pts.forEach((p, i) => {
    const [cx, cy] = P(p);
    const g = svg("g", { tabindex: 0, style: "cursor:pointer" }, root);
    if (reached.has(i)) svg("circle", { cx, cy, r: 17, fill: "none", stroke: css("--series-2"), "stroke-width": 3 }, g);
    if (probe && probe.token === i) svg("circle", { cx, cy, r: 17, fill: "none", stroke: css("--text"), "stroke-width": 2, "stroke-dasharray": "3 3" }, g);
    svg("circle", { cx, cy, r: 11, fill: seqColor(act[i]), stroke: run.summary.seeds[i] ? css("--text") : css("--axis"), "stroke-width": run.summary.seeds[i] ? 2.5 : 1 }, g);
    if (state.net.selected === i) svg("circle", { cx, cy, r: 14, fill: "none", stroke: css("--series-1"), "stroke-width": 2 }, g);
    let lx = cx, ly = cy + 31, anchor = many ? "end" : "middle", rot = many;
    if (layout === "zigzag" && p[1] < miny + 0.1) { ly = cy - 22; anchor = many ? "start" : "middle"; }
    if (layout === "ring") {
      const ux = p[0] - ringC[0], uy = p[1] - ringC[1], un = Math.hypot(ux, uy) || 1;
      lx = cx + (ux / un) * 24; ly = cy + (uy / un) * 24 + 4;
      anchor = ux / un > 0.3 ? "start" : ux / un < -0.3 ? "end" : "middle"; rot = false;
    }
    const t = svg("text", { x: lx, y: ly, "text-anchor": anchor, text: tokens[i] }, g);
    if (rot) t.setAttribute("transform", `rotate(-35 ${lx} ${ly})`);
    g.addEventListener("pointermove", (evt) => showTip(evt, `${i}: ${tokens[i]}${run.summary.seeds[i] ? " (seed)" : ""}`, [
      { value: f(act[i], 3), name: source === "cloud" ? "activation (cloud)" : "activation (exact)" },
      ...(source === "cloud" ? [{ value: `± ${f(st.activation_err[i], 3)}`, name: "shot noise" }] : []),
      { value: `${f(st.strength[i], 3)} bit`, name: "link strength (cloud)" }]));
    g.addEventListener("pointerleave", hideTip);
    const select = () => { state.net.selected = state.net.selected === i ? null : i; renderNetwork(); };
    g.addEventListener("click", select);
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(); } });
  });
  top = Math.max(0, Math.min(top, H));
  root.setAttribute("viewBox", `0 ${top} ${W} ${H - top}`);
  return root;
}

function networkResults(run) {
  const steps = run.results.steps;
  const k = Math.min(state.net.step ?? steps.length - 1, steps.length - 1);
  state.net.step = k;
  const hasExact = !!(run.summary.exact && run.summary.exact.length);
  const src = hasExact ? state.net.source : "cloud";
  const st = steps[k];
  const range = h("input", { type: "range", min: 1, max: steps.length, step: 1, value: k + 1, "aria-label": "step" });
  range.addEventListener("input", () => { state.net.step = parseInt(range.value, 10) - 1; renderNetwork(); });
  const srcSel = h("select", { "aria-label": "network source" }, h("option", { value: "cloud", text: "measured on Pasqal Cloud (shots)" }),
    hasExact ? h("option", { value: "classical", text: "exact classical MI (local emu-sv)" }) : null,
    hasExact ? h("option", { value: "quantum", text: "exact quantum Rényi-2 MI (local emu-sv)" }) : null);
  srcSel.value = src;
  srcSel.addEventListener("change", () => { state.net.source = srcSel.value; renderNetwork(); });
  const probe = state.net.probeRun && state.net.probeRun.results && state.net.probeRun.params.network_id === run.id ? { token: state.net.probeRun.results.token, reached: state.net.probeRun.results.steps[k].reached } : null;
  const m = st.measures;
  const ex = hasExact ? run.summary.exact[k] : null;
  const exm = ex ? (src === "quantum" ? ex.measures_quantum : ex.measures_classical) : null;
  const fig = (label, v, note) => h("div", { class: "fig" }, h("div", { class: "label", text: label }), h("div", { class: "value", text: v }), note ? h("div", { class: "note", text: note }) : null);
  const panel = h("div", { class: "panel" }, h("h2", { text: "Token network" }),
    h("div", { class: "toolbar" }, h("label", {}, "Step", range, h("b", { text: `${k + 1} / ${steps.length}` })), h("label", {}, "Links from", srcSel)),
    legend([{ name: "fire together (+ correlation)", color: css("--pos"), kind: "line" }, { name: "exclude each other (− correlation)", color: css("--neg"), kind: "line" },
      { name: "seed (excited at start)", color: css("--text"), kind: "ring" }, ...(probe ? [{ name: "reached by the probed token (≥ 3σ)", color: css("--series-2"), kind: "ring" }] : [])]),
    h("p", { class: "meta", text: "Node fill: activation (share of shots excited, light = 0, dark = 1). Line width: mutual information. Grey hairlines: nearest-neighbour atoms. Click a token to select it for a probe." }),
    h("div", { class: "netwrap" }, drawNetwork(run, k, src, probe)),
    h("div", { class: "figures" },
      fig("Links (≥ shuffle-null 99 %)", String(src === "cloud" ? m.links : edgesFor(run, k, src).length), `null threshold ${f(st.threshold, 4)} bit`),
      fig("Total MI", `${f(src === "cloud" ? m.total_mi : exm.total_mi, 3)} bit`, src === "cloud" && exm ? `exact classical ${f(ex.measures_classical.total_mi, 3)}` : null),
      fig("Mean reach", `${f(src === "cloud" ? m.mean_reach : exm.mean_reach, 2)} tokens`, `max ${src === "cloud" ? m.max_reach : exm.max_reach}`),
      fig("Clustering", f(src === "cloud" ? m.clustering : exm.clustering, 3), "Hillberry et al. C"),
      fig("Disparity", f(src === "cloud" ? m.disparity : exm.disparity, 3), "Hillberry et al. Y")),
    st.check ? h("p", { class: `callout${st.check.max_z > 4 ? " warn" : ""}`, text: `Cross-check at step ${k + 1}: cloud activations differ from the exact ones by at most ${f(st.check.max_abs_diff, 3)} (max ${f(st.check.max_z, 1)} σ of shot noise)${st.check.max_z > 4 ? ", which is more than shot noise explains" : ", consistent with shot noise"}.` }) : null);
  const tokens = run.params.tokens;
  panel.append(h("div", { class: "charts", style: "grid-template-columns:1fr" },
    columnChart({ title: `Activation at step ${k + 1}`, sub: "share of shots in which the token's atom is excited", labels: tokens.map((t, i) => `${i} ${t}`), yMin: 0, yMax: 1,
      bars: { name: "Pasqal Cloud", values: st.activation, color: css("--series-1") }, dots: ex ? { name: "exact (local emu-sv)", values: ex.activation, color: css("--series-2") } : null })));
  const xs = steps.map((x) => x.step);
  const ser = (fn, exFn) => [{ name: "Pasqal Cloud", values: steps.map(fn), color: css("--series-1") }, ...(hasExact ? [{ name: "exact classical (local emu-sv)", values: run.summary.exact.map(exFn), color: css("--series-2"), dash: true }] : [])];
  panel.append(h("h3", { text: "Across steps" }), h("div", { class: "charts" },
    lineChart({ title: "Total mutual information (bit)", xs, xTitle: "step", yMin: 0, series: ser((x) => x.measures.total_mi, (e) => e.measures_classical.total_mi) }),
    lineChart({ title: "Mean reach of links (tokens)", xs, xTitle: "step", yMin: 0, series: ser((x) => x.measures.mean_reach, (e) => e.measures_classical.mean_reach) }),
    lineChart({ title: "Links", xs, xTitle: "step", yMin: 0, series: [{ name: "Pasqal Cloud", values: steps.map((x) => x.measures.links), color: css("--series-1") }] }),
    lineChart({ title: "Clustering C", xs, xTitle: "step", yMin: 0, series: ser((x) => x.measures.clustering, (e) => e.measures_classical.clustering) })));
  // probe controls
  const sel = state.net.selected;
  const probeBtn = h("button", { class: "ghost", type: "button", disabled: sel === null, text: sel === null ? "Select a token in the graph to probe it" : `Probe the influence of “${tokens[sel]}” (flip its seed, 1 cloud job)` });
  const perr = h("p", { class: "error", role: "alert" });
  probeBtn.addEventListener("click", async () => {
    probeBtn.disabled = true;
    try { const r = await api("/api/probe", { network_id: run.id, token: sel }); state.net.probe = r.id; loadProbes(); }
    catch (e) { perr.textContent = e.message; probeBtn.disabled = false; }
  });
  panel.append(h("h3", { text: "Influence probe" }), h("p", { class: "meta", text: "Flip one token's seed and rerun the same evolution. The change in every other token's activation shows how far the rule carries that token's influence." }), probeBtn, perr, h("div", { id: "probes" }));
  return panel;
}

function probeRange(row, tok) {
  const others = (a) => (a || []).filter((_, i) => i !== tok).map(Math.abs);
  const m = Math.max(0.05, ...others(row.delta), ...others(row.exact_delta));
  return Math.ceil(m * 1.15 * 20) / 20;
}

async function loadProbes() {
  const holder = $("#probes");
  const run = state.net.run;
  if (!holder || !run) return;
  const all = (await api("/api/runs")).filter((r) => r.kind === "probe" && r.parent === run.id);
  if (!all.length) { holder.replaceChildren(); return; }
  if (!state.net.probe || !all.find((r) => r.id === state.net.probe)) state.net.probe = all[0].id;
  const pr = await api(`/api/runs/${state.net.probe}`);
  const changed = !state.net.probeRun || state.net.probeRun.id !== pr.id || state.net.probeRun.status !== pr.status;
  state.net.probeRun = pr;
  const list = h("table", { class: "table" }, h("tbody", {}, all.map((r) => h("tr", { class: "click", onclick: () => { state.net.probe = r.id; state.net.probeRun = null; loadProbes(); } },
    h("td", {}, r.id === state.net.probe ? "▸ " : "", r.title), h("td", {}, h("span", { class: `badge ${r.status}`, text: r.status })), h("td", { text: when(r.created) })))));
  const parts = [list, statusCard(pr)];
  if (pr.results) {
    const k = Math.min(state.net.step ?? pr.results.steps.length - 1, pr.results.steps.length - 1);
    const row = pr.results.steps[k];
    const tokens = run.params.tokens;
    const tok = pr.results.token;
    const masked = (a) => a && a.map((v, i) => (i === tok ? null : v));
    parts.push(h("p", { class: "meta", text: `Step ${k + 1}: tokens reached at ≥ 3σ: ${row.reached.length ? row.reached.map((i) => tokens[i]).join(", ") : "none"}. Rings in the graph above mark them.` }),
      columnChart({ title: `Change in activation at step ${k + 1} after flipping “${tokens[pr.results.token]}”`, sub: "probe minus base run, both on Pasqal Cloud. Blue bar: more excited, red bar: less. Dots: exact change. ● = moved by ≥ 3σ. The flipped token itself is left out.",
        labels: tokens.map((t, i) => `${i} ${t}`), yMin: -probeRange(row, tok), yMax: probeRange(row, tok),
        bars: { name: "Δ activation (cloud)", values: masked(row.delta), color: css("--pos") }, colorFn: (v) => (v >= 0 ? css("--pos") : css("--neg")),
        dots: row.exact_delta ? { name: "Δ exact (local emu-sv)", values: masked(row.exact_delta), color: css("--series-2") } : null,
        marks: row.z.map((z, i) => (i === tok ? "flipped" : Math.abs(z) >= 3 ? "●" : "")) }));
  }
  holder.replaceChildren(...parts);
  if (changed && pr.results) renderNetwork();
  if (isActive(pr)) schedule("probe", loadProbes);
}

// ================================================================================================= RUNS
async function loadRuns() {
  const runs = await api("/api/runs");
  const tb = $("#runs-table tbody");
  tb.replaceChildren(...runs.map((r) => h("tr", { class: "click", onclick: () => {
    const tab = r.kind === "store" || r.kind === "retrieve" ? "store" : "network";
    if (r.kind === "retrieve") state.store.retrieve = r.id;
    if (r.kind === "probe") state.net.probe = r.id;
    location.hash = `${tab}/${r.kind === "retrieve" || r.kind === "probe" ? r.parent : r.id}`;
  } }, h("td", { text: when(r.created) }), h("td", { text: r.kind }), h("td", { text: r.title || r.id }),
  h("td", {}, h("span", { class: `badge ${r.status}`, text: r.status }), r.error ? h("div", { class: "meta", text: r.error.slice(0, 160) }) : null), h("td", { text: String(r.n_jobs) }))));
}
$("#runs-refresh").addEventListener("click", loadRuns);

// ================================================================================================= init
async function init() {
  state.config = await api("/api/config");
  $("#runs-dir").textContent = state.config.runs_dir;
  const pill = $("#conn-pill");
  if (state.config.credentials_missing.length) {
    pill.textContent = `credentials missing: ${state.config.credentials_missing.join(", ")}`;
    pill.className = "pill bad";
  } else { pill.textContent = "Pasqal Cloud credentials found"; pill.className = "pill"; }
  $("#conn-test").addEventListener("click", async () => {
    pill.textContent = "connecting…"; pill.className = "pill";
    try {
      const r = await api("/api/connection", {});
      pill.textContent = "Pasqal Cloud connected"; pill.className = "pill ok";
      pill.title = `device specs visible to this project: ${r.devices.join(", ")}`;
    } catch (e) { pill.textContent = `connection failed: ${e.message.slice(0, 80)}`; pill.className = "pill bad"; }
  });
  // store form
  fillSizes();
  $("#store-geom").addEventListener("change", () => { fillSizes(); storePreview(); });
  $("#store-size").addEventListener("change", storePreview);
  $("#store-data").addEventListener("input", storePreview);
  storeForm.querySelectorAll("input[name=data_kind]").forEach((r) => r.addEventListener("change", () => {
    $("#store-data").value = storeForm.data_kind.value === "text" ? "Hi!" : "1011001110";
    storePreview();
  }));
  storeKey = keyFields($("#store-key"), { rule: "edge", steps: 4, onChange: storePreview });
  storePreview();
  // network form
  netKey = keyFields($("#net-key"), { rule: "goldilocks", steps: 4, onChange: renderChips });
  await tokenizeNow();
  route();
}
init().catch((e) => { document.body.prepend(h("p", { class: "error", style: "padding:12px 24px", text: `Could not start: ${e.message}` })); });
