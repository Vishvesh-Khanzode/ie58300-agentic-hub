"""
plan_140k_page.py  -  HUB_140K: interactive browser page for the 140,000-parcels-a-day plan (Inbound + Load Planning + Dispatch).

The full hub (hub.py) cannot run at 140k yet: sorting.py still has 2 inbound bays per arm and 6 outbound doors built in
(see recommendations S-12..S-15). This page shows what CAN be checked now, from the two plan inputs:
    - the inbound schedule (inputs/inbound_assignment.xlsx) unloaded at the 10 inbound bays (inbound.py, Prio by default = Inbound baseline I1; --inbound-rule fcfs for the old first come, first served; U = 15, 10-min changeover),
    - the trip plan and door plan (inputs/truck_plan.xlsx: Load Planning + Dispatch, 22 doors).

Run (from the hub folder):
    python planning_tools/plan_140k_page.py            writes outputs/HUB_140K/plan_140k.html (+ bay_assignment.xlsx, charts) and opens it
    python planning_tools/plan_140k_page.py --no-open  same, without opening the browser
    python planning_tools/plan_140k_page.py --inbound-rule fcfs   FCFS comparison -> outputs/HUB_140K_fcfs/plan_140k.html   (MASTER)
"""
import argparse
import json
import sys
import webbrowser
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import inbound as im          # noqa: E402
import load_planning as lp    # noqa: E402

DAY = 1440


def build(out: Path, rule: str = "prio"):
    out.mkdir(parents=True, exist_ok=True)
    cfg, bcfg = im.Config(), im.BayConfig()
    bcfg.rule, bcfg.plan_path = rule, str(HERE / "inputs" / "truck_plan.xlsx")      # MASTER: Prio = Inbound baseline
    trucks = im.load_inbound(cfg, HERE / "inputs" / "inbound_assignment.xlsx")
    log, tables = im.run_inbound_bays(cfg, bcfg, trucks, out)
    w = pd.read_excel(HERE / "inputs" / "truck_plan.xlsx", sheet_name="Dispatch_Windows")
    pcfg = lp.PlanConfig()
    n_days = int(log["day"].max())

    inb = [[int(r.bay_index), round(r.arrival_min, 1), round(r.start_min, 1), round(r.end_min, 1),
            int(r.parcels_on_truck), r.truck_id] for r in log.itertuples(index=False)]
    qt, ql = tables["queue_t"].tolist(), tables["queue_len"].tolist()
    out_rows = [[int(r.door), int(r.dock_min), int(r.P_min), int(r.U_min), r.trip_id, r.route, int(r.planned_load)]
                for r in w.itertuples(index=False)]
    wt = log["wait_min"]
    dest = []
    per_dest = {d: int(log[f"type_{d}"].sum() / n_days) for d in cfg.types}
    stops = w["route"].str.split("-")
    for d in cfg.types:
        dest.append([d, lp.DueConfig().destinations[d][0], per_dest[d], int(stops.apply(lambda s: d in s).sum()), int(dispatch_home(d))])
    kpi = {
        "parcels_day": int(log["parcels_on_truck"].sum() / n_days), "trucks_day": round(len(log) / n_days, 1),
        "avg_load": int(log["parcels_on_truck"].mean()), "bays": bcfg.n_bays, "U": bcfg.unload_rate_U,
        "wait_mean": round(float(wt.mean()), 1), "wait_p95": round(float(wt.quantile(.95)), 1), "wait_max": round(float(wt.max()), 0),
        "waited_pct": round(100 * float((wt > 1e-9).mean()), 0),
        "util": float(tables["bay"].iloc[-1]["utilisation_incl_changeover_pct"]),
        "trips": len(w), "doors": pcfg.n_doors, "dests": len(cfg.types), "plan_parcels": int(w["planned_load"].sum()),
        "avg_trip": int(w["planned_load"].mean()), "door_busy": round(100 * len(w) * pcfg.door_window / (pcfg.n_doors * DAY), 0),
        "days": n_days, "changeover": bcfg.changeover_min, "rule": rule,
    }
    data = {"inb": inb, "qt": qt, "ql": ql, "out": out_rows, "kpi": kpi, "dest": dest, "nb": bcfg.n_bays, "nd": pcfg.n_doors}
    html = TEMPLATE.replace("__DATA__", json.dumps(data)).replace("__RULE__", "Prio (needed-by score first; Inbound baseline)" if rule == "prio" else "first come, first served (comparison)")
    page = out / "plan_140k.html"
    page.write_text(html, encoding="utf-8")
    print(f"written {page}")
    return page


