"""
run_files.py  -  small files every run writes next to kpi.json, for the dashboard (code/dashboard/build_index.py)
==============================================================================================================
  run_info.json   case, preset, switches, seed, code version, run time, checks passed
  checks.csv      every check of the run, passed or not
  trailers.js     one row per outbound trailer (dock, P, U, L, departure, parcels, missed, why it left) and, per minute,
                  the parcels reaching its door floor and the parcels loaded: the trailer drill-down of the run page
The conventional run writes them too; kpi.json and hub_results.xlsx are not touched.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def code_version() -> str:
    v = "unknown"
    for p in (HERE.parent / "VERSION", HERE.parent.parent / "VERSION"):
        if p.exists():
            v = p.read_text(encoding="utf-8").strip().splitlines()[0]
            break
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(HERE.parent), capture_output=True, text=True, timeout=5)
        if h.returncode == 0 and h.stdout.strip():
            v += " (git " + h.stdout.strip() + ")"
    except Exception:
        pass
    return v


def _counts(times, t0, n):
    if len(times) == 0 or n <= 0:
        return []
    i = np.clip(np.floor(np.asarray(times) - t0).astype(int), 0, n - 1)
    c = np.bincount(i, minlength=n)
    return c.tolist()


def write(out, case, settings, seeds, t_start, P, S, L, outs, win, checks, n_in):
    out = Path(out)
    checks.to_csv(out / "checks.csv", index=False)
    lv = S.get("live")
    k = np.asarray(S["k"], dtype=int); tf = np.asarray(S["t_floor"], dtype=float); comp = np.asarray(L["comp"], dtype=float)
    ids = win["truck_id"].astype(str).to_numpy()
    dock = outs["dock_min"].to_numpy(dtype=float); dep = outs["depart_min"].to_numpy(dtype=float)
    Pm = outs["P_min"].to_numpy(dtype=float); Um = outs["U_min"].to_numpy(dtype=float)
    U0 = lv["U0"] if lv is not None else (win["U_plan_min"].to_numpy(dtype=float) if "U_plan_min" in win else Um)
    dk0 = lv["dock0"] if lv is not None else (win["dock_min"].to_numpy(dtype=float))
    why = lv["why"] if lv is not None else outs["status"].astype(str).tolist()
    Lm = win["L_min"].to_numpy(dtype=float) if "L_min" in win else Um
    order = np.argsort(k, kind="stable"); ks = k[order]
    bounds = np.searchsorted(ks, np.arange(len(win) + 1))
    rows = []
    for j in range(len(win)):
        g = order[bounds[j]:bounds[j + 1]]
        a = tf[g]; c = comp[g]; c = c[np.isfinite(c)]
        t0 = float(np.floor(min(np.nanmin(a) if len(a) else dock[j], dock[j], dk0[j])))
        t1 = float(np.ceil(max(dep[j], np.nanmax(a) if len(a) else dep[j]))) + 1
        n = int(t1 - t0)
        rows.append({"id": ids[j], "door": int(outs["bay"].iloc[j]), "route": str(outs["route"].iloc[j]), "P": round(float(Pm[j]), 2), "L": round(float(Lm[j]), 2),
                     "U0": round(float(U0[j]), 2), "U": round(float(Um[j]), 2), "dock0": round(float(dk0[j]), 2), "dock": round(float(dock[j]), 2),
                     "dep": round(float(dep[j]), 2), "why": str(why[j]), "n": int(len(g)), "missed": int(outs["parcels_left_behind"].iloc[j]),
                     "missed_bay": int(outs["left_behind_missed_the_bay"].iloc[j]), "full": bool(outs["full_trailer"].iloc[j]),
                     "t0": t0, "arr": _counts(a, t0, n), "load": _counts(c, t0, n)})
    (out / "trailers.js").write_text("window.TRAILERS=" + json.dumps(rows, separators=(",", ":")) + ";\n", encoding="utf-8")   # loaded by run.html with a script tag (works offline)
    info = {"case": case, "folder": out.parent.name if out.parent.name != "outputs" else settings.get("folder"),
            "preset": settings.get("preset"), "engine": settings.get("engine"), "text": settings.get("text"),
            "switches_off": [s for s, v in settings.get("switches", {}).items() if not v] if settings.get("engine") == "live" else [],
            "changed": settings.get("changed", []), "forced_off": settings.get("forced_off", []), "weights": settings.get("weights"),
            "seeds": seeds, "code_version": code_version(), "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
            "seconds": round(time.time() - t_start, 1), "checks_passed": int(checks["passed"].astype(bool).sum()), "checks_total": int(len(checks)),
            "checks_failed": checks.loc[~checks["passed"].astype(bool), "check"].tolist()}
    (out / "run_info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info
