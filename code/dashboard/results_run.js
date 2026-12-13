const D = DATA, run = D.run, K = D.kpis, LET = D.letters || {};
const KMAP = {}; (D.decmap || []).forEach(r => KMAP[r[0]] = r[5]);
const chip = l => l ? `<span class="kl" title="${LET[l] || ""}">${l}</span>` : "";
const chips = ks => (ks || "").split("").map(chip).join("");
const fmt = (v, d) => v === null || v === undefined || Number.isNaN(+v) ? "—" : Number(v).toLocaleString("en-US", {maximumFractionDigits: d === undefined ? (Math.abs(v) < 10 && v % 1 ? 1 : 0) : d});
const tip = document.getElementById("tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block"; tip.style.left = Math.min(e.clientX + 14, innerWidth - 380) + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hoverable(el, html) { el.addEventListener("mousemove", e => showTip(e, html)); el.addEventListener("mouseleave", () => tip.style.display = "none"); }
function clk(m) { m = +m; const d = Math.floor(m / 1440) + 1, r = ((m % 1440) + 1440) % 1440 + 360; const h = Math.floor(r / 60) % 24, mi = Math.floor(r % 60); return `d${d} ${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`; }
const esc = s => String(s === undefined || s === null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
document.getElementById("home").href = "../".repeat(D.depth) + "index.html";
{ const kl = document.getElementById("kpiLink"), mode = run.folder === "conventional" ? "conv" : run.folder === "agentic" ? "cmp" : "part/" + run.folder;
  if (kl) kl.href = "../".repeat(D.depth) + "kpi_dashboard.html#" + run.case + "/" + mode; }
document.querySelectorAll("nav.tabs a").forEach(a => a.addEventListener("click", () => { document.querySelectorAll("nav.tabs a").forEach(b => b.classList.remove("on")); a.classList.add("on"); }));

const REQ = {SIR1: ["Slow the unloading", "Sorting", "Inbound"], SDR3: ["Dock early", "Sorting", "Dispatch"], DSR4: ["Send late parcels to a backup trip", "Dispatch", "Sorting"],
  LDR7_hold: ["Hold the trailer past its limit", "Load", "Dispatch"], LDR7_take: ["Take missed parcels on a later trip", "Load", "Dispatch"], SLR8: ["Give a parcel another trip", "Sorting", "Load"]};
const DEC = {D1: "Dock early (D1)", D3: "Hold past the limit (D3)", D4: "Loader help (D4)", D6: "Loader moves on to the next station (D6)", leave: "Trailer leaves"};
const RQK = {SIR1: "SIR1", SDR3: "SDR3", DSR4: "DSR4", LDR7_hold: "LDR7 hold", LDR7_take: "LDR7 take", SLR8: "SLR8"};
const live = run.folder !== "conventional" && run.info && run.info.engine === "live";
const CONV_RULES = [["Prio", "Yard release order: the truck whose parcels are needed first goes next (I1)", "HM"],
  ["Backup trips", "A parcel that cannot make its trailer goes to another trip of its freight group (S1)", "MD"],
  ["Extra laps", "When a door floor is full, parcels ride up to 2 more laps, then the overflow area (S2)", "O"],
  ["Rule 1", "A missed parcel goes on the earliest same-day trip with room that the staging box can feed 10 min before its cut-off (D5's rule)", "MDO"],
  ["Rule 2", "Limit U = min(L, next dock at the door − 10), no P + 30 cap", "ML"],
  ["Rule 3", "A full trailer leaves as soon as it is full", "L"],
  ["Rule 6", "The loader moves on after 5 idle minutes; late parcels are loaded when they arrive (D6's rule)", "ML"],
  ["Departure", "A trailer leaves when it is ready (its last parcel loaded), never after U", "L"]];
document.getElementById("howread").innerHTML = live
  ? '<div><span class="tag live">live</span> Every decision and request below was taken <b>during the run</b>, at the minute shown, from what the agents knew at that minute (no look-ahead; the week is played once).</div><div><span class="tag play">playback</span> This page and the hub playback show the finished run.</div>'
  : '<div><span class="tag rule">rule</span> The Conventional baseline decides by fixed rules, each function on its own, with no messages between them.</div><div><span class="tag play">playback</span> This page and the hub playback show the finished run.</div>';
if (!live) { document.getElementById("tabReq").style.display = "none"; document.getElementById("network").style.display = "none"; }

// ---------------- header and numbers
document.getElementById("title").textContent = `${run.case} · ${run.label}`;
document.getElementById("sub").textContent = D.caseText;
const i = run.info || {};
document.getElementById("meta").textContent = `Code version ${i.code_version || "unknown"} · run finished ${i.finished || "?"} · run time ${i.seconds ? fmt(i.seconds / 60, 1) + " min" : "?"} · checks ${i.checks_passed}/${i.checks_total} passed`;
document.getElementById("numLead").textContent = live ? "The agentic workflow: one play of the week, every decision taken live from what the agents could see at that minute." : "The Conventional baseline: fixed rules, no messages between the functions.";
const x = run.extra || {}, dd = x.decisions || {};
const tiles = [[chip("M") + " Missed parcels", run.kpi.missed, fmt(run.kpi.outstanding) + " still waiting at the end"], [chip("D") + " More than a day late", run.kpi.late1d, "parcels"],
  [chip("L") + " Trailers leaving after P", run.kpi.late_trailers, fmt(run.kpi.late_min) + " minutes in total"], [chip("L") + " Late parcel-minutes", run.kpi.late_parcel_min, "past due at stations"],
  [chip("H") + " Yard hold per truck", run.kpi.yard_wait, "minutes"], [chip("U") + " Unloading paused", run.kpi.paused, "minutes, all bays (sorting loop full)"],
  [chip("R") + " Re-routed parcels", run.kpi.rerouted, "sent to a backup trip"], [chip("O") + " Door-floor overflow", run.kpi.door_overflow, fmt(run.kpi.box_overflow) + " staging-box overflow"]];
if (live) tiles.push(["Held past the limit U", dd.held_past_U, fmt(dd.minutes_held_past_U) + " min · " + fmt(dd.parcels_caught_by_holding) + " parcels caught"], ["Loader help windows", dd.help_windows, fmt(dd.help_minutes) + " minutes"],
  ["Docked early", dd.early_docks, fmt(dd.handovers) + " hand-overs"]);
document.getElementById("tiles").innerHTML = tiles.map(t => `<div class="tile"><div class="k">${t[0]}</div><div class="v">${fmt(t[1])}</div><div class="c small">${t[2]}</div></div>`).join("");
document.getElementById("files").innerHTML = "Files in this folder: " + (D.files || []).map(f => `<a href="${f}">${f}</a>`).join(" · ") + (run.hub ? ` · <a href="../../hub_dashboard.html#${run.case}${run.folder === "agentic" ? "/agentic" : ""}">hub playback</a> <span class="small">(the one dashboard for every run; the data of this run is hub_data.js)</span>` : "");

// ---------------- requests
const RQ = (D.requests || []).slice(1).map(r => ({t: +r[0], time: r[1], code: r[2], from: r[3], to: r[4], subj: r[5], ask: r[6], ans: r[7], why: r[8], nums: r[9], at: r[10] === undefined || r[10] === "" ? null : +r[10]}));
const sum = D.reqCounts || {}; if (!D.reqCounts) RQ.forEach(r => { const s = sum[r.code] = sum[r.code] || {sent: 0, yes: 0, partly: 0, no: 0}; s.sent++; if (s[r.ans] !== undefined) s[r.ans]++; });
const CUT = (D.reqTotal || 0) > RQ.length;
let reqFilter = "";
function network() {
  const wrap = document.getElementById("netWrap");
  if (!RQ.length && !Object.keys(sum).length) { wrap.innerHTML = "<p class='small'>No requests in this run" + (live ? "." : " (the Conventional baseline has no agents).") + "</p>"; document.getElementById("reqSum").innerHTML = ""; return; }
  const W = 900, H = 370, pos = {Inbound: [160, 70], Sorting: [620, 70], Load: [160, 302], Dispatch: [620, 302]};
  // a fixed drawing: each kind of request has its own arrow and label place, so nothing overlaps
  const GEO = {SIR1: [[562, 70, 218, 70], [390, 52, "middle"]], SDR3: [[605, 92, 605, 280], [595, 178, "end"]], DSR4: [[635, 280, 635, 92], [645, 178, "start"]],
               SLR8: [[570, 92, 212, 280], [300, 196, "end"]], LDR7_hold: [[218, 290, 562, 290], [390, 270, "middle"]], LDR7_take: [[218, 316, 562, 316], [390, 336, "middle"]]};
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:980px" role="img" aria-label="Requests between the four agents"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--text-secondary)"/></marker></defs>`;
  const codes = Object.keys(REQ).filter(c => sum[c]);
  Object.keys(REQ).forEach(c => {
    const [txt] = REQ[c]; const [[x1, y1, x2, y2], [lx, ly, anc]] = GEO[c]; const sm = sum[c];
    if (!sm) { s += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--line)" stroke-width="1.5" stroke-dasharray="4 4"/><text x="${lx}" y="${ly + 7}" text-anchor="${anc}">${txt}: none</text>`; return; }
    const w = 1.5 + 4 * Math.min(1, Math.log10(1 + sm.sent) / 3.5);
    s += `<g class="arrow" data-c="${c}" style="cursor:pointer"><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="transparent" stroke-width="16"/><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--series-1)" stroke-width="${w}" marker-end="url(#ah)"/>` +
         `<text x="${lx}" y="${ly}" text-anchor="${anc}" style="fill:var(--text-primary);font-weight:600">${txt}</text><text x="${lx}" y="${ly + 14}" text-anchor="${anc}">${fmt(sm.sent)} sent · ${fmt(sm.yes)} yes · ${fmt(sm.partly)} partly · ${fmt(sm.no)} no</text></g>`;
  });
  Object.entries(pos).forEach(([n, p]) => { s += `<rect x="${p[0] - 58}" y="${p[1] - 22}" width="116" height="44" rx="10" fill="var(--surface-0)" stroke="var(--line)"/><text x="${p[0]}" y="${p[1] + 5}" text-anchor="middle" style="fill:var(--text-primary);font-size:14px;font-weight:650">${n}</text>`; });
  wrap.innerHTML = s + "</svg>";
  wrap.querySelectorAll("g.arrow").forEach(g => g.addEventListener("click", () => { reqFilter = g.dataset.c; reqList(); document.getElementById("reqListTitle").scrollIntoView({behavior: "smooth"}); }));
  let h = "<thead><tr><th class='l'>Request</th><th class='l'>From → to</th><th class='l'>KPIs</th><th>Sent</th><th>Yes</th><th>Partly</th><th>No</th></tr></thead><tbody>";
  codes.forEach(c => { const sm = sum[c]; h += `<tr data-c="${c}" style="cursor:pointer"><td class="l">${REQ[c][0]} <span class="small mono">${c}</span></td><td class="l">${REQ[c][1]} → ${REQ[c][2]}</td><td class="l">${chips(KMAP[RQK[c]])}</td><td>${fmt(sm.sent)}</td><td>${fmt(sm.yes)}</td><td>${fmt(sm.partly)}</td><td>${fmt(sm.no)}</td></tr>`; });
  const t = document.getElementById("reqSum"); t.innerHTML = h + "</tbody>";
  t.querySelectorAll("tr[data-c]").forEach(tr => tr.addEventListener("click", () => { reqFilter = tr.dataset.c; reqList(); }));
}
function reqList() {
  const ans = document.getElementById("reqAns").value, find = document.getElementById("reqFind").value.trim().toUpperCase();
  const rows = RQ.filter(r => (!reqFilter || r.code === reqFilter) && (!ans || r.ans === ans) && (!find || String(r.subj).toUpperCase().includes(find)));
  document.getElementById("reqListTitle").innerHTML = (reqFilter ? REQ[reqFilter][0] : "All requests") + ` <span class="small">(${fmt(rows.length)} shown${reqFilter ? ` · <a href="#reqListTitle" id="clr">show all kinds</a>` : ""})</span>`;
  const c = document.getElementById("clr"); if (c) c.onclick = () => { reqFilter = ""; reqList(); };
  let h = "<thead><tr><th class='l'>Asked</th><th class='l'>Answered</th><th class='l'>Request</th><th class='l'>About</th><th class='l'>Asks</th><th class='l'>Answer</th><th class='l'>Why</th><th class='l'>Numbers</th></tr></thead><tbody>";
  rows.slice(0, 1500).forEach(r => h += `<tr><td class="l">${esc(r.time)}</td><td class="l"><span class="tag live">live</span>${r.at === null || Number.isNaN(r.at) ? "" : clk(r.at).slice(3)}</td><td class="l">${esc((REQ[r.code] || [r.code])[0])}</td><td class="l">${esc(r.subj)}</td><td class="l sub">${esc(r.ask)}</td><td class="l"><b>${esc(r.ans)}</b></td><td class="l sub">${esc(r.why)}</td><td class="l sub">${esc(r.nums)}</td></tr>`);
  if (rows.length > 1500) h += `<tr><td class="l" colspan="8"><span class="small">first 1,500 of ${fmt(rows.length)}; the full list is in requests_log.csv</span></td></tr>`;
  if (CUT) h += `<tr><td class="l" colspan="8"><span class="small">This page holds the first ${fmt(RQ.length)} of ${fmt(D.reqTotal)} requests (the counts above use all of them); the full list is in <a href="requests_log.csv">requests_log.csv</a>.</span></td></tr>`;
  document.getElementById("reqList").innerHTML = h + "</tbody>";
}
document.getElementById("reqAns").onchange = reqList; document.getElementById("reqFind").oninput = reqList;

