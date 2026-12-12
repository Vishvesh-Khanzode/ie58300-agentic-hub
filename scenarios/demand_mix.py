"""
demand_mix.py  -  DEMAND VARIATION: volume spikes per destination (cases D1-D3). The plan is made once, before the week, and never changes.
=========================================================================================================================================
Stand-alone: it imports only numpy and pandas and makes no decision. It only says HOW MANY parcels of each destination come on which inbound
trailer and when. The truck plan, the doors, P, L, U and the due times never move (no re-planning). The hub's operating procedures place the
parcels (OPERATING_PROCEDURES.txt, 4. ASSIGN AT ARRIVAL): planned trip, alternate 1-2, roll, room 1,200; the rest is missed (staging box).

The three cases (button "Demand variation"):
    case  name             spike days   destinations that spike   spike factor     every other day and destination
    D1    Mild spike       1            5 of 14                   1.2 - 1.4        0.94 - 1.06 (normal day-to-day variation)
    D2    Routine spike    1            9 of 14                   1.6 - 2.0        0.94 - 1.06
    D3    Severe spike     2            all 14                    1.3 - 1.5        0.94 - 1.06   (HUB_140K_AG 2026-12-09, team: no factor above 1.5; was 2.2 - 2.6)
Basis (published, 2025-2026): normal weeks stay within about 6 % of normal (ShipStation); Black Friday about +43 % (ShipStation);
FedEx expects twice its average daily volume on peak Mondays; Cyber Monday about +158 % = x2.58 (ShipStation).

FACTOR of a day and a destination, f[d, x] (d = day 1..7, x = A..G, I..O; HUB_140K, was A..F). Every random number below comes from
numpy.random.default_rng([seed, crc32(name)]) with the name shown, seed 583 (the project seed). No number depends on the case, so the three
cases use the SAME numbers: the same spike days (D1, D2 use the first, D3 the first two), the same destinations (D1's 2 are among D2's 4),
and a destination sits at the same point of each case's range.
    spike days      order of the days 2..6 = permutation from name "SPIKE-DAYS"; the first n_days of that order spike.
                    Days 1 and 7 never spike: day 1 starts the run and day 7's parcels leave on the last trips of the run.
    destinations    on spike day d: order of A..G, I..O = permutation from name "SPIKE-DEST-Ddd"; the first n_dest of that order spike.
    spike factor    u = first number from name "SPIKE-Ddd-x";  f = lo + u * (hi - lo)
    normal factor   u = first number from name "VAR-Ddd-x";    f = 0.94 + u * 0.12         (every pair (d, x) that does not spike)

PARCELS of a 2-hour period (day d, shift s, period p) and destination x:
    N = parcels of x on the period's trailers in the inbound file;  T = round(N * f[d, x])      (applied per period: the hourly pattern stays)
    T < N  remove N - T parcels of x, from the LAST-arriving trailer of the period backwards (each gives what it has of x, until done);
           a trailer left with 0 parcels does not come.
    T > N  E[x] = T - N extra parcels. First they fill the spare room of the period's own trailers, last-arriving first, each up to 600
           (600 = the inbound trailer capacity of the inbound file; the file loads trailers full and the last one part-full), split in
           proportion to what is left of each destination (largest remainder). What is still left, E, comes on k = ceil(E / 600) NEW
           trailers, sizes as equal as possible (sizes differ by at most 1, larger ones first).
           New trailer j (1..k) arrives (j - 0.5) * 120 / k minutes after the start of its period (evenly spread in the period),
           id "Ddd-Ss-Pp-Xjj". Its parcels per destination: the extras left, split in proportion to what is left of each destination
           (largest remainder); the last new trailer takes exactly what is left, so every destination gets exactly E[x].
    Existing trailers keep their arrival time and never carry more than 600.
Time: minutes from 06:00 on day 1 (as every team file). New trailers are on time (no delay) and have no due time in the plan's file:
assign at arrival gives them the plan's formula (ready = arrival + planned hub time; due = ready + direct drive + slack).
HUB_140K: 14 destinations instead of 6; spiking destinations keep the same share: D1 2 of 6 -> 5 of 14, D2 4 of 6 -> 9 of 14,
D3 all. Factors, days, seed and the 600-parcel trailer are unchanged.
The old D1-D3 (the same loads, parcels moved between destinations) are kept in archive/demand_mix_reallocation_v1.py.
"""
from __future__ import annotations
import math
import zlib
import numpy as np
import pandas as pd

