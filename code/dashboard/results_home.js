const R = DATA.runs, K = DATA.kpis, CASES = DATA.cases, LET = DATA.letters;
const by = {}; R.forEach(r => by[r.folder + "|" + r.case] = r);
const get = (f, c) => by[f + "|" + c];
const KW = {}; K.forEach(k => KW[k[0]] = k);
const GROUPS = [["Base", ["BASE"]], ["Inbound delay", ["C1", "C2"]], ["Bay closure", ["BC1"]], ["Demand variation", ["D1", "D2", "D3"]], ["Road closure", ["R1", "R2", "R3"]]];
const fmt = (v, d) => v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toLocaleString("en-US", {maximumFractionDigits: d === undefined ? (Math.abs(v) < 10 && v % 1 ? 1 : 0) : d});
const esc = s => String(s === undefined || s === null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const tip = document.getElementById("tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block"; tip.style.left = Math.min(e.clientX + 14, innerWidth - 380) + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hoverable(el, html) { el.addEventListener("mousemove", e => showTip(e, html)); el.addEventListener("mouseleave", () => tip.style.display = "none"); }
const lowFirst = s => s.charAt(0).toLowerCase() + s.slice(1);
const chip = l => l ? `<span class="kl" title="${esc(LET[l])}">${l}</span>` : "";

document.getElementById("meta").textContent = ` · pages built ${DATA.generated} from ${R.length} runs · code version ${DATA.versions.join(", ") || "unknown"}`;
document.querySelectorAll("#tabs a").forEach(a => a.addEventListener("click", () => { document.querySelectorAll("#tabs a").forEach(b => b.classList.remove("on")); a.classList.add("on"); }));
document.getElementById("letterLegend").innerHTML = Object.entries(LET).map(([l, w]) => chip(l) + " " + w).join(" · ");

// judge a change: [class, arrow, text]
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

// ---------------- results: at a glance
const GK = K.filter(k => k[3] !== "none");
function glance() {
  const t = document.getElementById("glance");
  let h = "<thead><tr><th class='l'>Case</th>" + GK.map(k => `<th data-k="${k[0]}" style="cursor:pointer;white-space:normal;min-width:92px" title="${esc(k[2])}">${chip(k[4])}<br><a>${k[1]}</a></th>`).join("") + "</tr></thead><tbody>";
  GROUPS.forEach(([gname, cs]) => {
    const present = cs.filter(c => CASES.includes(c)); if (!present.length) return;
    h += `<tr class="grp"><td colspan="${GK.length + 1}">${gname}</td></tr>`;
    present.forEach(c => {
      const a = get("conventional", c), g = get("agentic", c);
      h += `<tr><td class="l" style="white-space:normal;min-width:170px;max-width:230px"><b>${c}</b> <span class="small">${esc(DATA.caseText[c] || "")}</span></td>`;
      GK.forEach(k => { const [cls, arr, txt] = judge(k[0], a ? a.kpi[k[0]] : null, g ? g.kpi[k[0]] : null); h += `<td class="${cls}" data-c="${c}" data-k="${k[0]}">${arr} ${txt}</td>`; });
      h += "</tr>";
    });
  });
  t.innerHTML = h + "</tbody>";
  t.querySelectorAll("td[data-k]").forEach(td => {
    const c = td.dataset.c, k = td.dataset.k, a = get("conventional", c), g = get("agentic", c);
    hoverable(td, `<b>${c} · ${esc(KW[k][1])}</b><br>Conventional baseline: ${fmt(a ? a.kpi[k] : null)}<br>Agentic: ${fmt(g ? g.kpi[k] : null)}<br><span class="small">${esc(KW[k][2])}</span>`);
  });
  t.querySelectorAll("th[data-k]").forEach(th => th.addEventListener("click", () => { document.getElementById("kpiSel").value = th.dataset.k; detail(); document.getElementById("detailTitle").scrollIntoView({behavior: "smooth"}); }));
}

// ---------------- results: one measure in full
function fillSel(id, keys, def) { const s = document.getElementById(id); s.innerHTML = keys.map(k => `<option value="${k[0]}">${esc(k[1])}</option>`).join(""); s.value = def; }
function detail() {
  const key = document.getElementById("kpiSel").value, kw = KW[key];
  document.getElementById("detailTitle").innerHTML = chip(kw[4]) + " " + esc(kw[1]) + " in full";
  document.getElementById("detailLead").textContent = kw[2] + (kw[3] === "lower" ? " Lower is better." : "");
  let h = "<thead><tr><th class='l'>Case</th><th>Conventional baseline</th><th>Agentic</th><th>Change</th></tr></thead><tbody>";
  GROUPS.forEach(([gname, cs]) => {
    const present = cs.filter(c => CASES.includes(c)); if (!present.length) return;
    h += `<tr class="grp"><td colspan="4">${gname}</td></tr>`;
    present.forEach(c => {
      const a = get("conventional", c), g = get("agentic", c);
      const va = a ? a.kpi[key] : null, vg = g ? g.kpi[key] : null; const [cls, arr, txt] = judge(key, va, vg);
      const d = (va === null || vg === null || va === undefined || vg === undefined) ? null : vg - va;
      h += `<tr><td class="l"><b>${c}</b> <span class="small">${esc(DATA.caseText[c] || "")}</span></td><td>${a ? `<a href="${a.path}/run.html">${fmt(va)}</a>` : "—"}</td><td><b>${g ? `<a href="${g.path}/run.html">${fmt(vg)}</a>` : "—"}</b></td>` +
           `<td class="${cls}">${arr} ${d === null ? "—" : (d > 0 ? "+" : "") + fmt(d)} <span class="small">(${txt})</span></td></tr>`;
    });
  });
  document.getElementById("detail").innerHTML = h + "</tbody>";
}
document.getElementById("defList").innerHTML = K.map(k => `<dt>${chip(k[4])} ${esc(k[1])}</dt><dd>${esc(k[2])}</dd>`).join("");

// ---------------- effect of each part
function partCharts() {
  const key = document.getElementById("partKpi").value, kw = KW[key], grid = document.getElementById("partGrid");
  const cases = CASES.filter(c => Object.keys(DATA.parts).some(p => get(p, c)) && get("agentic", c));
  if (!cases.length) { grid.innerHTML = "<p class='small'>No runs with a part switched off yet (python run_all.py --only oneoff runs them on C1, C2, BC1 and D2).</p>"; return; }
  grid.innerHTML = "";
  cases.forEach(c => {
    const g = get("agentic", c);
    const rows = Object.entries(DATA.parts).map(([f, txt]) => { const r = get(f, c); const v = r && r.kpi[key] !== undefined && g.kpi[key] !== undefined && r.kpi[key] !== null && g.kpi[key] !== null ? r.kpi[key] - g.kpi[key] : null; return {f, txt, v, r}; });
    const sign = kw[3] === "lower" ? 1 : 1;
    const valid = rows.filter(x => x.v !== null);
    const best = valid.slice().sort((p, q) => sign * q.v - sign * p.v)[0];
    const title = kw[3] !== "none" && best && best.v > 0 ? `${c}: ${lowFirst(best.txt)} ${/^(Requests|Shared reports|Refusal rules)/.test(best.txt) ? "do" : "does"} the most for ${lowFirst(kw[1])}` : `${c}: ${lowFirst(kw[1])} by part`;
    const card = document.createElement("div"); card.className = "card";
    card.innerHTML = `<h3>${esc(title)}</h3><p class="note">Full agentic: ${fmt(g.kpi[key])} · bar = change when the part is switched off</p>`;
    const W = 360, rowH = 30, H = rows.length * rowH + 26, L = 196, PR = 58;
    const m = Math.max(1, ...valid.map(x => Math.abs(x.v)));
    const x0 = L + (W - L - PR) / 2, sc = (W - L - PR) / 2 / m;
    let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(title)}"><line class="gridl" x1="${x0}" x2="${x0}" y1="4" y2="${H - 18}"/>`;
    rows.forEach((x, i) => {
      const y = 8 + i * rowH;
      s += `<text x="${L - 8}" y="${y + 14}" text-anchor="end">${esc(x.txt)}</text>`;
      if (x.v === null) { s += `<text x="${x0 + 6}" y="${y + 14}">not run</text>`; return; }
      const w = Math.abs(x.v) * sc, xx = x.v >= 0 ? x0 : x0 - w;
      s += `<rect data-i="${i}" x="${xx}" y="${y + 3}" width="${Math.max(w, 1.5)}" height="16" rx="4" fill="var(--series-1)"/>`;
      s += `<text x="${x.v >= 0 ? x0 + w + 5 : x0 - w - 5}" y="${y + 15}" text-anchor="${x.v >= 0 ? "start" : "end"}" style="fill:var(--text-primary)">${(x.v > 0 ? "+" : "") + fmt(x.v)}</text>`;
    });
    s += `<text x="${x0}" y="${H - 4}" text-anchor="middle">0 = same as full agentic</text></svg>`;
    card.insertAdjacentHTML("beforeend", s);
    card.querySelectorAll("rect").forEach(el => { const x = rows[+el.dataset.i]; hoverable(el, `<b>${c} without ${esc(lowFirst(x.txt))}</b><br>${esc(kw[1])}: ${fmt(x.r.kpi[key])} (full agentic ${fmt(g.kpi[key])})`); });
    grid.appendChild(card);
  });
}

// ---------------- decisions and KPIs
function decmap() {
  const letters = Object.keys(LET);
  const how = v => v === "live" ? '<span class="tag live">live</span>' : v === "rule" ? '<span class="tag rule">rule</span>' : '<span class="small">—</span>';
  let h = "<thead><tr><th class='l'>Code</th><th class='l'>Owner</th><th class='l'>Decision or request</th><th class='l'>Conventional baseline</th><th class='l'>Agentic</th>" +
          letters.map(l => `<th title="${esc(LET[l])}">${chip(l)}</th>`).join("") + "</tr></thead><tbody>";
  DATA.decmap.forEach(([code, owner, what, conv, ag, ks]) => {
    h += `<tr><td class="l mono">${esc(code)}</td><td class="l">${esc(owner)}</td><td class="l sub" style="max-width:520px">${esc(what)}</td><td class="l">${how(conv)}</td><td class="l">${how(ag)}</td>` +
         letters.map(l => `<td style="text-align:center">${ks.includes(l) ? '<span class="dot" title="' + esc(LET[l]) + '">●</span>' : ""}</td>`).join("") + "</tr>";
  });
  document.getElementById("decmap").innerHTML = h + "</tbody>";
  document.getElementById("mapLegend").innerHTML = Object.entries(LET).map(([l, w]) => chip(l) + " " + esc(w)).join(" · ") +
    '<br><span class="tag live">live</span> decided during the run, at the minute it happened, from what the agents knew then · <span class="tag rule">rule</span> a fixed rule · — not in that model.';
}

// ---------------- runs and checks
function runList() {
  const c = document.getElementById("runCase").value;
  const rows = R.filter(r => !c || r.case === c).sort((a, b) => CASES.indexOf(a.case) - CASES.indexOf(b.case) || (a.folder === "conventional" ? -1 : b.folder === "conventional" ? 1 : a.folder.localeCompare(b.folder)));
  let h = "<thead><tr><th class='l'>Case</th><th class='l'>Run</th><th>Checks</th><th>Run time</th>" + GK.slice(0, 4).map(k => `<th>${esc(k[1])}</th>`).join("") + "<th class='l'>Open</th></tr></thead><tbody>";
  rows.forEach(r => {
    const i = r.info || {}, ok = i.checks_passed === i.checks_total;
    h += `<tr><td class="l"><b>${r.case}</b></td><td class="l">${esc(r.label)}</td><td class="${ok ? "ok" : "fail"}">${fmt(i.checks_passed)} / ${fmt(i.checks_total)}</td><td>${i.seconds ? fmt(i.seconds / 60, 1) + " min" : "—"}</td>` +
         GK.slice(0, 4).map(k => `<td>${fmt(r.kpi[k[0]])}</td>`).join("") +
         `<td class="l">${r.run_page ? `<a href="${r.path}/run.html">run page</a>` : ""}${r.hub ? ` · <a href="hub_dashboard.html#${r.case}${r.folder === "agentic" ? "/agentic" : ""}">playback</a>` : ""}</td></tr>`;
  });
  document.getElementById("runList").innerHTML = h + "</tbody>";
}
{ const s = document.getElementById("runCase"); s.innerHTML = '<option value="">all cases</option>' + CASES.map(c => `<option>${c}</option>`).join(""); s.onchange = runList; }

fillSel("kpiSel", K, "missed"); document.getElementById("kpiSel").onchange = detail;
fillSel("partKpi", K, "missed"); document.getElementById("partKpi").onchange = partCharts;
glance(); detail(); partCharts(); decmap(); runList();
