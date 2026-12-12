"""
inbound_prio.py  -  INBOUND: Prio unload order at the inbound bays (reference implementation)
==============================================================================================
Drop-in replacement for inbound.simulate_bays (FCFS). Returns the same per-trailer log, so hub.run_hub() accepts it unchanged.

Rule at every free inbound bay (re-ranked at every event, among trailers physically in the yard):
    prio_i  = sum_g n_ig * c_g / sum_g n_ig          parcel-weighted average needed-by time of trailer i
    c_g     = U_k(g) - close_min                     live cutoff of the outbound trailer k(g) that carries group g
    stage_i = sum_g n_ig * s_g / sum_g n_ig          s_g = 0 for the last stop of the route (loaded first, LIFO), 1 for the one before, ...
    key_i   = (floor(prio_i / band_min), stage_i, actual arrival, truck_id)   lowest first
Bay: the free bay with the fewest parcels so far, then the lowest number (same as simulate_bays).
A bay is empty for changeover_min after each trailer. A closed bay starts nobody; a trailer already unloading finishes.
Time: minutes from 06:00 on day 1 (as in every team file).
"""
from __future__ import annotations
import heapq
import numpy as np
import pandas as pd

DAY = 1440


def dmin(s):
    """'D03 08:15' -> minutes from 06:00 on day 1 (operating day 06:00 to 06:00)."""
    d, hm = s.split()
    return (int(d[1:]) - 1) * DAY + ((int(hm[:2]) * 60 + int(hm[3:5]) - 360) % DAY)


def prio_table(plan_path, close_min=15.0):
    """One row per inbound trailer: prio_score_min and load_stage, from truck_plan.xlsx
    (Replay_Groups = the outbound trailer of every inbound group on every day, Dispatch_Windows = P and U, Trips = stop order)."""
    rg = pd.read_excel(plan_path, sheet_name="Replay_Groups")
    win = pd.read_excel(plan_path, sheet_name="Dispatch_Windows").set_index("trip_id")
    trips = pd.read_excel(plan_path, sheet_name="Trips").set_index("trip_id")
    P = rg["departure"].map(dmin)                                       # this day's planned departure of the trailer
    U = P + rg["trip_id"].map(win["U_min"] - win["P_min"])               # its hold limit U on the same day
    rg["needed_by_min"] = U - close_min                                  # last moment a parcel may reach the door (Sorting's cut-off)
    stops = {k: [x.strip() for x in str(s).split(">")] for k, s in trips["stops"].items()}
    rg["load_stage"] = [len(stops[k]) - 1 - stops[k].index(d) for k, d in zip(rg["trip_id"], rg["destination"])]
    rg["w_nb"] = rg["parcels"] * rg["needed_by_min"]
    rg["w_st"] = rg["parcels"] * rg["load_stage"]
    g = rg.groupby("inbound_truck")[["parcels", "w_nb", "w_st"]].sum()
    return pd.DataFrame({"prio_score_min": g["w_nb"] / g["parcels"], "load_stage": g["w_st"] / g["parcels"]}), rg


def _rg_scored(plan_path, close_min):
    return prio_table(plan_path, close_min)[1]


def fill_new_trailers(t, rg, miss):
    """PRIO_HOOK: a new inbound trailer (demand case, id 'Ddd-Ss-Pp-Xjj') has no row in Replay_Groups. Its parcels are ready at the same
    time as the planned trailers of its period, so they go to the same outbound trailers: score = parcel-weighted needed-by and load
    stage of the planned groups of the same period and destination (period average if that destination has no planned group)."""
    rg = rg.assign(period=rg["inbound_truck"].str[:9])
    pd_ = rg.groupby(["period", "destination"]).apply(lambda g: pd.Series({"nb": (g["w_nb"].sum() / g["parcels"].sum()),
                                                                          "st": (g["w_st"].sum() / g["parcels"].sum())}))
    pp = rg.groupby("period")[["parcels", "w_nb", "w_st"]].sum()
    types = [c for c in t.columns if c.startswith("type_")]
    t = t.copy()
    for i in t.index[miss]:
        per = str(t.at[i, "truck_id"])[:9]
        w = nb = st = 0.0
        for c in types:
            n = float(t.at[i, c])
            if n <= 0:
                continue
            d = c[len("type_"):]
            if (per, d) in pd_.index:
                x, y = pd_.loc[(per, d), "nb"], pd_.loc[(per, d), "st"]
            else:
                x, y = pp.at[per, "w_nb"] / pp.at[per, "parcels"], pp.at[per, "w_st"] / pp.at[per, "parcels"]
            w += n; nb += n * x; st += n * y
        if w == 0:
            raise ValueError("new trailer %s has no parcels" % t.at[i, "truck_id"])
        t.at[i, "prio_score_min"], t.at[i, "load_stage"] = nb / w, st / w
    return t