SEED = 583
TYPES = ("A", "B", "C", "D", "E", "F", "G", "I", "J", "K", "L", "M", "N", "O")   # HUB_140K (was A-F): the 14 destinations of inbound.Config.types (no H: H is the hub)
TRAILER_CAP = 600                 # parcels per inbound trailer (inbound file: K = 600)
PERIOD_MIN, SHIFT_MIN, DAY_MIN = 120, 480, 1440
SPIKE_POOL = (2, 3, 4, 5, 6)      # days that may spike
VAR_LO, VAR_HI = 0.94, 1.06       # normal day-to-day variation of a destination

CASES = {
    "D0": {"name": "No change (reference)", "spike_days": 0, "spike_dests": 0, "lo": 1.0, "hi": 1.0, "var": False},
    "D1": {"name": "Mild spike",    "spike_days": 1, "spike_dests": 5, "lo": 1.2, "hi": 1.4, "var": True},
    "D2": {"name": "Routine spike", "spike_days": 1, "spike_dests": 9, "lo": 1.6, "hi": 2.0, "var": True},
    "D3": {"name": "Severe spike",  "spike_days": 2, "spike_dests": 14, "lo": 1.3, "hi": 1.5, "var": True},   # HUB_140K_AG 2026-12-09 (was 2.2 - 2.6)
}


# ----------------------------------------------------------------------------------------------
# 1. THE FACTORS
# ----------------------------------------------------------------------------------------------
def _rng(name: str, seed: int) -> np.random.Generator:
    return np.random.default_rng([seed, zlib.crc32(name.encode())])


def spike_day_order(seed: int = SEED) -> list:
    return [SPIKE_POOL[i] for i in _rng("SPIKE-DAYS", seed).permutation(len(SPIKE_POOL))]


def spike_dest_order(day: int, seed: int = SEED) -> list:
    return [TYPES[i] for i in _rng(f"SPIKE-DEST-D{day:02d}", seed).permutation(len(TYPES))]


def factors(days, case: str = "D1", seed: int = SEED) -> pd.DataFrame:
    """One row per day and destination: factor, spike (True/False), u (the random number used)."""
    v = CASES[case]
    sdays = spike_day_order(seed)[: v["spike_days"]]
    rows = []
    for d in days:
        sdest = spike_dest_order(d, seed)[: v["spike_dests"]] if d in sdays else []
        for x in TYPES:
            if x in sdest:
                u = float(_rng(f"SPIKE-D{d:02d}-{x}", seed).random())
                f = v["lo"] + u * (v["hi"] - v["lo"]); spike = True
            elif v["var"]:
                u = float(_rng(f"VAR-D{d:02d}-{x}", seed).random())
                f = VAR_LO + u * (VAR_HI - VAR_LO); spike = False
            else:
                u, f, spike = 0.0, 1.0, False
            rows.append({"day": int(d), "destination": x, "spike": spike, "u": round(u, 6), "factor": round(f, 6)})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
# 2. THE TRAILERS
# ----------------------------------------------------------------------------------------------
def _split_like(total: int, weights) -> np.ndarray:
    """total split in proportion to weights (largest remainder, ties by position)."""
    w = np.asarray(weights, dtype=float)
    if total <= 0 or w.sum() <= 0:
        return np.zeros(len(w), dtype=int)
    x = total * w / w.sum()
    out = np.floor(x + 1e-9).astype(int)
    for i in sorted(range(len(w)), key=lambda i: (-(x[i] - out[i]), i))[: total - int(out.sum())]:
        out[i] += 1
    return out