def dispatch_home(d):
    import dispatch
    return dispatch.HOME_DOOR[d]


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Hub 140k - plan check</title>
<style>
.viz-root{color-scheme:light;--surface-1:#ffffff;--surface-2:#f5f6f8;--text-primary:#191919;--text-secondary:#666666;--grid:#e6e6e6;
 --series-1:#257de0;--series-1-soft:#a9cbf3;--neutral:#c4c7cc}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#191919;--surface-2:#232323;
 --text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#333;--series-1:#338ced;--series-1-soft:#1f4f80;--neutral:#55585d}}
body{margin:0}.viz-root{background:var(--surface-1);color:var(--text-primary);font:14px system-ui,sans-serif;padding:20px 28px;min-height:100vh}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:22px 0 6px}.sub{color:var(--text-secondary);font-size:13px;margin-bottom:14px}
.tiles{display:flex;flex-wrap:wrap;gap:10px}.tile{background:var(--surface-2);border-radius:8px;padding:10px 14px;min-width:120px}
.tile .v{font-size:22px;font-weight:600}.tile .l{font-size:12px;color:var(--text-secondary)}
.ctl{display:flex;gap:8px;align-items:center;margin:14px 0 4px}select{font:inherit;padding:3px 6px}
svg text{fill:var(--text-secondary);font-size:11px}.legend{display:flex;gap:16px;font-size:12px;color:var(--text-secondary);margin:4px 0}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-right:5px}
#tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);border-radius:6px;
 padding:6px 9px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.15);display:none;white-space:nowrap}
table{border-collapse:collapse;font-size:13px}td,th{padding:4px 10px;border-bottom:1px solid var(--grid);text-align:right}th:nth-child(-n+2),td:nth-child(-n+2){text-align:left}
</style></head><body><div class="viz-root">
<h1>Hub at 140,000 parcels a day - Inbound, Load Planning and Dispatch plan</h1>
<div class="sub">HUB_140K copy of hub v final. Inbound bays: __RULE__, 10-min changeover. Doors: the repeating daily plan from truck_plan.xlsx. Sorting is not simulated here (sorting.py is still sized for 4 bays and 6 doors).</div>
<div class="tiles" id="tiles"></div>
<div class="ctl"><label for="day">Day</label><select id="day"></select></div>
<h2>Inbound bays: unloading per trailer</h2>
<div class="legend"><span><span class="sw" style="background:var(--series-1)"></span>unloading</span><span><span class="sw" style="background:var(--neutral)"></span>changeover</span></div>
<svg id="g_in" width="100%"></svg>
<h2>Trailers waiting in the yard</h2><svg id="g_q" width="100%"></svg>
<h2>Outbound doors: docked trailers (repeating daily plan)</h2>
<div class="legend"><span><span class="sw" style="background:var(--series-1)"></span>docked, loading until P</span><span><span class="sw" style="background:var(--series-1-soft)"></span>allowed hold P to U</span></div>
<svg id="g_out" width="100%"></svg>
<h2>Destinations</h2><table id="tbl"></table>
<div id="tip"></div></div>
<script>
const D=__DATA__,K=D.kpi,ns="http://www.w3.org/2000/svg",tip=document.getElementById("tip");
const clk=m=>{const t=((360+m)%1440+1440)%1440;return String(Math.floor(t/60)).padStart(2,"0")+":"+String(Math.round(t%60)%60).padStart(2,"0")};
const fmt=n=>n.toLocaleString("en-US");
const tiles=[[fmt(K.parcels_day),"parcels per day"],[K.trucks_day,"inbound trucks per day"],[fmt(K.avg_load),"parcels per inbound truck"],
 [K.bays+" @ "+K.U+"/min","inbound bays, unloading speed"],[K.wait_mean+" min","mean yard wait"],[K.wait_p95+" min","p95 yard wait"],
 [K.wait_max+" min","longest yard wait"],[K.waited_pct+"%","trailers that waited"],[K.util+"%","bay use incl. changeover"],
 [K.dests,"destinations"],[K.trips,"outbound trips per day"],[fmt(K.avg_trip),"planned parcels per trip"],[K.doors,"outbound doors"],[K.door_busy+"%","door busy share"]];
document.getElementById("tiles").innerHTML=tiles.map(t=>`<div class="tile"><div class="v">${t[0]}</div><div class="l">${t[1]}</div></div>`).join("");
const sel=document.getElementById("day");for(let d=1;d<=K.days;d++)sel.add(new Option("Day "+d,d));
function el(t,a,p){const e=document.createElementNS(ns,t);for(const k in a)e.setAttribute(k,a[k]);p&&p.appendChild(e);return e}
function hover(e,html){e.addEventListener("mousemove",ev=>{tip.innerHTML=html;tip.style.display="block";tip.style.left=(ev.clientX+12)+"px";tip.style.top=(ev.clientY+12)+"px"});
 e.addEventListener("mouseleave",()=>tip.style.display="none")}
function axis(svg,W,L,top,h){for(let hh=0;hh<=24;hh+=2){const x=L+(W-L-26)*hh/24;el("line",{x1:x,x2:x,y1:top,y2:top+h,stroke:"var(--grid)"},svg);
 const t=el("text",{x:x,y:top+h+14,"text-anchor":"middle"},svg);t.textContent=clk(hh*60)}}
