"""
road_closure.py  -  scenario "Road closure": a road between two delivery stations is closed for 2 hours (cases R1-R3)
=====================================================================================================================
Stand-alone: numpy and pandas only. It makes no decision; it only says WHICH road is closed and WHEN. The closure is known before the day.
What the hub does about it is an always-on operating procedure (OPERATING_PROCEDURES.txt, 5. ROAD CLOSED):
    a trailer that would drive the closed road while it is closed cannot reach the stops after it (they are CUT from that trailer);
    the parcels for a cut stop go to another trip of their freight group that does not use the closed road, still arrives by the due time and has room;
    if there is none they are left at the trailer's bay and go to the missed-parcel staging box, which sends them in the same shift on the next day.
    The truck plan (trips, doors, P, L, U, due times) does not move; the trailer still leaves at its time and serves the stops before the closed road.

Roads that can close: the roads BETWEEN stations that the plan's trips drive (a road from the hub would cut whole trips: not this scenario).
A road is closed in both directions. Weight of a road = number of the plan's trips (155 at 140k; HUB_140K_SORT, was 43) that drive it (either direction), so busy roads close more often:
    140k plan: F-G 3, L-M 3, B-O 2, E-F 2, E-G 2, and eight roads with 1   (from truck_plan.xlsx, sheet Trips; the hub checks that they still match)

The draw (seed 583, the project seed). Every number comes from numpy.random.default_rng([seed, crc32(entity)]) of its own entity, so nothing depends on the
order of drawing, the number of days run or the case:
    which days      key_d = first number of rng("day-%d")  for the plan days d = 1 .. 7
                    R1: the 1 day of days 1-6 with the smallest key;  R2: the 3 days of days 1-6 with the smallest keys;  R3: all 7 days
                    (so R1's day is one of R2's days, and R2's days are among R3's)
    each closure    j = 1 (R1) or j = 1, 2 (R2, R3) on every closed day:   u_0, u_1 = first two numbers of rng("D%02d-X%d" % (d, j))
                    road  = the road whose cumulative weight share first exceeds u_0
                    start = the hour h = floor(24 * u_1) of the plan day (h = 0 is 06:00):  from = (d - 1) * 1440 + 60 * h,  to = from + 120
    Two closures of one day may hit the same road; they are kept as drawn (a trailer is hit if it drives the road inside either window).
Days 1-6 for R1 and R2: a closure on day 7 sends its parcels to day 8, the end of the run, which would mix an end-of-run effect into the result. R3 uses day 7 on purpose.
Time: minutes from 06:00 on day 1 (as in every team file).
"""
from __future__ import annotations

import zlib
import numpy as np
import pandas as pd

DAY = 1440
SEED = 583
LENGTH_MIN = 120
PLAN_DAYS = 7
# road (stations in alphabetical order) -> trips of the plan that drive it (either direction)
# Final baseline (hub time 155, close 45): counts of the re-made plan. Version 2 (hub time 105) was
# {("E", "F"): 14, ("C", "D"): 12, ("B", "C"): 9, ("A", "B"): 8, ("B", "D"): 8, ("A", "E"): 4, ("D", "E"): 4, ("A", "F"): 2}
# HUB_140K_SORT: counts of the 140k plan (155 trips, 17 of them multi-stop; road_weights(Trips sheet)). Hub v final (39k, 43 trips) was
# {("C", "D"): 13, ("E", "F"): 13, ("B", "C"): 10, ("A", "B"): 6, ("B", "D"): 6, ("D", "E"): 5, ("A", "D"): 4, ("A", "E"): 3, ("A", "F"): 1}
ROADS = {("F", "G"): 3, ("L", "M"): 3, ("B", "O"): 2, ("E", "F"): 2, ("E", "G"): 2, ("A", "D"): 1, ("A", "N"): 1, ("C", "O"): 1,
         ("F", "M"): 1, ("J", "L"): 1, ("K", "L"): 1, ("L", "N"): 1, ("N", "O"): 1}