def _clock(min_from_start: float) -> str:
    m = int(round(360 + min_from_start)) % DAY_MIN
    return f"{m // 60:02d}:{m % 60:02d}"


def draw_changes(trucks: pd.DataFrame, case: str = "D1", seed: int = SEED):
    """trucks = the inbound trailers as scenarios.apply_case passes them (truck_id, day, shift, period, arrival_min_in_shift, type_A..F, ...).
    Returns (periods, changes):
      periods = one row per 2-hour period: parcels per destination before / after, trailers removed / added;
      changes = one row per trailer that differs from the file: status 'changed' / 'removed' / 'new', the counts before and after, and,
                for a new trailer, its day, shift, period and arrival. The factors are in changes.attrs['factors']."""
    if case not in CASES:
        raise ValueError(f"unknown demand case {case!r}")
    t = trucks.sort_values(["day", "shift", "period", "arrival_min_in_shift", "truck_id"], kind="stable").reset_index(drop=True)
    F = factors(sorted(t["day"].unique()), case, seed)
    fmap = {(r.day, r.destination): r.factor for r in F.itertuples(index=False)}
    prow, crow = [], []
    for (d, s, p), g in t.groupby(["day", "shift", "period"], sort=True):
        cnt = g[["type_" + x for x in TYPES]].to_numpy(dtype=int).copy()           # rows = trailers in arrival order
        before = cnt.sum(axis=0)
        target = np.array([int(round(before[i] * fmap[(int(d), x)])) for i, x in enumerate(TYPES)])
        # fewer parcels: remove from the last-arriving trailer backwards
        for i in range(len(TYPES)):
            r = before[i] - target[i]
            for j in range(len(cnt) - 1, -1, -1):
                if r <= 0:
                    break
                take = min(r, cnt[j, i]); cnt[j, i] -= take; r -= take
        # more parcels: first the spare room of the period's trailers (last-arriving first, up to 600), then new trailers spread in the period
        extra = np.clip(target - before, 0, None)
        left = extra.copy()
        for j in range(len(cnt) - 1, -1, -1):
            room = TRAILER_CAP - int(cnt[j].sum())
            if room <= 0 or left.sum() <= 0:
                continue
            part = left.copy() if left.sum() <= room else _split_like(room, left)
            cnt[j] += part; left = left - part
        filled = extra - left
        on_new = left.copy()
        E = int(on_new.sum())
        k = math.ceil(E / TRAILER_CAP) if E > 0 else 0
        sizes = [E // k + (1 if j < E % k else 0) for j in range(k)] if k else []
        ids = g["truck_id"].tolist()
        for j, tid in enumerate(ids):
            old = g.iloc[j][["type_" + x for x in TYPES]].to_numpy(dtype=int)
            if (cnt[j] != old).any():
                crow.append({"truck_id": tid, "status": "removed" if cnt[j].sum() == 0 else "changed", "day": int(d), "shift": int(s), "period": int(p),
                             "arrival_min_in_shift": float(g.iloc[j]["arrival_min_in_shift"]),
                             **{"before_" + x: int(old[i]) for i, x in enumerate(TYPES)}, **{"after_" + x: int(cnt[j, i]) for i, x in enumerate(TYPES)}})
        for j, size in enumerate(sizes):
            part = left.copy() if j == k - 1 else _split_like(size, left)
            left = left - part
            arr = (p - 1) * PERIOD_MIN + (j + 0.5) * PERIOD_MIN / k
            crow.append({"truck_id": f"D{int(d):02d}-S{int(s)}-P{int(p)}-X{j + 1:02d}", "status": "new", "day": int(d), "shift": int(s), "period": int(p),
                         "arrival_min_in_shift": round(float(arr), 1),
                         **{"before_" + x: 0 for x in TYPES}, **{"after_" + x: int(part[i]) for i, x in enumerate(TYPES)}})
        after = cnt.sum(axis=0) + on_new
        prow.append({"period_id": f"D{int(d):02d}-S{int(s)}-P{int(p)}", "day": int(d), "shift": int(s), "period": int(p),
                     "trailers_before": len(g), "trailers_removed": int((cnt.sum(axis=1) == 0).sum()), "trailers_added": k,
                     "extra_on_existing": int(filled.sum()), "extra_on_new": E,
                     "parcels_before": int(before.sum()), "parcels_after": int(after.sum()),
                     **{"before_" + x: int(before[i]) for i, x in enumerate(TYPES)}, **{"after_" + x: int(after[i]) for i, x in enumerate(TYPES)},
                     **{"target_" + x: int(target[i]) for i, x in enumerate(TYPES)}})
    periods = pd.DataFrame(prow)
    cols = ["truck_id", "status", "day", "shift", "period", "arrival_min_in_shift"] + ["before_" + x for x in TYPES] + ["after_" + x for x in TYPES]
    changes = pd.DataFrame(crow, columns=cols)
    changes.attrs["factors"] = F
    changes.attrs["case"] = case
    return periods, changes


def mix_text(changes: pd.DataFrame) -> dict:
    """{truck_id: 'new trailer: A 120 · B 80'} or {'A +12 · D -30'} for the trailers that differ from the file (shown on the dashboards)."""
    out = {}
    for r in changes.itertuples(index=False):
        if r.status == "new":
            out[r.truck_id] = "new trailer: " + " · ".join(f"{x} {getattr(r, 'after_' + x)}" for x in TYPES if getattr(r, "after_" + x) > 0)
        else:
            out[r.truck_id] = " · ".join(f"{x} {getattr(r, 'after_' + x) - getattr(r, 'before_' + x):+d}" for x in TYPES
                                         if getattr(r, "after_" + x) != getattr(r, "before_" + x))
    return out


# ----------------------------------------------------------------------------------------------
# 3. ADAPTER: the trailers as they come
# ----------------------------------------------------------------------------------------------
def apply_to_trucks(trucks: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    """Returns the trailers as they come: changed counts, removed trailers left out, new trailers added (on time). Sorted by day, shift,
    arrival. parcels_on_truck, load_pct and types_carried follow the counts."""
    t = trucks.copy()
    if len(changes):
        c = changes.set_index("truck_id")
        old = changes[changes["status"] != "new"]
        if len(old):
            o = old.set_index("truck_id")
            m = t["truck_id"].isin(o.index)
            for x in TYPES:
                t.loc[m, "type_" + x] = t.loc[m, "truck_id"].map(o["after_" + x]).astype(int)
            t = t[~t["truck_id"].isin(o.index[o["status"] == "removed"])]
        new = changes[changes["status"] == "new"]
        if len(new):
            n = pd.DataFrame({"day": new["day"], "shift": new["shift"], "period": new["period"], "truck_id": new["truck_id"],
                              "arrival_min_in_shift": new["arrival_min_in_shift"]})
            for x in TYPES:
                n["type_" + x] = new["after_" + x].to_numpy()
            if "scheduled_arrival_in_shift" in t:
                n["scheduled_arrival_in_shift"] = n["arrival_min_in_shift"]
            if "late_min" in t:
                n["late_min"] = 0.0
            n["arrival_clock"] = [_clock((d - 1) * DAY_MIN + (s - 1) * SHIFT_MIN + a) for d, s, a in zip(n["day"], n["shift"], n["arrival_min_in_shift"])]
            n["zero_prob_types"] = "-"
            t = pd.concat([t, n[[c for c in n.columns]]], ignore_index=True)
    tc = ["type_" + x for x in TYPES]
    t[tc] = t[tc].astype(int)
    t["parcels_on_truck"] = t[tc].sum(axis=1).astype(int)
    if "load_pct" in t:
        t["load_pct"] = (100 * t["parcels_on_truck"] / TRAILER_CAP).round(1)
    if "types_carried" in t:
        t["types_carried"] = [" ".join(x for x in TYPES if r["type_" + x] > 0) for _, r in t.iterrows()]
    return t.sort_values(["day", "shift", "arrival_min_in_shift", "truck_id"], kind="stable").reset_index(drop=True)


# ----------------------------------------------------------------------------------------------
# 4. NUMBERS FOR THE SUMMARY
# ----------------------------------------------------------------------------------------------
def summary(periods: pd.DataFrame, changes: pd.DataFrame, trucks_before: pd.DataFrame = None, trucks_after: pd.DataFrame = None) -> dict:
    F = changes.attrs.get("factors")
    sp = F[F["spike"]] if F is not None else pd.DataFrame(columns=["day", "destination", "factor"])
    by_day = periods.groupby("day")[["parcels_before", "parcels_after"]].sum()
    s = {"spike_days": ", ".join(str(d) for d in sorted(sp["day"].unique())) or "none",
         "spike_dests": "; ".join(f"day {d}: " + " ".join(f"{r.destination} x{r.factor:.2f}" for r in g.itertuples(index=False)) for d, g in sp.groupby("day")) or "none",
         "parcels_before": int(periods["parcels_before"].sum()), "parcels_after": int(periods["parcels_after"].sum()),
         "trailers_added": int((changes["status"] == "new").sum()), "trailers_removed": int((changes["status"] == "removed").sum()),
         "trailers_changed": int((changes["status"] == "changed").sum()),
         "extra_on_existing": int(periods["extra_on_existing"].sum()), "extra_on_new": int(periods["extra_on_new"].sum()),
         "by_day": " ".join(f"d{d} {r.parcels_after:,} ({r.parcels_after / r.parcels_before - 1:+.1%})" for d, r in by_day.iterrows())}
    s["change_pct"] = round(100 * (s["parcels_after"] / s["parcels_before"] - 1), 2) if s["parcels_before"] else 0.0
    if trucks_after is not None:
        tc = ["type_" + x for x in TYPES]
        tgt = periods[["target_" + x for x in TYPES]].to_numpy().sum()
        s["checks_ok"] = bool((trucks_after[tc].to_numpy() >= 0).all() and (trucks_after["parcels_on_truck"] <= TRAILER_CAP).all()
                              and (trucks_after["parcels_on_truck"] > 0).all() and int(trucks_after[tc].to_numpy().sum()) == int(tgt)
                              and (trucks_after["arrival_min_in_shift"] >= (trucks_after["period"] - 1) * PERIOD_MIN - 1e-9).all())
    return s


def summary_rows(periods: pd.DataFrame, changes: pd.DataFrame, trucks_before=None, trucks_after=None) -> list:
    """Rows for the SCENARIO block of the Summary sheet (item, value)."""
    s = summary(periods, changes, trucks_before, trucks_after)
    rows = [("  spike day(s)", s["spike_days"]),
            ("  destinations that spike, with their factor", s["spike_dests"]),
            ("  inbound parcels in the run: file / this case (change, %)", f"{s['parcels_before']:,} / {s['parcels_after']:,} ({s['change_pct']:+})"),
            ("  inbound parcels per day (change against the file)", s["by_day"]),
            ("  inbound trailers added / removed / with changed counts", f"{s['trailers_added']} / {s['trailers_removed']} / {s['trailers_changed']}"),
            ("  extra parcels in spare room of the file's trailers / on new trailers", f"{s['extra_on_existing']:,} / {s['extra_on_new']:,}"),
            ("  the plan is not changed (trips, doors, P, L, U, due times)", True)]
    if "checks_ok" in s:
        rows.append(("  every period has its target parcels; no trailer above 600 or empty; new trailers inside their period", s["checks_ok"]))
    return rows
