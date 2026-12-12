"""
inbound_agent.py  -  INBOUND agent: crew help at the bays (I3). The yard order is the baseline's Prio (not an agent decision at 140k)
===================================================================================================================
I1  HUB_140K_AG: Prio is a BASELINE rule in hub master final (inbound_prio.py), so the agentic run uses the baseline's key unchanged
    (baseline_keys); prio_keys below is the earlier agent version, kept for reference and agents/prio_check.py.
    Earlier text: Prio (BINDING RULE, set by the Inbound owner; never replaced by least slack, FCFS or any other order unless the owner says so).
    Every time an inbound bay frees up, all trailers in the yard are re-ranked:
      1. parcel-weighted average needed-by time of the trailer's parcels (needed-by = U - 15 of the outbound trailer each parcel is
         assigned to, from the plan's dispatch windows); earliest first; 5-min bands, values in the same band tie
      2. tie-break: parcel-weighted load stage (last stop first: stage 0 = last stop = loaded first, so it is needed first)
      3. tie-break: actual arrival time, then trailer id
    Bay: the free bay with the fewest parcels so far (10-min changeover applies).
    The ranking runs inside the event loop (sorting.simulate_sorting, socket 1); this module only builds the keys and checks the order.
I2  Hold in yard: INACTIVE. Holding a free bay for a trailer that has not arrived yet contradicts Prio (the baseline rule), so it is off.
I3  Unloading speed: an idle crew (its bay empty and nobody in the yard) walks to a busy bay of the same arm (3 min) and helps
    (5 bays per arm at 140k: the busy, unhelped bay with the most parcels left):
    that trailer unloads at 1.8 x U. Crews never leave their arm and are never added. When the loop reaches its soft cap Sorting
    sends SIR1 and every helper goes home (unloading slows back to U). The arm buffer pause (procedure P2) stays as it is.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BAND_MIN = 5.0          # I1: needed-by times in the same 5-min band tie
CREW = {"factor": 1.8,  # I3: two crews unload at 1.8 x U (ASSUMED)
        "walk": 3.0,    # minutes to walk to the other bay of the arm (ASSUMED)
        "soft": 180,    # S3: loop soft cap (90% of the loop; policy.py sets it from SortingConfig.loop_capacity: 540 of 600 at 140k)
        "resume": 160}  # SIM1: loop back below 80% (480 of 600 at 140k): crews may help again
SOFT_SHARE, RESUME_SHARE = 0.90, 0.80   # HUB_140K_AG: the caps follow the loop (were 180 / 160 written for a 200-parcel loop)


def baseline_keys(inb: dict, log: pd.DataFrame) -> tuple[list, pd.DataFrame]:
    """HUB_140K_AG: the yard order of the BASELINE run, used unchanged by the agentic run (Prio is a baseline rule in hub master final).
    Prio (default): the team's key from inbound_prio.py, as hub.py builds it for the conventional run: (5-min band of prio_score_min, load_stage,
    arrival, truck id). --inbound-rule fcfs: first come, first served (arrival, truck id). Returns the keys and the table for the bay log."""
    arr = log["arrival_min"].to_numpy(dtype=float); ids = log["truck_id"].astype(str).to_numpy()
    key = inb.get("key")
    if key is not None:
        nb = log["prio_score_min"].to_numpy(dtype=float); st = log["load_stage"].to_numpy(dtype=float)
        band = np.floor(nb / BAND_MIN)
        keys = [tuple(k) for k in key]
    else:
        nb = np.full(len(log), np.nan); st = np.zeros(len(log)); band = np.zeros(len(log))
        keys = [(0.0, 0.0, float(a), str(i)) for a, i in zip(arr, ids)]
    tbl = pd.DataFrame({"truck_id": ids, "needed_by_avg_min": np.round(nb, 1), "band": band, "stage_avg": st, "arrival_min": arr,
                        "parcels": log["parcels_on_truck"].to_numpy(dtype=int)})
    return keys, tbl


def prio_keys(P: dict, win: pd.DataFrame, tab: np.ndarray, log: pd.DataFrame, n_in: int, close_min: float) -> tuple[list, pd.DataFrame]:
    """I1 key of every real inbound trailer (rows of `log`, in the same order as P["trailer"])."""
    real = np.asarray(P["trailer"]) < n_in
    tr = np.asarray(P["trailer"])[real].astype(int)
    k = np.asarray(P["out_truck"])[real].astype(int)
    ty = np.asarray(P["type"])[real].astype(int)
    need = (win["U_min"].to_numpy(dtype=float) - close_min)[k]                  # needed-by of each parcel = U - 15 of its outbound trailer
    stage = np.asarray(tab)[k, ty].astype(float)                                 # 0 = last stop = loaded first
    cnt = np.bincount(tr, minlength=n_in).astype(float)
    need_avg = np.bincount(tr, weights=need, minlength=n_in) / np.maximum(cnt, 1)
    st_avg = np.bincount(tr, weights=stage, minlength=n_in) / np.maximum(cnt, 1)
    arr = log["arrival_min"].to_numpy(dtype=float)
    ids = log["truck_id"].astype(str).to_numpy()
    id_rank = np.empty(n_in, dtype=int); id_rank[np.argsort(ids, kind="stable")] = np.arange(n_in)
    band = np.floor(need_avg / BAND_MIN).astype(int)
    keys = [(int(band[i]), round(float(st_avg[i]), 6), float(arr[i]), int(id_rank[i])) for i in range(n_in)]
    tbl = pd.DataFrame({"truck_id": ids, "needed_by_avg_min": np.round(need_avg, 1), "band": band, "stage_avg": np.round(st_avg, 3),
                        "arrival_min": arr, "parcels": cnt.astype(int)})
    return keys, tbl


def prio_order_ok(keys: list, arr: np.ndarray, sel: np.ndarray) -> tuple[bool, int]:
    """Every trailer started (selected at sel[i]) had the lowest key among the trailers waiting in the yard at that moment.
    Returns (ok, number of violations)."""
    n = len(keys); bad = 0
    K = keys
    for i in range(n):
        t = sel[i]
        for j in range(n):
            if j != i and arr[j] <= t + 1e-9 and sel[j] > t + 1e-9 and K[j] < K[i]:
                bad += 1
                break
    return bad == 0, bad


def inbound_log(log_fcfs: pd.DataFrame, inb: dict, bcfg, keys_tbl: pd.DataFrame, crew_moves: list) -> pd.DataFrame:
    """The bay log of the agentic run (Prio order, crew help, pauses), in the same row order and columns as inbound.simulate_bays."""
    t = log_fcfs.copy()
    st = np.asarray(inb["start"], dtype=float); en = np.asarray(inb["end"], dtype=float); by = np.asarray(inb["bay"], dtype=int)
    t["bay_index"] = by
    t["bay"] = ["B%d" % (b + 1) for b in by]
    t["arm"] = [b // bcfg.bays_per_arm + 1 for b in by]
    t["start_min"] = st
    t["end_min"] = en
    t["changeover_end_min"] = en + bcfg.changeover_min
    t["wait_min"] = st - t["arrival_min"].to_numpy(dtype=float)
    t["unload_min"] = en - st
    pz = np.zeros(len(t))
    pauses = inb.get("pauses") or {}
    for i in range(len(t)):                                                      # minutes the unloading stood still (its arm backed up)
        for a, b in pauses.get(int(by[i]) // bcfg.bays_per_arm, []):
            pz[i] += max(0.0, min(b, en[i]) - max(a, st[i]))
    t["paused_min"] = pz
    helped = np.zeros(len(t))
    for (a, b, _from, to_bay) in crew_moves:                                     # unloading minutes (pauses excluded) a second crew helped this trailer (I3)
        m = (by == to_bay) & (st < b) & (en > a)
        for i in np.flatnonzero(m):
            lo, hi = max(a, st[i]), min(b, en[i])
            if hi <= lo:
                continue
            ov = hi - lo
            for pa, pb in pauses.get(int(by[i]) // bcfg.bays_per_arm, []):
                ov -= max(0.0, min(pb, hi) - max(pa, lo))
            helped[i] += max(0.0, ov)
    t["crew_help_min"] = helped
    t.attrs["crew_factor"] = CREW["factor"]
    dist = bcfg.bay_table().set_index("bay")["distance_to_centre_m"]
    travel = t["bay"].map(dist) / bcfg.conveyor_speed_mps / 60.0
    t["first_parcel_at_centre_min"] = t["start_min"] + travel
    t["last_parcel_at_centre_min"] = t["end_min"] + travel
    if "selected" in inb:
        t["released_from_yard_min"] = np.asarray(inb["selected"], dtype=float)
    t["prio_band"] = keys_tbl["band"].to_numpy()
    t["prio_needed_by_avg_min"] = keys_tbl["needed_by_avg_min"].to_numpy()
    t["prio_stage_avg"] = keys_tbl["stage_avg"].to_numpy()
    return t


def crew_moves_from_events(ev: list, bcfg) -> list:
    """(from, to, home bay, bay helped) of every crew help period, from the ISM2 events of the run."""
    out = []; open_ = {}
    for e in ev:
        if e[0] != "ISM2":
            continue
        _, t, b, rate, h, why = e
        if why == "crew joins":
            open_[(h, b)] = t
        else:
            a = open_.pop((h, b), None)
            if a is not None:
                out.append((a, t, int(h), int(b)))
    for (h, b), a in open_.items():
        out.append((a, a, int(h), int(b)))
    return out