// ---------------- decisions
const DL = (D.decisions || []).slice(1).map(r => ({t: +r[0], time: r[1], agent: r[2], code: r[3], subj: r[4], choice: r[5], nums: r[6]}));
function decisions() {
  if (!live) {
    document.getElementById("decTitle").textContent = "Decisions: the fixed rules of the Conventional baseline";
    document.getElementById("decLead").textContent = "Every function applies its own rule; nobody asks another function for anything. Why each trailer left when it did is on the right.";
    let h = "<thead><tr><th class='l'>Rule</th><th class='l'>What it does</th><th class='l'>KPIs</th></tr></thead><tbody>";
    CONV_RULES.forEach(r => h += `<tr><td class="l"><span class="tag rule">rule</span>${esc(r[0])}</td><td class="l sub">${esc(r[1])}</td><td class="l">${chips(r[2])}</td></tr>`);
    document.getElementById("decSum").innerHTML = h + "</tbody>";
  } else {
    const c = {}; DL.forEach(d => { if (d.code !== "leave") c[d.code] = (c[d.code] || 0) + 1; });
    let h = "<thead><tr><th class='l'>Decision</th><th class='l'>KPIs</th><th>Log lines</th><th>Trailers</th></tr></thead><tbody>";
    Object.keys(c).forEach(k => { const tr = new Set(DL.filter(d => d.code === k).map(d => d.subj)).size; h += `<tr><td class="l"><span class="tag live">live</span>${DEC[k] || k}</td><td class="l">${chips(KMAP[k])}</td><td>${fmt(c[k])}</td><td>${fmt(tr)}</td></tr>`; });
    if (!Object.keys(c).length) h += `<tr><td class="l" colspan="4"><span class="small">none</span></td></tr>`;
    document.getElementById("decSum").innerHTML = h + "</tbody><tfoot><tr><td class='l small' colspan='4' style='white-space:normal'>A hold (D3) is re-valued every minute while new reports arrive, so one trailer can have many lines.</td></tr></tfoot>";
  }
  const w = {}; TR.forEach(t => w[t.why] = (w[t.why] || 0) + 1);
  let g = "<thead><tr><th class='l'>Reason</th><th>Trailers</th></tr></thead><tbody>";
  Object.entries(w).sort((a, b) => b[1] - a[1]).forEach(([k, v]) => g += `<tr><td class="l">${esc(k)}</td><td>${fmt(v)}</td></tr>`);
  document.getElementById("leaveSum").innerHTML = g + "</tbody>";
}

