"""
kpi_page.py  -  the six KPIs of a run, and the KPI page (one page for all cases)
================================================================================
Every run writes outputs/<case>/kpi.json (kpi_data); the page outputs/kpi_dashboard.html (write_kpi_page) reads the kpi.json of every case folder it finds
and shows ONE case at a time (a button per scenario, a sub-button per case, "No scenario" = the baseline), with the baseline drawn as a marker beside every
bar so the effect of the scenario can be seen. The page is rebuilt after every run, so it holds the cases run so far.
Rebuild it without a run:  python dashboard/kpi_page.py outputs

The KPIs (all times in minutes, day = 06:00 to 06:00, shift = 8 h from 06:00: shift 1 06-14, shift 2 14-22, shift 3 22-06):
  1 late departures           outbound trailers that leave after their planned departure P (held_min > 0), per day of P; minutes late of those
  2 inbound hold time         minutes a trailer waits in the truck yard from its arrival at the hub to the start of unloading (wait_min), per day of arrival
  3 unloading time delay      minutes the unloading stood still because the inbound arm was backed up (loop full), per day, from Truck_Bay_Log paused_min
  4 rerouted parcels          parcels Sorting sent to an alternate trip (same count as the Summary line), per day on which the parcel reached its bay
  5 missed parcels            parcels left behind by a trailer that left (each counted when its trailer left without it), per day of P; split: missed the bay / not loaded by U
                              (/ stop cut by a closed road, in the road-closure cases)
  6 missed parcels overflow   missed parcels that went into a staging box above its capacity (both boxes full), per shift in which they were missed;
                              the average is over the shifts of the run (shift 1 of day 1 to the shift of the last departure)
The indicators of the hub dashboard (parcels sorted so far, trailers at bays, parcels in staging boxes, parcels waiting for the load order, ...) stay as they are.
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DAY, SHIFT = 1440.0, 480.0


def _per(idx: np.ndarray, w: np.ndarray, n: int) -> list:
    return [float(x) for x in np.bincount(idx, weights=w, minlength=n)[:n]]


def pending_missed(stginfo, outs: pd.DataFrame, times) -> list:
    """HUB_140K_AG: missed parcels OUTSTANDING (pending) at each time T: missed by T and not yet loaded on a later trailer by T.
    With staging each miss has t_miss (its trailer left without it) and done (loaded on the trailer Dispatch gave it; NaN = never, still pending at
    the end of the run). Without staging nothing comes back: every miss stays pending (it needs a backup truck)."""
    times = [float(T) for T in times]
    g = (stginfo or {}).get("stg") if stginfo and stginfo.get("on") else None
    if g is not None and "resolved_t" in stginfo:                                 # HUB_140K_AG: count-based, also when the staging passes did not settle
        tm = np.asarray(g["t_miss"], dtype=float); rt = np.asarray(stginfo["resolved_t"], dtype=float)
        return [max(0, int((tm <= T + 1e-9).sum()) - int((rt <= T + 1e-9).sum())) for T in times]
    if g is not None and "done" in stginfo and len(stginfo["done"]) == len(g["t_miss"]):
        tm = np.asarray(g["t_miss"], dtype=float); dn = np.asarray(stginfo["done"], dtype=float)
        return [int(((tm <= T + 1e-9) & ~(dn <= T + 1e-9)).sum()) for T in times]
    dep = outs["depart_min"].to_numpy(dtype=float); lb = outs["parcels_left_behind"].to_numpy(dtype=float)
    return [int(lb[dep <= T + 1e-9].sum()) for T in times]


def kpi_data(case: str, text: str, outs: pd.DataFrame, log: pd.DataFrame, S: dict, stginfo, n_days: int, loop_capacity: int, n_in: int) -> dict:
    """The six KPIs of one run as plain lists (one value per day or per shift)."""
    nd = max(int(n_days), int(float(outs["depart_min"].max()) // DAY) + 1, int(float(np.max(S["t_bay"])) // DAY) + 1)
    oday = np.clip((outs["P_min"].to_numpy(dtype=float) // DAY).astype(int), 0, nd - 1)
    held = outs["held_min"].to_numpy(dtype=float)
    late = held > 1e-6
    # 1. late departures
    k1 = {"late": _per(oday, late.astype(float), nd), "departing": _per(oday, np.ones(len(outs)), nd), "late_min_sum": _per(oday, np.where(late, held, 0.0), nd),
          "late_max": [float(held[late & (oday == d)].max()) if (late & (oday == d)).any() else 0.0 for d in range(nd)]}
    # 2. inbound hold (arrival day)
    arr = log["arrival_min"].to_numpy(dtype=float); wait = log["wait_min"].to_numpy(dtype=float) if "wait_min" in log else (log["start_min"] - log["arrival_min"]).to_numpy(dtype=float)
    aday = np.clip((arr // DAY).astype(int), 0, nd - 1); held_in = wait > 1e-9
    k2 = {"arrived": _per(aday, np.ones(len(log)), nd), "held": _per(aday, held_in.astype(float), nd), "wait_sum": _per(aday, wait, nd),
          "wait_max": [float(wait[aday == d].max()) if (aday == d).any() else 0.0 for d in range(nd)]}
    # 3. unloading delay (paused: arm backed up)
    pz = log["paused_min"].to_numpy(dtype=float) if "paused_min" in log else np.zeros(len(log))
    pz = np.where(pz > 1e-6, pz, 0.0)                                              # rounding noise is not a pause
    sday = np.clip((log["start_min"].to_numpy(dtype=float) // DAY).astype(int), 0, nd - 1)
    k3 = {"paused_min": _per(sday, pz, nd), "paused_trailers": _per(sday, (pz > 1e-9).astype(float), nd), "loop_peak": int(S["loop_occ_max"]), "loop_capacity": int(loop_capacity)}
    # 4. rerouted parcels (journeys through the loop, as in the Summary), per day on which the parcel reached its bay
    pday = np.clip((np.asarray(S["t_bay"], dtype=float) // DAY).astype(int), 0, nd - 1)
    mv = np.asarray(S["moves"]) > 0 if "moves" in S else np.zeros(len(pday), dtype=bool)
    k4 = {"rerouted": _per(pday, mv.astype(float), nd), "parcels": _per(pday, np.ones(len(pday)), nd)}
    # 5. missed parcels
    lb = outs["parcels_left_behind"].to_numpy(dtype=float)
    mb = outs["left_behind_missed_the_bay"].to_numpy(dtype=float) if "left_behind_missed_the_bay" in outs else lb
    nl = outs["left_behind_not_loaded_by_U"].to_numpy(dtype=float) if "left_behind_not_loaded_by_U" in outs else np.zeros(len(lb))
    k5 = {"missed": _per(oday, lb, nd), "missed_the_bay": _per(oday, mb, nd), "not_loaded_by_U": _per(oday, nl, nd),
          # HUB_140K_AG: outstanding = missed parcels still pending (not yet loaded on a later trailer) at the end of each day, and at the end of the run.
          # It was only the parcels that never got a box or a trip (no_box + no_trip); parcels waiting in a box at the end were not counted.
          "outstanding_day": pending_missed(stginfo, outs, [(d + 1) * DAY for d in range(nd)]),
          "outstanding": pending_missed(stginfo, outs, [np.inf])[0],
          # HUB_140K_AG 2026-12-09: parcels that left more than 24 h after the planned departure of their first trip (once per parcel), by day of that P
          "late1d": int((stginfo or {}).get("late1d", 0)),
          "late1d_day": [int((stginfo or {}).get("late1d_by_day", {}).get(d + 1, 0)) for d in range(nd)]}
    if "left_behind_stop_cut_by_road" in outs:                                    # road closure (procedure 5): left at the bay because a closed road cuts their stop
        k5["road_cut"] = _per(oday, outs["left_behind_stop_cut_by_road"].to_numpy(dtype=float), nd)
    # 6. overflow per shift
    last = int(np.floor(float(outs["depart_min"].max()) / SHIFT)) + 1
    ms, ov, has = [0.0] * last, [0.0] * last, bool(stginfo and "daily" in stginfo and stginfo["daily"] is not None and len(stginfo["daily"]))
    if has:
        for r in stginfo["daily"].itertuples():
            i = (int(r.missed_day) - 1) * 3 + int(r.missed_shift) - 1
            if i >= len(ms):
                ms += [0.0] * (i + 1 - len(ms)); ov += [0.0] * (i + 1 - len(ov))
            ms[i] += float(r.parcels_missed); ov[i] += float(r.overflow_above_box_capacity)
    k6 = {"staging": bool(stginfo and stginfo.get("on")), "missed": ms, "overflow": ov, "shifts": len(ms), "avg_overflow": float(np.mean(ov)) if ov else 0.0}
    return {"case": case, "text": text, "n_days": nd, "n_trailers": int(len(outs)), "n_parcels": int(len(pday)), "k1": k1, "k2": k2, "k3": k3, "k4": k4, "k5": k5, "k6": k6}


def write_kpi_json(out: Path, kpi: dict) -> Path:
    p = Path(out) / "kpi.json"
    p.write_text(json.dumps(kpi, separators=(",", ":")), encoding="utf-8")
    return p


def write_kpi_page(root: Path, groups: list, links: bool = True, template: str | None = None) -> Path | None:
    """Reads root/<case>/kpi.json (conventional workflow), root/agentic/<case>/kpi.json (agentic workflow) and root/same_rules/<case>/kpi.json
    (run B: conventional + Dispatch's rules, SAME_RULES_B) for every case folder (links=True),
    or root/kpi.json (a single run in its own folder), and writes root/kpi_dashboard.html."""
    root = Path(root)
    cases, agentic, same = {}, {}, {}
    if links:
        for f in sorted(root.glob("conventional/*/kpi.json")):                    # LIVE_BUILD: outputs/<preset>/<case>/
            cases[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
        for f in sorted(root.glob("agentic/*/kpi.json")):                          # the agentic workflow of the same cases (hub.py --workflow agentic)
            agentic[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
        for f in sorted(root.glob("same_rules/*/kpi.json")) + sorted(root.glob("earlier_runs/same-rules/*/kpi.json")):   # SAME_RULES_B: run B (old, conventional + Dispatch's rules)
            same[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
    elif (root / "kpi.json").exists():
        k = json.loads((root / "kpi.json").read_text(encoding="utf-8"))
        (agentic if k.get("workflow") == "agentic" else same if k.get("workflow") == "same-rules" else cases)[k["case"]] = k   # SAME_RULES_B
    if not cases and not agentic and not same:
        return None
    html = template if template is not None else (HERE / "kpi_dashboard_template.html").read_text(encoding="utf-8")
    data = {"groups": groups, "cases": cases, "agentic": agentic, "same": same, "links": bool(links), "base": "BASE",   # SAME_RULES_B: "same" = run B
            "comm": (root / "agent_communication.html").exists() or bool(agentic)}
    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n'
            + html.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":"))) + "\n</html>\n")
    path = root / "kpi_dashboard.html"
    path.write_text(page, encoding="utf-8")
    return path


if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))
    import scenarios
    r = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "outputs")
    print(write_kpi_page(r, scenarios.catalog()))
