"""
kpi_extra.py  -  the three measures added by the final build (both workflows), written to kpi_extra.json next to kpi.json
=====================================================================================================================
kpi.json keeps the team's six KPIs unchanged (so the conventional run stays byte-identical to the frozen version).
The added measures:
  late parcel-minutes  every parcel delivered in the run: minutes past its due time at its station (missed parcels through their later trip)
  door-floor overflow  parcels that found their door floor full and went to the overflow area
  decisions, requests  trailers held past U and minutes held, parcels caught by holding, helper windows, early docks and hand-overs,
                       each request sent and its answers (agentic runs; the conventional run has none)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


def compute(P, S, L, outs, win, alt, miss, live=None, settings=None) -> dict:
    k = np.asarray(S["k"], dtype=int); ty = np.asarray(P["type"], dtype=int)
    dep = outs["depart_min"].to_numpy(dtype=float)
    Pm = outs["P_min"].to_numpy(dtype=float); Um = outs["U_min"].to_numpy(dtype=float)
    lb = outs["parcels_left_behind"].to_numpy(dtype=int)
    out = {}
    if alt is not None and "grp" in P:
        off = np.asarray(alt["off"], dtype=float); dd = alt["due"]
        g = np.asarray(P["grp"], dtype=np.int64)
        due = pd.Series(g).map(dd).to_numpy(dtype=float) if isinstance(dd, dict) else np.asarray(dd, dtype=float)[g]
        deliv = ~np.asarray(miss, dtype=bool)
        arrive = dep[k] + off[k, ty]
        late = np.maximum(0.0, arrive - due)
        late = np.where(deliv & np.isfinite(late), late, 0.0)
        out["late_parcel_min"] = round(float(late.sum()), 1)
        out["late_parcels"] = int((late > 1e-6).sum())
        out["late_parcel_min_by_day"] = pd.Series(late).groupby((dep[k] // 1440).astype(int)).sum().round(1).reindex(range(8), fill_value=0.0).tolist()
    out["door_floor_overflow"] = int((np.asarray(S["floor_flag"]) == 2).sum())
    out["extra_laps_floor_full"] = int((np.asarray(S["passes"]) > 0).sum())
    out["missed"] = int(lb.sum())
    out["trailers_late_past_P"] = int((dep > Pm + 1e-6).sum())
    out["minutes_late_past_P"] = round(float(np.maximum(0.0, dep - Pm).sum()), 1)
    if live is not None:
        U0 = live["U0"]; dl = pd.DataFrame(live["dlog"], columns=["t", "agent", "code", "subject", "choice", "numbers"])
        held = live["dep"] > U0 + 1e-6
        comp = np.asarray(L["comp"], dtype=float)
        caught = (np.isfinite(comp) & (comp > U0[k] + 1e-9) & (comp <= live["dep"][k] + 1e-9))
        why = pd.Series(live["why"])
        dk0 = live["dock0"]; dk = live["dock"]
        rl = live["rlog"]
        req = {}
        for r in rl:
            d = req.setdefault(r[1], {"sent": 0, "yes": 0, "partly": 0, "no": 0})
            d["sent"] += 1
            if r[6] in d:
                d[r[6]] += 1
        out["decisions"] = {
            "held_past_U": int(held.sum()), "minutes_held_past_U": round(float(np.maximum(0.0, live["dep"] - U0).sum()), 1),
            "parcels_caught_by_holding": int(caught.sum()),
            "D3_decisions": int((dl["code"] == "D3").sum()),
            "help_windows": int(len(live["help"])), "help_minutes": round(float(sum(e - a for _, a, e, _ in live["help"])), 1),
            "early_docks": int((dk < dk0 - 1e-6).sum()), "early_dock_minutes": round(float(np.maximum(0.0, dk0 - dk).sum()), 1),
            "handovers": int((why == "released by D1 (hand-over)").sum()), "left_full": int((why == "full").sum()),
            "D6_move_on": int((dl["code"] == "D6").sum()),
            "left_ready": int(why.str.startswith("ready").sum()), "left_at_limit": int(why.isin(["limit U", "hold ends at the new limit"]).sum()),
        }
        out["requests"] = req
    if settings is not None:
        out["preset"] = settings.get("preset"); out["switches_off"] = [k_ for k_, v in settings.get("switches", {}).items() if not v] if settings.get("engine") == "live" else []
        out["engine"] = settings.get("engine")
    return out


def write(out_dir: Path, d: dict):
    Path(out_dir, "kpi_extra.json").write_text(json.dumps(d, indent=1), encoding="utf-8")