// ---------------- one trailer
const TR = (window.TRAILERS && window.TRAILERS.length) ? window.TRAILERS : (D.trailers || []);
const trOrder = TR.map((t, j) => j).sort((a, b) => (TR[b].missed - TR[a].missed) || (TR[a].P - TR[b].P));
function trFill(filter) {
  const s = document.getElementById("trSel"); const f = (filter || "").toUpperCase();
  const list = trOrder.filter(j => !f || TR[j].id.toUpperCase().includes(f)).slice(0, 400);
  s.innerHTML = list.map(j => `<option value="${j}">${TR[j].id} · door ${TR[j].door}${TR[j].missed ? " · " + TR[j].missed + " missed" : ""}</option>`).join("");
  if (list.length) trailer(list[0]);
}
function trailer(j) {
  const t = TR[j]; if (!t) return;
  document.getElementById("trSel").value = j;
  const loaded = t.load.reduce((a, b) => a + b, 0);
  document.getElementById("trFacts").innerHTML = `<b>${t.id}</b> · door ${t.door} · route ${esc(t.route)} · ${fmt(t.n)} parcels sorted to it, ${fmt(loaded)} loaded, <b>${fmt(t.missed)}</b> left behind · left ${clk(t.dep)} (${esc(t.why)}) · ` +
    `held ${fmt(t.dep - t.P, 1)} min against P${t.U > t.U0 + 1e-6 ? ` · limit moved by a hold from ${clk(t.U0)} to ${clk(t.U)}` : ""}${t.dock < t.dock0 - 1e-6 ? ` · docked ${fmt(t.dock0 - t.dock)} min early` : ""}`;
  const n = t.arr.length, t0 = t.t0; const ca = [], cl = []; let a = 0, l = 0;
  for (let q = 0; q < n; q++) { a += t.arr[q]; l += t.load[q] || 0; ca.push(a); cl.push(l); }
  const W = 900, H = 320, Lp = 54, Rp = 16, T = 52, B = 40; const tmin = t0, tmax = t0 + n; const ymax = Math.max(10, a) * 1.08;
  const X = v => Lp + (W - Lp - Rp) * (v - tmin) / (tmax - tmin), Y = v => H - B - (H - B - T) * v / ymax;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Parcels of ${t.id} at the door and loaded">`;
  for (let f = 0; f <= 4; f++) { const yv = ymax / 1.08 * f / 4; s += `<line class="gridl" x1="${Lp}" x2="${W - Rp}" y1="${Y(yv)}" y2="${Y(yv)}"/><text x="${Lp - 6}" y="${Y(yv) + 4}" text-anchor="end">${fmt(yv, 0)}</text>`; }
  const step = (tmax - tmin) > 400 ? 120 : ((tmax - tmin) > 160 ? 60 : 30);
  for (let m = Math.ceil(tmin / step) * step; m <= tmax; m += step) s += `<text x="${X(m)}" y="${H - B + 15}" text-anchor="middle">${clk(m).slice(3)}</text>`;
  const marks = [["planned dock", t.dock0], ["dock", t.dock], ["P", t.P], ["cut-off", t.U - 15], ["U", t.U], ["left", t.dep]];
  if (t.U > t.U0 + 1e-6) marks.push(["U before hold", t.U0]);
  const used = [];
  marks.sort((p, q) => p[1] - q[1]).forEach(([lbl, v]) => { if (v < tmin || v > tmax) return; const xx = X(v); const wd = lbl.length * 6.6 + 8; let row = 0;
    while (used.some(u => u[2] === row && xx < u[1] && xx + wd > u[0])) row++; used.push([xx, xx + wd, row]);
    const right = xx + wd > W - Rp; const tx = right ? xx - 3 : xx + 3;
    s += `<line x1="${xx}" x2="${xx}" y1="${T - 2 - row * 13}" y2="${H - B}" stroke="var(--text-faint)" stroke-dasharray="${lbl === "left" ? "0" : "3 3"}"/><text x="${tx}" y="${T - 6 - row * 13}" text-anchor="${right ? "end" : "start"}" style="fill:var(--text-primary)">${lbl}</text>`; });
  const path = arr => arr.map((v, q) => `${q ? "L" : "M"}${X(t0 + q + 1).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  s += `<path d="${path(ca)}" fill="none" stroke="var(--series-1)" stroke-width="2"/><path d="${path(cl)}" fill="none" stroke="var(--series-2)" stroke-width="2"/>`;
  s += `<rect x="${Lp}" y="${T}" width="${W - Lp - Rp}" height="${H - B - T}" fill="transparent" id="trHit"/></svg>`;
  s += `<div class="legend"><span><i style="background:var(--series-1)"></i>parcels at the door floor (cumulative): ${fmt(ca[n - 1])}</span><span><i style="background:var(--series-2)"></i>parcels loaded (cumulative): ${fmt(cl[n - 1])}</span><span>dashed lines: plan and limits · solid line: departure</span></div>`;
  const box = document.getElementById("trChart"); box.innerHTML = s;
  const hit = document.getElementById("trHit");
  hit.addEventListener("mousemove", e => { const r = hit.getBoundingClientRect(); const v = tmin + (e.clientX - r.left) / r.width * (tmax - tmin); const q = Math.max(0, Math.min(n - 1, Math.floor(v - t0)));
    showTip(e, `<b>${clk(t0 + q)}</b><br>at the door floor: ${fmt(ca[q])}<br>loaded: ${fmt(cl[q])}`); });
  hit.addEventListener("mouseleave", () => tip.style.display = "none");
  const ev = DL.filter(d => d.subj === t.id).map(d => [d.t, d.time, DEC[d.code] || d.code, d.choice, d.nums]).concat(RQ.filter(r => r.subj === t.id).map(r => [r.t, r.time, "Request: " + ((REQ[r.code] || [r.code])[0]), r.ask + " → " + r.ans + (r.why ? " (" + r.why + ")" : ""), r.nums])).sort((p, q) => p[0] - q[0]);
  let h = "<thead><tr><th class='l'>Time</th><th class='l'>What</th><th class='l'>Choice</th><th class='l'>Numbers</th></tr></thead><tbody>";
  ev.forEach(e => h += `<tr><td class="l">${esc(e[1])}</td><td class="l">${esc(e[2])}</td><td class="l sub">${esc(e[3])}</td><td class="l sub">${esc(e[4])}</td></tr>`);
  if (!ev.length) h += `<tr><td class="l" colspan="4"><span class="small">${live ? "no decision or request about this trailer" : "the Conventional baseline logs no decisions: it follows fixed rules"}</span></td></tr>`;
  document.getElementById("trEvents").innerHTML = h + "</tbody>";
}
document.getElementById("trSel").onchange = e => trailer(+e.target.value);
document.getElementById("trFind").oninput = e => trFill(e.target.value);

// ---------------- checks and settings
function checks() {
  const C = (D.checks || []).slice(1);
  const ok = C.filter(c => c[1] === "True").length;
  document.getElementById("ckTitle").innerHTML = `Checks: <span class="${ok === C.length ? "ok" : "fail"}">${ok} of ${C.length} passed</span>`;
  document.getElementById("ckList").innerHTML = "<tbody>" + C.map(c => `<tr><td class="l sub" style="max-width:none">${esc(c[0])}</td><td class="${c[1] === "True" ? "ok" : "fail"}">${c[1] === "True" ? "✓ passed" : "✗ failed"}</td></tr>`).join("") + "</tbody>";
  const st = D.settings || {}; const sw = st.switches || {}, mean = st.switch_meaning_when_off || {};
  let h = "";
  if (st.engine !== "live") { document.getElementById("swTitle").textContent = "Rules"; document.getElementById("swNote").textContent = "The Conventional baseline has no switches.";
    h = `<tr><td class="l sub" colspan="2">${esc(st.text || "Conventional baseline")}</td></tr>`; }
  else Object.keys(sw).forEach(k => h += `<tr><td class="l sub" style="max-width:none"><span class="mono">${k}</span><br><span class="small">off: ${esc(mean[k] || "")}</span></td><td class="${sw[k] ? "ok" : "fail"}">${sw[k] ? "on" : "off"}</td></tr>`);
  document.getElementById("swList").innerHTML = "<tbody>" + h + "</tbody>";
  const w = st.weights || {}, sd = st.seeds || {};
  document.getElementById("wList").innerHTML = "<tbody>" + Object.entries(w).map(([k, v]) => `<tr><td class="l mono">${k}</td><td>${fmt(v, 2)}</td></tr>`).join("") + Object.entries(sd).map(([k, v]) => `<tr><td class="l mono">seed: ${k}</td><td>${v}</td></tr>`).join("") + "</tbody>";
}

network(); reqList(); decisions(); trFill(""); checks();
