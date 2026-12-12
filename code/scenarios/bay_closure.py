"""
bay_closure.py  -  scenario "Bay closure": random closures of inbound and outbound bays
=====================================================================================
Over the simulated duration (8 days, from 06:00 on day 1 to 06:00 on day 9 = 11,520 min):
    inbound bays  are closed 12 % of the time in total   (one inbound bay closed at a time)
    outbound bays are closed  9 % of the time in total   (one outbound bay closed at a time)
    an inbound and an outbound closure never happen at the same time (OVERLAP_ALLOWED = False)
Which bay is closed is drawn with the same chance for every bay (10 inbound bays, 22 outbound bays; HUB_140K_SORT, was 4 and 6).

It makes no decisions. It only says WHEN a bay is closed. What the hub does about it is decided by its always-on operating procedures:
    inbound bay closed  : a trailer already unloading finishes; no new trailer starts there; trailers wait in the truck yard.
    outbound bay closed : an outbound trailer that is already docked finishes loading; a trailer whose dock time falls in the closure waits in the
                          truck yard and docks when the bay reopens; if the bay reopens too late to load anything before the trailer's latest
                          departure U, the trailer loads nothing (its parcels are missed and go to the staging boxes).

The draw (everything seeded, so every model and every workflow sees the SAME closures):
    1. number of events      n = max(1, round(target_minutes / MEAN_EVENT_MIN))                         (inbound 6, outbound 4)
    2. lengths               w_i ~ uniform(0.5, 1.5), scaled to whole minutes that add up EXACTLY to target_minutes (12 % / 9 % of the horizon)
    3. bay of every event    uniform over the bays of its side (independent of the others)
    4. start of every event  uniform over the horizon; redrawn if the window would overlap another closure on the same side
                             (and, with OVERLAP_ALLOWED = False, any closure on the other side)
    rng = numpy default_rng([seed, 17]); events are drawn in a fixed order (inbound first, longest first), so the result does not depend on anything else.
Time: minutes from 06:00 on day 1 (as in every team file).  Bay index 0.. (inbound 0-9 = B1-B10; outbound 0-21 = bays 1-22).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DAY = 1440
SEED = 583
DAYS = 8
HORIZON_MIN = DAYS * DAY                  # 11,520 min
SHARE_IN, SHARE_OUT = 0.12, 0.09
N_IN, N_OUT = 10, 22                      # HUB_140K_SORT (was 4, 6): inbound.BayConfig.n_bays, load_planning.PlanConfig.n_doors
MEAN_EVENT_MIN = 240.0                    # assumption: a typical closure lasts about 4 hours (events range from about 2 to 6 hours)
OVERLAP_ALLOWED = False                   # an inbound and an outbound closure never at the same time

CASES = {
    "BC1": {"name": "Random bay closures", "share_in": SHARE_IN, "share_out": SHARE_OUT},
}


def _lengths(rng, target: int) -> list[int]:
    n = max(1, int(round(target / MEAN_EVENT_MIN)))
    w = rng.uniform(0.5, 1.5, size=n)
    x = np.floor(w / w.sum() * target).astype(int)
    x[np.argmax(w)] += target - int(x.sum())          # whole minutes, adding up exactly
    return sorted((int(v) for v in x), reverse=True)


def draw_closures(case: str = "BC1", seed: int = SEED, horizon: float = HORIZON_MIN, overlap_allowed: bool = OVERLAP_ALLOWED) -> pd.DataFrame:
    """One row per closure: side ('inbound'/'outbound'), bay (0-based), bay_name, from_min, to_min, length_min, sorted by start."""
    c = CASES[case]
    rng = np.random.default_rng([int(seed), 17])
    t_in = int(round(c["share_in"] * horizon)); t_out = int(round(c["share_out"] * horizon))
    events = [("inbound", L, N_IN) for L in _lengths(rng, t_in)] + [("outbound", L, N_OUT) for L in _lengths(rng, t_out)]
    placed: list[tuple[str, int, float, float]] = []
    for side, L, nb in events:
        bay = int(rng.integers(0, nb))
        for _ in range(100000):
            s = float(round(rng.uniform(0, horizon - L), 1))
            e = s + L
            if all(not (s < pe and ps < e) for pside, _, ps, pe in placed if overlap_allowed is False or pside == side):
                placed.append((side, bay, s, e)); break
        else:
            raise RuntimeError("could not place the closures without overlap; lower the shares or the mean length")
    df = pd.DataFrame(placed, columns=["side", "bay", "from_min", "to_min"]).sort_values("from_min").reset_index(drop=True)
    df["length_min"] = df["to_min"] - df["from_min"]
    df["bay_name"] = [("B%d" % (b + 1)) if s == "inbound" else ("OB%d" % (b + 1)) for s, b in zip(df["side"], df["bay"])]
    return df


def inbound_closures(df: pd.DataFrame):
    return [(int(b), float(s), float(e)) for sd, b, s, e in zip(df["side"], df["bay"], df["from_min"], df["to_min"]) if sd == "inbound"]


def outbound_closures(df: pd.DataFrame):
    return [(int(b), float(s), float(e)) for sd, b, s, e in zip(df["side"], df["bay"], df["from_min"], df["to_min"]) if sd == "outbound"]


def _clock(m: float) -> str:
    r = (int(round(m)) + 360) % DAY
    return f"{r // 60:02d}:{r % 60:02d}"


def _day_clock(m: float) -> str:
    return f"day {(int(round(m)) + 360) // DAY + 1} {_clock(m)}"


def summary(df: pd.DataFrame, horizon: float = HORIZON_MIN) -> dict:
    out = {}
    for side in ("inbound", "outbound"):
        g = df[df["side"] == side]
        out[side] = {"events": int(len(g)), "minutes": float(g["length_min"].sum()), "share": float(g["length_min"].sum() / horizon),
                     "per_bay": {b: int((g["bay_name"] == b).sum()) for b in sorted(g["bay_name"].unique())}}
    return out


def describe_events(df: pd.DataFrame) -> str:
    return "; ".join(f"{r.bay_name} {_day_clock(r.from_min)}-{_clock(r.to_min)} ({r.length_min / 60:.1f} h)" for r in df.itertuples())
