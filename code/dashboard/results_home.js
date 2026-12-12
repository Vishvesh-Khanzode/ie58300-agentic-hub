const R = DATA.runs, K = DATA.kpis, CASES = DATA.cases;
const by = {}; R.forEach(r => by[r.folder + "|" + r.case] = r);
const get = (f, c) => by[f + "|" + c];
const KW = {}; K.forEach(k => KW[k[0]] = k);
const GROUPS = [["Base", ["BASE"]], ["Inbound delay", ["C1", "C2"]], ["Bay closure", ["BC1"]], ["Demand variation", ["D1", "D2", "D3"]], ["Road closure", ["R1", "R2", "R3"]]];
const fmt = (v, d) => v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toLocaleString("en-US", {maximumFractionDigits: d === undefined ? (Math.abs(v) < 10 && v % 1 ? 1 : 0) : d});
const tip = document.getElementById("tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block"; const x = Math.min(e.clientX + 14, innerWidth - 380); tip.style.left = x + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hideTip() { tip.style.display = "none"; }
function hoverable(el, html) { el.addEventListener("mousemove", e => showTip(e, html)); el.addEventListener("mouseleave", hideTip); }
const rel = (r) => r.path + "/";
const lowFirst = s => s.charAt(0).toLowerCase() + s.slice(1);
const compact = v => { const a = Math.abs(v); return a >= 1e6 ? (v / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M" : a >= 1e4 ? Math.round(v / 1e3) + "k" : fmt(v, 0); };

document.getElementById("meta").textContent = `Pages built ${DATA.generated} from ${R.length} runs · code version ${DATA.versions.join(", ") || "unknown"}`;
document.querySelectorAll("#tabs a").forEach(a => a.addEventListener("click", () => { document.querySelectorAll("#tabs a").forEach(b => b.classList.remove("on")); a.classList.add("on"); }));

// judge a change: returns [class, arrow, text]
function judge(key, a, g) {
  if (a === null || a === undefined || g === null || g === undefined) return ["na", "", "—"];
  const d = g - a, dir = KW[key][3];
  const pct = a !== 0 ? (100 * d / Math.abs(a)) : null;
  const txt = Math.abs(d) < 1e-9 ? "same" : (pct !== null && Math.abs(a) >= 5 ? (d > 0 ? "+" : "−") + fmt(Math.abs(pct), Math.abs(pct) < 10 ? 1 : 0) + "%" : (d > 0 ? "+" : "−") + fmt(Math.abs(d)));
  if (Math.abs(d) < 1e-9) return ["same", "", txt];
  if (dir === "none") return ["same", d > 0 ? "▲" : "▼", txt];
  const better = dir === "lower" ? d < 0 : d > 0;
  return [better ? "good" : "bad", d < 0 ? "▼" : "▲", txt];
}

// ---------------- headline: at a glance
function glance() {
  const t = document.getElementById("glance");
  let h = "<thead><tr><th class='l'>Case</th>" + K.map(k => `<th data-k="${k[0]}" style="cursor:pointer;white-space:normal;min-width:86px" title="${k[2]}"><a>${k[1]}</a></th>`).join("") + "</tr></thead><tbody>";
  GROUPS.forEach(([gname, cs]) => {
    const present = cs.filter(c => CASES.includes(c)); if (!present.length) return;
    h += `<tr class="grp"><td colspan="${K.length + 1}">${gname}</td></tr>`;
    present.forEach(c => {
      const a = get("conventional", c), g = get("agentic", c);
      h += `<tr><td class="l" style="white-space:normal;min-width:170px;max-width:230px"><b>${c}</b> <span class="small">${DATA.caseText[c] || ""}</span></td>`;
      K.forEach(k => {
        const va = a ? a.kpi[k[0]] : null, vg = g ? g.kpi[k[0]] : null;
        const [cls, arr, txt] = judge(k[0], va, vg);
        h += `<td class="${cls}" data-c="${c}" data-k="${k[0]}">${arr} ${txt}</td>`;
      });
      h += "</tr>";
    });
  });
  t.innerHTML = h + "</tbody>";
  t.querySelectorAll("td[data-k]").forEach(td => {
    const c = td.dataset.c, k = td.dataset.k, a = get("conventional", c), g = get("agentic", c);
    hoverable(td, `<b>${c} · ${KW[k][1]}</b><br>Conventional: ${fmt(a ? a.kpi[k] : null)}<br>Agentic: ${fmt(g ? g.kpi[k] : null)}<br><span class="small">${KW[k][2]}</span>`);
  });
  t.querySelectorAll("th[data-k]").forEach(th => th.addEventListener("click", () => { document.getElementById("kpiSel").value = th.dataset.k; detail(); document.getElementById("detailTitle").scrollIntoView({behavior: "smooth"}); }));
}

// ---------------- headline: one measure in full
function fillSel(id, keys, def) { const s = document.getElementById(id); s.innerHTML = keys.map(k => `<option value="${k[0]}">${k[1]}</option>`).join(""); s.value = def; }
function detail() {
  const key = document.getElementById("kpiSel").value, kw = KW[key];
  document.getElementById("detailTitle").textContent = kw[1] + " in full";
  document.getElementById("detailLead").textContent = kw[2] + (kw[3] === "lower" ? " Lower is better." : "");
  let h = "<thead><tr><th class='l'>Case</th><th>Conventional</th><th>Agentic</th><th>Change</th><th class='old'>Own rules, no talking<br>(old run B)</th><th class='old'>Agentic with replay<br>(hindsight)</th></tr></thead><tbody>";
  GROUPS.forEach(([gname, cs]) => {
    const present = cs.filter(c => CASES.includes(c)); if (!present.length) return;
    h += `<tr class="grp"><td colspan="6">${gname}</td></tr>`;
    present.forEach(c => {
      const a = get("conventional", c), g = get("agentic", c), b = get("earlier__same-rules", c), rp = get("earlier__agentic-replay", c);
      const va = a ? a.kpi[key] : null, vg = g ? g.kpi[key] : null; const [cls, arr, txt] = judge(key, va, vg);
      const d = (va === null || vg === null || va === undefined || vg === undefined) ? null : vg - va;
      h += `<tr><td class="l"><b>${c}</b> <span class="small">${DATA.caseText[c] || ""}</span></td><td>${fmt(va)}</td><td><b>${fmt(vg)}</b></td>` +
           `<td class="${cls}">${arr} ${d === null ? "—" : (d > 0 ? "+" : "") + fmt(d)} <span class="small">(${txt})</span></td>` +
           `<td class="old">${fmt(b ? b.kpi[key] : null)}</td><td class="old">${fmt(rp ? rp.kpi[key] : null)}</td></tr>`;
    });
  });
  document.getElementById("detail").innerHTML = h + "</tbody>";
}

// ---------------- effect of each part
function partCharts() {
  const key = document.getElementById("partKpi").value, kw = KW[key], grid = document.getElementById("partGrid");
  const cases = CASES.filter(c => Object.keys(DATA.parts).some(p => get(p, c)) && get("agentic", c));
  if (!cases.length) { grid.innerHTML = "<p class='small'>No one-off runs in the outputs yet (run_all.py runs them on C1, C2, BC1 and D2).</p>"; return; }
  grid.innerHTML = "";
  cases.forEach(c => {
    const g = get("agentic", c);
    const rows = Object.entries(DATA.parts).map(([f, txt]) => { const r = get(f, c); const v = r && r.kpi[key] !== undefined && g.kpi[key] !== undefined ? r.kpi[key] - g.kpi[key] : null; return {f, txt, v, r}; });
    const sign = kw[3] === "lower" ? 1 : (kw[3] === "higher" ? -1 : 1);
    const valid = rows.filter(x => x.v !== null);
    const best = valid.slice().sort((p, q) => sign * q.v - sign * p.v)[0];
    const title = best && sign * best.v > 0 ? `${c}: ${lowFirst(best.txt)} ${/^(Requests|Shared reports)/.test(best.txt) ? "do" : "does"} the most for ${lowFirst(kw[1])}` : `${c}: no single part changes ${lowFirst(kw[1])} on its own`;
    const card = document.createElement("div"); card.className = "card";
    card.innerHTML = `<h3>${title}</h3><p class="note">Full agentic: ${fmt(g.kpi[key])} · bar = change when the part is switched off</p>`;
    const W = 340, rowH = 30, H = rows.length * rowH + 26, L = 172, PR = 56;
    const m = Math.max(1, ...valid.map(x => Math.abs(x.v)));
    const x0 = L + (W - L - PR) / 2, sc = (W - L - PR) / 2 / m;
    let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${title}"><line class="gridl" x1="${x0}" x2="${x0}" y1="4" y2="${H - 18}"/>`;
    rows.forEach((x, i) => {
      const y = 8 + i * rowH;
      s += `<text x="${L - 8}" y="${y + 14}" text-anchor="end">${x.txt}</text>`;
      if (x.v === null) { s += `<text x="${x0 + 6}" y="${y + 14}">not run</text>`; return; }
      const w = Math.abs(x.v) * sc, xx = x.v >= 0 ? x0 : x0 - w;
      s += `<rect data-i="${i}" x="${xx}" y="${y + 3}" width="${Math.max(w, 1.5)}" height="16" rx="4" fill="var(--series-1)"/>`;
      s += `<text x="${x.v >= 0 ? x0 + w + 5 : x0 - w - 5}" y="${y + 15}" text-anchor="${x.v >= 0 ? "start" : "end"}" style="fill:var(--text-primary)">${(x.v > 0 ? "+" : "") + fmt(x.v)}</text>`;
    });
    s += `<text x="${x0}" y="${H - 4}" text-anchor="middle">0 = same as full agentic</text></svg>`;
    card.insertAdjacentHTML("beforeend", s);
    card.querySelectorAll("rect").forEach(el => { const x = rows[+el.dataset.i]; hoverable(el, `<b>${c} without ${x.txt.toLowerCase()}</b><br>${kw[1]}: ${fmt(x.r.kpi[key])} (full agentic ${fmt(g.kpi[key])})`); });
    grid.appendChild(card);
  });
}

// ---------------- trade-offs
function slog(v) { return Math.log10(1 + Math.max(0, v)); }
function tradeCharts() {
  const key = document.getElementById("tradeKpi").value, kw = KW[key], grid = document.getElementById("tradeGrid");
  grid.innerHTML = "";
  CASES.forEach(c => {
    const pts = R.filter(r => r.case === c && !r.earlier && r.kpi.missed !== undefined && r.kpi[key] !== undefined && r.kpi[key] !== null);
    if (pts.length < 2) return;
    const a = get("conventional", c), g = get("agentic", c);
    let title = `${c}: ${kw[1].toLowerCase()} against missed parcels`;
    if (a && g) { const dm = g.kpi.missed - a.kpi.missed, dk = g.kpi[key] - a.kpi[key]; title = `${c}: agentic ${dm < 0 ? "misses fewer parcels" : (dm > 0 ? "misses more parcels" : "misses as many parcels")} and ${dk > 0 ? "costs more" : (dk < 0 ? "costs less" : "costs the same")} on ${kw[1].toLowerCase()}`; }
    const card = document.createElement("div"); card.className = "card";
    card.innerHTML = `<h3>${title}</h3><p class="note">Across: missed parcels (log scale). Up: ${lowFirst(kw[1])}. Grey: the one-off and check runs (hover for names).</p>`;
    const W = 330, H = 220, Lp = 54, B = 34, T = 10, Rp = 12;
    const xs = pts.map(p => slog(p.kpi.missed)), ys = pts.map(p => p.kpi[key]);
    const xmax = Math.max(1, ...xs) * 1.08, ymax = Math.max(1, ...ys) * 1.12;
    const X = v => Lp + (W - Lp - Rp) * v / xmax, Y = v => H - B - (H - B - T) * v / ymax;
    let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${title}">`;
    [0, 0.25, 0.5, 0.75, 1].forEach(f => { const yv = ymax * f / 1.12; s += `<line class="gridl" x1="${Lp}" x2="${W - Rp}" y1="${Y(yv)}" y2="${Y(yv)}"/><text x="${Lp - 6}" y="${Y(yv) + 4}" text-anchor="end">${compact(yv)}</text>`; });
    [0, 1, 2, 3, 4, 5].filter(e => e <= xmax).forEach(e => { const lbl = e === 0 ? "0" : (10 ** e >= 1000 ? (10 ** e / 1000) + "k" : 10 ** e); s += `<line class="gridl" x1="${X(e)}" x2="${X(e)}" y1="${T}" y2="${H - B}"/><text x="${X(e)}" y="${H - B + 14}" text-anchor="middle">${lbl}</text>`; });
    s += `<text x="${(Lp + W) / 2}" y="${H - 4}" text-anchor="middle">missed parcels</text>`;
    const main = p => p.folder === "conventional" || p.folder === "agentic";
    pts.map((p, i) => i).sort((a, b) => main(pts[a]) - main(pts[b])).forEach(i => {      // the two main runs are drawn last, on top
      const p = pts[i]; const col = p.folder === "conventional" ? "var(--series-1)" : (p.folder === "agentic" ? "var(--series-2)" : "var(--text-faint)");
      const r = main(p) ? 6 : 4.5; const cx = X(xs[i]), cy = Y(ys[i]);
      s += `<circle data-i="${i}" cx="${cx}" cy="${cy}" r="${r}" fill="${col}" stroke="var(--surface-1)" stroke-width="2"/>`;
      if (main(p)) { const right = cx > W - 110; s += `<text x="${right ? cx - 9 : cx + 9}" y="${cy - 7}" text-anchor="${right ? "end" : "start"}" style="fill:var(--text-primary)">${p.label}</text>`; }
    });
    s += "</svg>";
    card.insertAdjacentHTML("beforeend", s);
    card.querySelectorAll("circle").forEach(el => { const p = pts[+el.dataset.i]; hoverable(el, `<b>${p.label}</b><br>missed ${fmt(p.kpi.missed)} · ${kw[1].toLowerCase()} ${fmt(p.kpi[key])}`); });
    grid.appendChild(card);
  });
  if (!grid.children.length) grid.innerHTML = "<p class='small'>Needs at least two runs of a case.</p>";
}

// ---------------- run list
function runList() {
  const c = document.getElementById("runCase").value;
  const rank = r => r.earlier ? 3 : (r.folder === "conventional" ? 0 : (r.folder === "agentic" ? 1 : 2));
  const rows = R.filter(r => c === "all" || r.case === c).sort((p, q) => CASES.indexOf(p.case) - CASES.indexOf(q.case) || rank(p) - rank(q) || p.folder.localeCompare(q.folder));
  let h = "<thead><tr><th class='l'>Case</th><th class='l'>Run</th><th class='l'>Parts switched off</th><th>Checks</th><th>Run time</th><th>Missed</th><th class='l'>Against the estimate</th><th class='l'>Open</th></tr></thead><tbody>";
  rows.forEach(r => {
    const i = r.info || {}; const ck = i.checks_total ? `<span class="${i.checks_passed === i.checks_total ? "ok" : "fail"}">${i.checks_passed} / ${i.checks_total}</span>` : "<span class='na'>—</span>";
    let est = "<span class='na'>no estimate</span>";
    const e = DATA.expected[r.case];
    if (e && r.folder === "agentic") { const m = r.kpi.missed; est = m < e[0] ? `<span class="ok">better than estimated (${fmt(e[0])}–${fmt(e[1])})</span>` : (m <= e[1] ? `<span class="ok">within the estimate (${fmt(e[0])}–${fmt(e[1])})</span>` : `<span class="fail">worse than estimated (${fmt(e[0])}–${fmt(e[1])})</span>`); }
    if (r.earlier) est = "<span class='old'>earlier result</span>";
    const off = r.earlier ? "<span class='old'>earlier version</span>" : (r.folder === "conventional" ? "<span class='small'>conventional rules</span>" : (r.switches_off.length ? r.switches_off.join(", ") : "none"));
    const links = [];
    if (r.run_page) links.push(`<a href="${rel(r)}run.html">run page</a>`);
    if (r.hub) links.push(`<a href="hub_dashboard.html#${r.case}${r.folder === "agentic" ? "/agentic" : ""}" title="the animated replay of this run, in the one hub dashboard">hub replay</a>`);
    links.push(`<a href="${rel(r)}">folder</a>`);
    const fail = (i.checks_failed || []).length ? ` title="Failed: ${(i.checks_failed || []).join(" | ").replace(/"/g, "'")}"` : "";
    h += `<tr><td class="l"><b>${r.case}</b></td><td class="l">${r.label}</td><td class="l sub">${off}</td><td${fail}>${ck}</td><td>${i.seconds ? fmt(i.seconds / 60, 1) + " min" : "—"}</td><td>${fmt(r.kpi.missed)}</td><td class="l">${est}</td><td class="l">${links.join(" · ")}</td></tr>`;
  });
  document.getElementById("runList").innerHTML = h + "</tbody>";
}

// ---------------- compare two runs
function cmpFill() {
  const opts = R.map((r, i) => `<option value="${i}">${r.case} · ${r.label}</option>`).join("");
  const A = document.getElementById("cmpA"), B = document.getElementById("cmpB"); A.innerHTML = opts; B.innerHTML = opts;
  const ia = R.findIndex(r => r.case === "C2" && r.folder === "conventional"), ib = R.findIndex(r => r.case === "C2" && r.folder === "agentic");
  A.value = ia >= 0 ? ia : 0; B.value = ib >= 0 ? ib : Math.min(1, R.length - 1);
}
function compare() {
  const a = R[+document.getElementById("cmpA").value], b = R[+document.getElementById("cmpB").value];
  let h = `<thead><tr><th class='l'></th><th>${a.case} · ${a.label}</th><th>${b.case} · ${b.label}</th><th>Change</th></tr></thead><tbody>`;
  h += `<tr class="grp"><td colspan="4">Settings that differ</td></tr>`;
  const offA = new Set(a.switches_off), offB = new Set(b.switches_off); const sw = [...new Set([...offA, ...offB])].filter(s => offA.has(s) !== offB.has(s));
  if (a.folder === "conventional" || b.folder === "conventional") h += `<tr><td class="l">Workflow</td><td>${a.folder === "conventional" ? "conventional" : "agentic engine"}</td><td>${b.folder === "conventional" ? "conventional" : "agentic engine"}</td><td></td></tr>`;
  sw.forEach(s => h += `<tr><td class="l">${s}</td><td>${offA.has(s) ? "off" : "on"}</td><td>${offB.has(s) ? "off" : "on"}</td><td></td></tr>`);
  const wk = new Set([...Object.keys(a.weights || {}), ...Object.keys(b.weights || {})]);
  wk.forEach(w => { if ((a.weights || {})[w] !== (b.weights || {})[w]) h += `<tr><td class="l">${w}</td><td>${fmt((a.weights || {})[w], 2)}</td><td>${fmt((b.weights || {})[w], 2)}</td><td></td></tr>`; });
  if (a.case !== b.case) h += `<tr><td class="l">Case</td><td>${a.case}</td><td>${b.case}</td><td></td></tr>`;
  if (!sw.length && a.case === b.case && a.folder !== "conventional" && b.folder !== "conventional") h += `<tr><td class="l" colspan="4"><span class="small">no switch differs</span></td></tr>`;
  h += `<tr class="grp"><td colspan="4">Measures</td></tr>`;
  K.forEach(k => { const [cls, arr, txt] = judge(k[0], a.kpi[k[0]], b.kpi[k[0]]); h += `<tr><td class="l" title="${k[2]}">${k[1]}</td><td>${fmt(a.kpi[k[0]])}</td><td>${fmt(b.kpi[k[0]])}</td><td class="${cls}">${arr} ${txt}</td></tr>`; });
  document.getElementById("cmpTable").innerHTML = h + "</tbody>";
}

// ---------------- definitions
function defs() {
  let h = K.map(k => `<dt>${k[1]}</dt><dd>${k[2]}</dd>`).join("");
  h += `<dt>P, L, U, cut-off</dt><dd>P is a trailer's planned departure. L is the latest departure that still keeps every stop on time. U is its limit: the earliest of L and 10 minutes before the next trailer docks at its door (the conventional rule also caps U at P + 30). The cut-off is U − 15: a parcel on the door floor after it is not loaded.</dd>`;
  h += `<dt>Parcel-minute</dt><dd>The one unit every agentic weighing uses: one parcel delayed by one minute. A parcel sent to the door-floor overflow counts 4 (two extra laps of 2 minutes).</dd>`;
  h += `<dt>Earlier results</dt><dd>Old run B and the replay with hindsight come from earlier versions of the model and are shown for reference only. They are kept in outputs/earlier_runs/ and can be re-made with the presets same-rules and agentic-replay.</dd>`;
  document.getElementById("defList").innerHTML = h;
}

fillSel("kpiSel", K, "missed"); fillSel("partKpi", K, "missed"); fillSel("tradeKpi", K.filter(k => ["late_parcel_min", "late_min", "late_trailers", "door_overflow", "late1d"].includes(k[0])), "late_parcel_min");
const rc = document.getElementById("runCase"); rc.innerHTML = `<option value="all">all cases</option>` + CASES.map(c => `<option>${c}</option>`).join("");
document.getElementById("kpiSel").onchange = detail; document.getElementById("partKpi").onchange = partCharts; document.getElementById("tradeKpi").onchange = tradeCharts;
rc.onchange = runList; document.getElementById("cmpA").onchange = compare; document.getElementById("cmpB").onchange = compare;
glance(); detail(); partCharts(); tradeCharts(); runList(); cmpFill(); compare(); defs();