CASES = {
    "R0": {"name": "No closure (reference)", "days": 0, "per_day": 0, "pool": 6},
    "R1": {"name": "One short closure",      "days": 1, "per_day": 1, "pool": 6},
    "R2": {"name": "Routine closures",       "days": 3, "per_day": 2, "pool": 6},
    "R3": {"name": "Daily closures",         "days": 7, "per_day": 2, "pool": 7},
}


def _u(entity: str, seed: int, n: int = 2) -> np.ndarray:
    return np.random.default_rng([int(seed), zlib.crc32(entity.encode())]).random(n)


def closed_days(case: str, seed: int = SEED) -> list:
    """The plan days (1..7) with closures, nested across the cases."""
    c = CASES[case]
    if c["days"] <= 0:
        return []
    pool = list(range(1, c["pool"] + 1))
    key = {d: float(_u(f"day-{d}", seed, 1)[0]) for d in pool}
    return sorted(sorted(pool, key=lambda d: (key[d], d))[: c["days"]])


def draw_closures(case: str = "R1", seed: int = SEED) -> pd.DataFrame:
    """One row per closure: day, slot j, road (e.g. 'E-F'), a, b, from_min, to_min (minutes from 06:00 on day 1), from, to (clock)."""
    c = CASES[case]
    roads = list(ROADS)
    w = np.array([ROADS[r] for r in roads], dtype=float)
    cum = np.cumsum(w) / w.sum()
    rows = []
    for d in closed_days(case, seed):
        for j in range(1, c["per_day"] + 1):
            u = _u(f"D{d:02d}-X{j}", seed, 2)
            r = roads[int(np.searchsorted(cum, u[0], side="right"))]
            h = int(np.floor(24 * u[1]))
            a = (d - 1) * DAY + 60 * h
            rows.append({"day": d, "slot": j, "road": f"{r[0]}-{r[1]}", "a": r[0], "b": r[1], "from_min": float(a), "to_min": float(a + LENGTH_MIN),
                         "from": _clock(a), "to": _clock(a + LENGTH_MIN), "u_road": round(float(u[0]), 6), "u_hour": round(float(u[1]), 6)})
    return pd.DataFrame(rows, columns=["day", "slot", "road", "a", "b", "from_min", "to_min", "from", "to", "u_road", "u_hour"])


def road_closures(df: pd.DataFrame) -> list:
    """For the hub: [(station a, station b, from_min, to_min)]."""
    return [(str(r.a), str(r.b), float(r.from_min), float(r.to_min)) for r in df.itertuples(index=False)]


def road_weights(trips: pd.DataFrame) -> dict:
    """Trips of the plan per road between stations (either direction), from the Trips sheet (column stops, e.g. 'A > B > D')."""
    out = {}
    for s in trips["stops"].astype(str):
        st = [x.strip() for x in s.split(">")]
        for a, b in zip(st[:-1], st[1:]):
            k = tuple(sorted((a, b)))
            out[k] = out.get(k, 0) + 1
    return out


def _clock(m: float) -> str:
    r = (int(round(m)) + 360) % DAY
    return f"{r // 60:02d}:{r % 60:02d}"


def describe_events(df: pd.DataFrame) -> str:
    return "; ".join(f"day {int(r.day)} road {r.road} {r['from']}-{r['to']}" for _, r in df.iterrows()) or "none"


def summary(df: pd.DataFrame) -> dict:
    return {"closures": int(len(df)), "days": int(df["day"].nunique()) if len(df) else 0, "hours": round(len(df) * LENGTH_MIN / 60, 1),
            "by_road": df["road"].value_counts().to_dict() if len(df) else {}}


def summary_rows(df: pd.DataFrame) -> list:
    s = summary(df)
    return [("  road closures: closures / days with a closure / hours closed in total", f"{s['closures']} / {s['days']} / {s['hours']}"),
            ("  closures by road", " ".join(f"{k} {v}" for k, v in s["by_road"].items()) or "none"),
            ("  closures (day, road, from-to)", describe_events(df))]
