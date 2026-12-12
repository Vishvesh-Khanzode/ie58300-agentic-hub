"""
dashboard/hub_page.py  -  the live hub dashboard: turns the model results into one HTML page.
Template (HTML, CSS, JavaScript): dashboard/hub_dashboard_template.html. The run data is inserted at /*__DATA__*/.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def dashboard_payload(cfg, bcfg, hc, log, P, S, win, trk, asg, outs, L, stginfo=None, n_real=None, agents=None) -> dict:
    """Everything the page needs. Parcels travel as one 16-bit number each (piece id + extra laps); the page rebuilds
    every parcel's times from the trailer start, U, the belt lengths and speeds, so the replay matches the model."""
    types = list(cfg.types)
    n_in, n_out = len(log), len(win)
    assert len(types) <= 16, "the page packs a destination into 4 bits (16 destinations at most)"
    key = P["out_truck"].astype(np.int64) * 16 + P["type"].astype(np.int64)                     # HUB_140K_SORT (was * 8: destinations 9-14 fell onto the next trip)
    uniq, inv = np.unique(key, return_inverse=True)
    m_unit = hc.parcel_pitch_m / hc.loop_speed_mps / 60.0 / 16.0                                 # merge wait is sent in 1/16 of a belt slot
    mwait = S["entry"] - S["t_a"]
    merge = np.rint(mwait / m_unit).astype(np.int64)                                           # wait to merge onto the loop, exact for whole belt slots
    odd = (np.abs(mwait - merge * m_unit) > 1e-7) | (merge >= (1 << 10))                       # waits for room on a full loop are not whole slots: sent as a short exceptions list
    merge[odd] = 0
    merge_x = [[int(i), round(float(mwait[i]), 9)] for i in np.flatnonzero(odd)]
    if len(uniq) >= (1 << 14) or int(S["passes"].max()) >= (1 << 8):
        raise ValueError("dashboard encoding limit reached (too many truck/destination pieces or laps)")
    words = (inv.astype(np.uint32) | (S["passes"].astype(np.uint32) << 14) | (merge.astype(np.uint32) << 22)).astype("<u4")   # piece id (14 bits) + laps ridden (8 bits) + merge wait (10 bits)
    loads = np.bincount(P["trailer"], minlength=n_in)
    in_t = [[str(r.truck_id), round(float(r.arrival_min), 3), float(r.start_min), float(r.end_min), int(r.bay_index), int(loads[i]), round(float(getattr(r, 'late_min', 0.0) or 0.0), 1)]
            for i, r in enumerate(log.itertuples())]
    stops = {}
    g = (asg.groupby(["truck_id", "destination"]).agg(arr=("arrival_min", "min"), due=("due_min", "min")).reset_index().sort_values(["truck_id", "arr"]))
    for r in g.itertuples():
        stops.setdefault(r.truck_id, []).append([r.destination, round(float(r.arr), 1), round(float(r.due), 1)])
    out_t = []
    for k in range(n_out):
        tid = str(win["truck_id"].iloc[k])
        route = [s.strip() for s in str(trk["route_stops"].iloc[k]).split(">")]
        n_stage = len(route) if hc.lifo else 1
        starts = [None if np.isnan(L["start"][k, s]) else float(L["start"][k, s]) for s in range(n_stage)]     # when each stage starts loading (last stop first)
        out_t.append([tid, route, int(win["bay"].iloc[k]) - 1, float(win["dock_min"].iloc[k]), float(win["needed_by_min"].iloc[k]), float(win["P_min"].iloc[k]),
                      round(float(win["L_min"].iloc[k]), 2), float(win["U_min"].iloc[k]), int(outs["parcels_sorted_to_trailer"].iloc[k]),
                      round(float(outs["depart_min"].iloc[k]), 3), int(outs["parcels_left_behind"].iloc[k]), stops.get(tid, []), starts,
                      float(win["dock_plan_min"].iloc[k]) if "dock_plan_min" in win else float(win["dock_min"].iloc[k]), bool(win["no_dock"].iloc[k]) if "no_dock" in win else False])
    stg_list = []; stg_ev = []
    stg_tot = {"on": bool(getattr(hc, "staging", False))}
    if stginfo and stginfo.get("stg") is not None:
        g = stginfo["stg"]; pl = g["placed"]
        order = np.argsort(g["t_miss"][pl], kind="stable")
        stg_list = [[int(b), round(float(a), 3), round(float(r), 3), int(sh), int(ty)] for b, a, r, sh, ty in
                    zip(g["box"][pl][order], g["t_miss"][pl][order], g["t_rel"][pl][order], g["shift"][pl][order], g["typ"][pl][order])]
        done_ = np.asarray(stginfo["done"], dtype=float)
        if not stginfo.get("done_paired", True) and "resolved_t" in stginfo:          # HUB_140K_AG: passes did not settle -> the k-th earliest resolution goes to the k-th earliest miss
            done_ = np.full(len(g["t_miss"]), np.nan); om = np.argsort(np.asarray(g["t_miss"], dtype=float), kind="stable")
            rt = np.sort(np.asarray(stginfo["resolved_t"], dtype=float))[:len(om)]; done_[om[:len(rt)]] = rt
        stg_ev = [[round(float(a), 3), (round(float(d), 3) if np.isfinite(d) else -1)] for a, d in zip(g["t_miss"], done_)]
        stg_tot.update({k: stginfo[k] for k in ("missed", "placed", "no_box", "no_trip", "peak_box", "hold_mean_h", "hold_max_h") if k in stginfo})
    delay = S["t_bay"] - S["t_free"]
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    pay = {
        "types": types, "startHour": cfg.first_shift_start_hour, "dayMinutes": cfg.shifts_per_day * shift_min, "shiftMinutes": shift_min,
        "periodMinutes": cfg.period_minutes, "nDays": int(cfg.n_days), "U": bcfg.unload_rate_U, "changeover": bcfg.changeover_min,
        "pauses": {str(int(j)): [[round(float(a), 6), round(float(b), 6)] for a, b in w] for j, w in (getattr(bcfg, "pauses", None) or {}).items()},
        "closures": [[int(b), round(float(a), 3), round(float(e), 3)] for b, a, e in (getattr(bcfg, "closures", None) or [])],
        "outClosures": [[int(b), round(float(a), 3), round(float(e), 3)] for b, a, e in (getattr(bcfg, "out_closures", None) or [])],
        "loop": {"length": hc.loop_length_m, "speed": hc.loop_speed_mps, "pitch": hc.parcel_pitch_m, "capacity": hc.loop_capacity, "angle": hc.arm_angle_deg},
        "armSpeed": hc.arm_speed_mps, "inBay": list(hc.inbound_bay_m), "outBay": list(hc.outbound_bay_m),
        "floorCap": hc.bay_floor_capacity, "armBuffer": int(getattr(hc, "arm_buffer", 38)), "maxRecirc": hc.max_recirc, "maxLaps": int(S["passes"].max()), "closeMin": hc.close_min, "earlyFull": bool(__import__("dispatch").FULL_LEAVES_EARLY), "scenario": getattr(bcfg, "scenario", None),
        "lifo": bool(hc.lifo), "loadRate": float(hc.load_rate), "floorRate": float(hc.floor_rate),
        "totals": {"parcels": int(len(delay)), "trailers": n_out, "late": int((outs["held_min"] > 1e-6).sum()),
                   "leftBehind": int(outs["parcels_left_behind"].sum()), "meanDelayMin": round(float(delay.mean()), 4),
                   "extraLapPct": round(100 * float((S["passes"] > 0).mean()), 2),
                   "heldForSequence": int((L["seq_wait"][L["ok"]] > 1e-9).sum()),
                   "rerouted": int((S["moves"] > 0).sum()) if "moves" in S else 0, "reroutedWaited": int((S["rot"] > 0).sum()) if "rot" in S else 0,
                   "altRoutes": bool(getattr(hc, "alt_routes", False))},
        "nInReal": int(n_real if n_real is not None else n_in), "stageRate": float(getattr(hc, "stage_rate", 10.0)), "stageBoxCap": int(getattr(hc, "stage_box_cap", 200)), "stageOverflow": bool(getattr(hc, "stage_overflow", True)),
        "stageOn": bool(getattr(hc, "staging", False)), "staged": stg_list, "stageEv": stg_ev, "stageTot": stg_tot,
        "mergeWaitMean": round(float((S["entry"] - S["t_a"]).mean()), 6), "mergeUnit": m_unit, "mergeX": merge_x,
        "inT": in_t, "outT": out_t, "pieces": [[int(u // 16), int(u % 16)] for u in uniq],
        "parcels": base64.b64encode(words.tobytes()).decode("ascii"),
    }
    kf = P["out_truck"]; comp = np.asarray(L["comp"], dtype=float)
    comp_rel = np.where(np.isfinite(comp), comp - win["dock_min"].to_numpy(dtype=float)[kf], -1.0).astype("<f4")   # when each parcel was loaded, after its trailer docked (-1 = not loaded)
    cmp_x = base64.b64encode(comp_rel.tobytes()).decode("ascii")   # exact loading times from the model: Dispatch's rule 6 (baseline) and D6 / D4 (agentic) change the load order and speed
    if agents is not None:                                         # agentic run: the agents' layer and the exact replay times the agents changed
        st_ = log["start_min"].to_numpy(dtype=float)[P["trailer"]]
        emit_rel = (np.asarray(S["emit"], dtype=float) - st_).astype("<f4")                         # crew help changes the unloading speed: release time after the trailer's start
        agents = dict(agents, emitX=base64.b64encode(emit_rel.tobytes()).decode("ascii"), cmpX=cmp_x)
        pay["agents"] = agents
    else:
        pay["cmpX"] = cmp_x
    return pay


def write_hub_dashboard(path: Path, payload: dict, template: str | None = None, workflow: str = "conv") -> bool:
    """One page per case holds BOTH workflows: the run data go into a JSON block (hubdata-conv or hubdata-ag) at the top of the page; the block of the
    other workflow, if the page already has it, is kept. The page's "Agent network" switch shows one or the other (#agentic opens the agentic one)."""
    import re
    path = Path(path)
    html = template if template is not None else (HERE / "hub_dashboard_template.html").read_text(encoding="utf-8")
    if "hubdata-conv" not in html:
        raise ValueError("dashboard template does not read the hubdata blocks")
    blocks = {workflow: json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")}
    if path.exists():                                                         # keep the other workflow's run
        old = path.read_text(encoding="utf-8")
        for wf in ("conv", "ag"):
            if wf != workflow:
                m = re.search(r'<script type="application/json" id="hubdata-%s">(.*?)</script>' % wf, old, re.S)
                if m:
                    blocks[wf] = m.group(1)
    data = "".join('<script type="application/json" id="hubdata-%s">%s</script>\n' % (wf, blocks[wf]) for wf in ("conv", "ag") if wf in blocks)
    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n'
            + data + html + "\n</html>\n")
    path.write_text(page, encoding="utf-8")
    return path.exists() and path.stat().st_size > 10_000


def write_hub_data(path: Path, payload: dict, key: str) -> Path:
    """The data of one run for the one hub dashboard (outputs/hub_dashboard.html): a small script that files the run under key, e.g. "agentic|C2"."""
    js = ("window.HUBDATA=window.HUBDATA||{};window.HUBDATA[" + json.dumps(key) + "]="
          + json.dumps(payload, separators=(",", ":")).replace("</", "<\\/") + ";\n")
    Path(path).write_text(js, encoding="utf-8")
    return Path(path)


def write_hub_shell(root: Path, template: str | None = None, last: str | None = None) -> Path:
    """outputs/hub_dashboard.html: ONE dashboard for every run. It lists the runs that have a hub_data.js (conventional and agentic, every case)
    and loads a run's data when its case is picked; the Agent network switch flips between the two workflows of the case.
    last = the run just made (e.g. "C2/agentic"): the page opens there when the address names no case."""
    root = Path(root)
    runs = {}
    for wf, folder in (("conv", "conventional"), ("ag", "agentic")):
        for f in sorted(root.glob(folder + "/*/hub_data.js")):
            runs.setdefault(f.parent.name, {})[wf] = f.relative_to(root).as_posix()
    html = template if template is not None else (HERE / "hub_dashboard_template.html").read_text(encoding="utf-8")
    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n'
            "<script>const HUBRUNS = " + json.dumps(runs, separators=(",", ":")) + "; const HUBLAST = " + json.dumps(last or "") + ";</script>\n" + html + "\n</html>\n")
    out = root / "hub_dashboard.html"
    out.write_text(page, encoding="utf-8")
    return out


def hub_data_from_page(page: Path, key: str) -> Path | None:
    """Turn an older one-run hub_dashboard.html (data inside) into that run's hub_data.js, without running the case again."""
    import re
    html = Path(page).read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="hubdata-(?:conv|ag)">(.*?)</script>', html, re.S)
    if not m:
        return None
    out = Path(page).parent / "hub_data.js"
    out.write_text("window.HUBDATA=window.HUBDATA||{};window.HUBDATA[" + json.dumps(key) + "]=" + m.group(1) + ";\n", encoding="utf-8")
    return out


def write_redirect(path: Path, target: str) -> None:
    """A small page that opens `target` (the agentic run lives in the case's own page, with the switch on)."""
    Path(path).write_text('<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=' + target + '"><title>Hub Monitor</title></head>'
                          '<body style="font:14px system-ui;padding:24px">The agentic run of this case is in the case\'s hub dashboard: <a href="' + target + '">open it</a>.</body></html>\n', encoding="utf-8")