function gantt(id,rows,n,label,day,soft){const svg=document.getElementById(id);svg.innerHTML="";const W=svg.clientWidth||1100,L=70,rh=16,top=4,h=n*rh;
 svg.setAttribute("height",h+26);axis(svg,W,L,top,h);const x=m=>L+(W-L-26)*(m-(day-1)*1440)/1440;
 for(let i=0;i<n;i++){const t=el("text",{x:L-6,y:top+i*rh+12,"text-anchor":"end"},svg);t.textContent=label(i)}
 rows.forEach(r=>{r.segs.forEach(s=>{let a=Math.max(s[0],(day-1)*1440),b=Math.min(s[1],day*1440);if(b<=a)return;
  const rc=el("rect",{x:x(a),y:top+r.row*rh+2,width:Math.max(1,x(b)-x(a)-2),height:rh-4,rx:3,fill:s[2]},svg);hover(rc,r.tip)})})}
function draw(){const day=+sel.value;
 gantt("g_in",D.inb.map(r=>({row:r[0],segs:[[r[2],r[3],"var(--series-1)"],[r[3],r[3]+K.changeover,"var(--neutral)"]],
  tip:`<b>${r[5]}</b> at B${r[0]+1}<br>arrived ${clk(r[1])}, waited ${(r[2]-r[1]).toFixed(0)} min<br>unloading ${clk(r[2])}-${clk(r[3])}, ${r[4]} parcels`})),
  D.nb,i=>"B"+(i+1)+" arm "+(i<D.nb/2?1:2),day);
 const outRows=[];D.out.forEach(r=>{for(const sh of [-1440,0,1440]){const o=(day-1)*1440+sh;
  outRows.push({row:r[0]-1,segs:[[r[1]+o,r[2]+o,"var(--series-1)"],[r[2]+o,r[3]+o,"var(--series-1-soft)"]],
  tip:`<b>${r[4]}</b> route ${r[5]}<br>door ${r[0]}, docks ${clk(r[1])}, P ${clk(r[2])}, U ${clk(r[3])}<br>planned ${r[6]} parcels`})}});
 gantt("g_out",outRows,D.nd,i=>"Door "+(i+1),day);
 const svg=document.getElementById("g_q");svg.innerHTML="";const W=svg.clientWidth||1100,L=70,top=6,h=110;svg.setAttribute("height",h+26);
 axis(svg,W,L,top,h);let mx=1;for(let i=0;i<D.qt.length;i++)if(D.qt[i]>=(day-1)*1440&&D.qt[i]<day*1440)mx=Math.max(mx,D.ql[i]);
 [0,mx].forEach(v=>{const t=el("text",{x:L-6,y:top+h-h*v/mx+4,"text-anchor":"end"},svg);t.textContent=v});
 const X=m=>L+(W-L-26)*(m-(day-1)*1440)/1440,Y=v=>top+h-h*v/mx;let d="",prev=0;
 for(let i=0;i<D.qt.length;i++){if(D.qt[i]<(day-1)*1440){prev=D.ql[i];continue}if(D.qt[i]>=day*1440)break;
  d+=(d?"L":"M")+X(Math.max(D.qt[i],(day-1)*1440))+","+Y(prev)+"L"+X(D.qt[i])+","+Y(D.ql[i]);prev=D.ql[i]}
 d+="L"+X(day*1440)+","+Y(prev);el("path",{d:d,fill:"none",stroke:"var(--series-1)","stroke-width":2},svg);
 const hit=el("rect",{x:L,y:top,width:W-L-26,height:h,fill:"transparent"},svg);
 hit.addEventListener("mousemove",ev=>{const r=svg.getBoundingClientRect(),m=(day-1)*1440+(ev.clientX-r.left-L)/(W-L-26)*1440;let q=0;
  for(let i=0;i<D.qt.length&&D.qt[i]<=m;i++)q=D.ql[i];tip.innerHTML=`${clk(m)}: <b>${q}</b> trailers waiting`;tip.style.display="block";
  tip.style.left=(ev.clientX+12)+"px";tip.style.top=(ev.clientY+12)+"px"});hit.addEventListener("mouseleave",()=>tip.style.display="none")}
document.getElementById("tbl").innerHTML="<tr><th>Destination</th><th>Station</th><th>Parcels per day</th><th>Trips per day serving it</th><th>Home door</th></tr>"+
 D.dest.map(r=>`<tr><td>${r[0]}</td><td>${r[1]}</td><td>${fmt(r[2])}</td><td>${r[3]}</td><td>${r[4]}</td></tr>`).join("");
sel.onchange=draw;window.onresize=draw;draw();
</script></body></html>"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="HUB_140K plan page")
    ap.add_argument("--out", default=None)
    ap.add_argument("--inbound-rule", choices=["prio", "fcfs"], default="prio", help="MASTER: prio (baseline) -> outputs/HUB_140K, fcfs -> outputs/HUB_140K_fcfs")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    page = build(Path(a.out or HERE / "outputs" / ("HUB_140K" if a.inbound_rule == "prio" else "HUB_140K_fcfs")), a.inbound_rule)
    if not a.no_open:
        webbrowser.open(page.resolve().as_uri())
