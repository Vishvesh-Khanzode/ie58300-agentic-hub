"""
inbound_delay.py  -  MASTER delay module: late inbound trailers and inbound bay closures for the operating cases
==============================================================================================================
Stand-alone: it imports only numpy and pandas and knows nothing about any unload rule. It adds delays to
    (1) the baseline hub      (team's inbound.simulate_bays, first come, first served)      -> apply_to_trucks()
    (2) a hub with Prio       (any inbound step that reads the trucks table)                 -> apply_to_trucks()
    (3) the Agentic hub       (inbound_agent.py: its own event loop and ETA notices)         -> install_in_inbound_agent()
and lists bay closures for any inbound step that can take them (closures()); for the baseline, which cannot,
fcfs_bays_with_closures() is the baseline FCFS rule with closures added (equal to simulate_bays when there are none).

The arrival schedule (inbound_assignment.xlsx) is the BASELINE: the truck plan, due times and every deadline are built on it
and never move. This file only says when each trailer is PHYSICALLY at the hub, and when an inbound bay is closed.
It makes no decisions. Every workflow gets exactly the same delays.

    late_i   = u1_i < p_late
    delay_i  = clip( round(-mean * ln(1 - u2_i), 1), 0.1, 120 )        exponential by inverse CDF
    actual_i = scheduled_i + late_i * delay_i
    (u1_i, u2_i) = the first two numbers of numpy.random.default_rng([seed, crc32(truck_id)])

Each trailer has its own two random numbers, so its delay does not depend on the order of drawing, the number of days run,
the workflow or the case: C2 uses the same numbers as C1, so every trailer late in C1 is also late in C2, and by more.
Time: minutes from 06:00 on day 1 (as in every team file).
"""
from __future__ import annotations
import heapq
import zlib
import numpy as np
import pandas as pd

DAY = 1440
SEED = 583
CAP_MIN = 120.0
MIN_DELAY_MIN = 0.1
ETA_NOTICE_MIN = 60.0

# The brief's three operating cases (Inbound's values). C3 = C1 delays + inbound bay B1 (index 0) closed 10:00-14:00 every day.
CASES = {
    "C0": {"name": "No events (reference)",          "p_late": 0.00, "mean_min": 20.0, "closed_bay": None},
    "C1": {"name": "Normal operations",              "p_late": 0.20, "mean_min": 20.0, "closed_bay": None},
    "C2": {"name": "Routine variation / delay",      "p_late": 0.30, "mean_min": 45.0, "closed_bay": None},
    "C3": {"name": "Severe disruption (bay closed)", "p_late": 0.20, "mean_min": 20.0, "closed_bay": 0},
}
CLOSE_FROM_MIN, CLOSE_TO_MIN = 240.0, 480.0      # 10:00 to 14:00 (minutes after 06:00)


# ----------------------------------------------------------------------------------------------
# 1. THE DRAW
# ----------------------------------------------------------------------------------------------
def trailer_uniforms(truck_id: str, seed: int = SEED):
    r = np.random.default_rng([seed, zlib.crc32(str(truck_id).encode())])
    return float(r.random()), float(r.random())


def scheduled_arrival(cfg, trucks: pd.DataFrame) -> pd.Series:
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    return (trucks["day"] - 1) * cfg.shifts_per_day * shift_min + (trucks["shift"] - 1) * shift_min + trucks["arrival_min_in_shift"]