def draw_delays(truck_ids, p_late=0.20, mean_min=20.0, cap_min=120.0, seed=583):
    """Late trailers: each is late with probability p_late; delay ~ exponential(mean), between 0.1 and cap. Same draws in every workflow."""
    ids = sorted(truck_ids)
    rng = np.random.default_rng(seed)
    is_late = rng.random(len(ids)) < p_late
    d = np.clip(rng.exponential(mean_min, len(ids)), 0.1, cap_min)
    return {t: round(float(x), 1) for t, l, x in zip(ids, is_late, d) if l}


def simulate_bays_prio(cfg, bcfg, trucks, plan_path, rule="prio", changeover_min=10.0, band_min=5.0,
                       late=None, closures=(), close_min=15.0):
    """rule: 'prio' (default) or 'fcfs' (reference). late: {truck_id: minutes late}. closures: [(bay_index, from_min, to_min)]."""
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    day_min = cfg.shifts_per_day * shift_min
    t = trucks.copy()
    t["scheduled_arrival_min"] = (t["day"] - 1) * day_min + (t["shift"] - 1) * shift_min + t["arrival_min_in_shift"]
    t = t.sort_values(["scheduled_arrival_min", "truck_id"], kind="stable").reset_index(drop=True)
    late = late or {}
    t["late_min"] = t["truck_id"].map(late).fillna(0.0)
    t["arrival_min"] = t["scheduled_arrival_min"] + t["late_min"]          # ACTUAL arrival; the plan (and every deadline) stays on the schedule
    pr, _ = prio_table(plan_path, close_min)
    t["prio_score_min"] = t["truck_id"].map(pr["prio_score_min"])
    t["load_stage"] = t["truck_id"].map(pr["load_stage"])
    miss = t["prio_score_min"].isna()
    if miss.any():                                                      # PRIO_HOOK: new trailers of a demand case (D1-D3) are not in the plan
        t = fill_new_trailers(t, _rg_scored(plan_path, close_min), miss)

    tid, arr = t["truck_id"].tolist(), t["arrival_min"].to_numpy(float)
    L, score, stage = t["parcels_on_truck"].to_numpy(float), t["prio_score_min"].to_numpy(float), t["load_stage"].to_numpy(float)
    import inbound                                                     # HUB_140K_AG: arm_clock for the arm pauses
    n, nb, U = len(t), bcfg.n_bays, bcfg.unload_rate_U

    if rule == "fcfs":
        key = lambda i: (arr[i], tid[i])
    elif band_min > 0:
        key = lambda i: (np.floor(score[i] / band_min), stage[i], arr[i], tid[i])
    else:
        key = lambda i: (score[i], arr[i], tid[i])

    q, seq = [], [0]
    def push(time, kind, x):
        seq[0] += 1
        heapq.heappush(q, (time, seq[0], kind, x))
    for i in range(n):
        push(arr[i], "arrive", i)
    for b, s, e in closures:
        push(s, "close", b); push(e, "open", b)

    yard, free_at, assigned, closed = [], [0.0] * nb, [0] * nb, [False] * nb
    start, end, bay = np.full(n, np.nan), np.full(n, np.nan), np.full(n, -1)

    def decide(now):
        free = sorted((b for b in range(nb) if free_at[b] <= now + 1e-9 and not closed[b]), key=lambda b: (assigned[b], b))
        for b in free:
            if not yard:
                return
            i = min(yard, key=key)                          # re-ranked now, among the trailers that are here
            yard.remove(i)
            _ck = inbound.arm_clock(bcfg, b // bcfg.bays_per_arm) if getattr(bcfg, "pauses", None) else None   # HUB_140K_AG: the arm pauses (loop full), as in the FCFS bays
            start[i], end[i], bay[i] = now, (float(_ck.clk(float(_ck.act(now)) + L[i] / U)) if _ck is not None else now + L[i] / U), b
            free_at[b] = end[i] + changeover_min
            assigned[b] += int(L[i])
            push(free_at[b], "free", b)

    while q:
        now, _, kind, x = heapq.heappop(q)
        if kind == "arrive":
            yard.append(x)
        elif kind == "close":
            closed[x] = True
        elif kind == "open":
            closed[x] = False
            free_at[x] = max(free_at[x], now)
        if q and q[0][0] <= now + 1e-9:
            continue                                        # take in every event of this moment, then decide once
        decide(now)

    if np.isnan(start).any():
        raise RuntimeError("some trailers were never unloaded")
    t["bay_index"] = bay
    t["bay"] = ["B%d" % (b + 1) for b in bay]
    t["arm"] = [b // bcfg.bays_per_arm + 1 for b in bay]
    t["start_min"], t["end_min"] = start, end
    t["wait_min"] = t["start_min"] - t["arrival_min"]
    t["unload_min"] = t["end_min"] - t["start_min"]
    dist = bcfg.bay_table().set_index("bay")["distance_to_centre_m"]
    travel = t["bay"].map(dist) / bcfg.conveyor_speed_mps / 60.0
    t["first_parcel_at_centre_min"] = t["start_min"] + travel
    t["last_parcel_at_centre_min"] = t["end_min"] + travel
    return t