def draw_delays(cfg, trucks: pd.DataFrame, case: str = "C1", seed: int = SEED, p_late=None, mean_min=None) -> pd.DataFrame:
    """One row per trailer: scheduled and actual arrival, delay, ETA notice time, period carry-over.
    `trucks` = the schedule as inbound.load_inbound() returns it (truck_id, day, shift, arrival_min_in_shift, ...)."""
    v = CASES[case]
    p = v["p_late"] if p_late is None else p_late
    mu = v["mean_min"] if mean_min is None else mean_min
    u = np.array([trailer_uniforms(t, seed) for t in trucks["truck_id"]]).reshape(-1, 2)
    late = u[:, 0] < p
    size = np.clip(np.round(-mu * np.log1p(-u[:, 1]), 1), MIN_DELAY_MIN, CAP_MIN)
    a = pd.DataFrame({"truck_id": trucks["truck_id"].to_numpy(), "day": trucks["day"].to_numpy(),
                      "scheduled_arrival_min": scheduled_arrival(cfg, trucks).to_numpy(float).round(1)})
    a["late"] = late
    a["delay_min"] = np.where(late, size, 0.0)
    a["capped"] = late & (size >= CAP_MIN)
    a["actual_arrival_min"] = (a["scheduled_arrival_min"] + a["delay_min"]).round(1)
    a["eta_known_at_min"] = np.where(late, np.maximum(0.0, a["scheduled_arrival_min"] - ETA_NOTICE_MIN), a["scheduled_arrival_min"])
    per = float(cfg.period_minutes)
    a["carried_over"] = (a["actual_arrival_min"] // per) > (a["scheduled_arrival_min"] // per)   # periods start at 06:00
    a["u_late"], a["u_size"] = u[:, 0].round(6), u[:, 1].round(6)
    return a


def late_dict(delays: pd.DataFrame) -> dict:
    """{truck_id: minutes late} for the late trailers."""
    d = delays[delays["late"]]
    return dict(zip(d["truck_id"], d["delay_min"]))


def closures(case: str, n_days: int):
    """[(bay_index, from_min, to_min)] of the case (empty if none)."""
    b = CASES[case]["closed_bay"]
    return [] if b is None else [(b, d * DAY + CLOSE_FROM_MIN, d * DAY + CLOSE_TO_MIN) for d in range(n_days)]


def summary_rows(delays: pd.DataFrame) -> list:
    """Rows for the SCENARIO block of the Summary sheet (item, value)."""
    lt = delays.loc[delays["late"], "delay_min"]
    return [("  late inbound trailers (of %d)" % len(delays), int(len(lt))),
            ("  mean / longest delay of the late ones (min)", f"{lt.mean():.1f} / {lt.max():.1f}" if len(lt) else "0 / 0"),
            ("  late trailers that arrive in a later 2-hour period than scheduled", int(delays["carried_over"].sum()))]


def summary(delays: pd.DataFrame) -> dict:
    lt = delays.loc[delays["late"], "delay_min"]
    return {"trailers": len(delays), "late": int(len(lt)), "late_share": round(len(lt) / len(delays), 3),
            "mean_delay_of_late": round(float(lt.mean()), 1) if len(lt) else 0.0,
            "median": round(float(lt.median()), 1) if len(lt) else 0.0,
            "p95": round(float(lt.quantile(0.95)), 1) if len(lt) else 0.0,
            "max": round(float(lt.max()), 1) if len(lt) else 0.0,
            "at_cap": int(delays["capped"].sum()), "carried_over": int(delays["carried_over"].sum())}


# ----------------------------------------------------------------------------------------------
# 2. ADAPTERS: put the delays into a hub
# ----------------------------------------------------------------------------------------------
def apply_to_trucks(trucks: pd.DataFrame, delays: pd.DataFrame) -> pd.DataFrame:
    """Baseline hub and Prio hub. Returns a copy of the trucks table in which arrival_min_in_shift is the ACTUAL arrival
    (day and shift stay the scheduled ones, so the trailer keeps its place in the plan). Any inbound step that computes the
    arrival from (day, shift, arrival_min_in_shift) then sees the actual arrival, without any change to its code.
    Adds scheduled_arrival_in_shift and late_min for the reports."""
    t = trucks.copy()
    late = t["truck_id"].map(late_dict(delays)).fillna(0.0)
    t["scheduled_arrival_in_shift"] = t["arrival_min_in_shift"]
    t["late_min"] = late
    t["arrival_min_in_shift"] = t["arrival_min_in_shift"] + late
    return t


def fcfs_bays_with_closures(cfg, bcfg, trucks: pd.DataFrame, closures_list=(), changeover_min: float = 0.0) -> pd.DataFrame:
    """Baseline hub when the case closes a bay: the team's simulate_bays rule (one queue, first come first served, nobody
    starts before the one ahead, free bay with the fewest parcels so far) with bay closures and an optional changeover.
    With no closures and changeover 0 it gives exactly simulate_bays (tested). A trailer already unloading finishes."""
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    day_min = cfg.shifts_per_day * shift_min
    t = trucks.copy()
    t["arrival_min"] = (t["day"] - 1) * day_min + (t["shift"] - 1) * shift_min + t["arrival_min_in_shift"]
    t = t.sort_values(["arrival_min", "truck_id"], kind="stable").reset_index(drop=True)
    n, nb, U = len(t), bcfg.n_bays, bcfg.unload_rate_U
    free_at, assigned = [0.0] * nb, [0] * nb
    shut = {b: sorted((s, e) for bb, s, e in closures_list if bb == b) for b in range(nb)}

    def open_at(b, x):                      # earliest moment >= x at which bay b may start a trailer
        for s, e in shut[b]:
            if s <= x < e:
                x = e
        return x
    prev, start, end, bay = 0.0, [], [], []
    for load, arr in zip(t["parcels_on_truck"], t["arrival_min"]):
        cand = [(open_at(b, max(arr, prev, free_at[b])), assigned[b], b) for b in range(nb)]
        s, _, b = min(cand)
        e = s + load / U
        free_at[b] = e + changeover_min
        assigned[b] += int(load)
        prev = s
        start.append(s); end.append(e); bay.append(b)
    t["bay_index"] = bay
    t["bay"] = ["B%d" % (b + 1) for b in bay]
    t["arm"] = [b // bcfg.bays_per_arm + 1 for b in bay]
    t["start_min"], t["end_min"] = start, end
    t["wait_min"] = t["start_min"] - t["arrival_min"]
    t["unload_min"] = t["end_min"] - t["start_min"]
    dist = bcfg.bay_table().set_index("bay")["distance_to_centre_m"]
    tr = t["bay"].map(dist) / bcfg.conveyor_speed_mps / 60.0
    t["first_parcel_at_centre_min"] = t["start_min"] + tr
    t["last_parcel_at_centre_min"] = t["end_min"] + tr
    return t


def install_in_inbound_agent(ia_module, case: str, seed: int = SEED):
    """Agentic hub. Replaces inbound_agent.delays() with this master draw for `case`, so every workflow of
    inbound_agent.py (sequential, priority, agentic) gets these delays, closures and the 60-min ETA notices.
    Use:  import inbound_agent as ia; inbound_delay.install_in_inbound_agent(ia, "C1"); ia.InboundAgent(data, ac, wf, "C1").run()"""
    def delays(data, ac, _case):
        D = draw_delays(data.cfg, data.trucks, case, seed)
        actual = dict(zip(D["truck_id"], D["actual_arrival_min"]))
        return actual, late_dict(D), closures(case, int(data.trucks["day"].max()))
    ia_module.delays = delays
    if case not in ia_module.CASES:
        ia_module.CASES = tuple(ia_module.CASES) + (case,)
    return delays
