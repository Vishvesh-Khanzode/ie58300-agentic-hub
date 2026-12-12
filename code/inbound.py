"""
inbound.py  -  INBOUND function of the hub: where the trailers come from and how they are unloaded
==================================================================================================
Everything about the inbound side is in this one file, in this order:

  1. ARRIVALS      the inbound model (demand, parcel types, trailers, arrival times). Running this file on its own
                   writes inputs/inbound_assignment.xlsx, the file the other functions are built on.
                       python inbound.py --days 30 --seed 42 --out inputs
  2. INBOUND BAYS  trailers wait in one yard queue and are unloaded at the 10 inbound bays (2 arms x 5; HUB_140K, was 4), first come,
                   first served, at a fixed speed U parcels/min.  Settings: BayConfig.
  3. FILES         reading inbound_assignment.xlsx and checking it lines up with the truck plan.
  4. RUN           run_inbound_bays(): bay simulation, Excel and charts.

Time convention (all files): minutes from 06:00 on day 1.
Settings live at the top of each section (Config for the arrivals, BayConfig for the bays).
Needs: numpy, pandas, matplotlib, openpyxl.
"""
from __future__ import annotations

from paths import DATA
import argparse
import sys
import math
import json
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
HEAD_FONT = Font(bold=True, color="FFFFFF")
GREY = Font(color="9AA0A6")



# ----------------------------------------------------------------------------------------------
# 1. ARRIVALS (the inbound model)
# ----------------------------------------------------------------------------------------------
@dataclass
class Config:
    seed: int = 42                      # change it to get a different 30 days
    n_days: int = 30
    shifts_per_day: int = 3
    periods_per_shift: int = 4
    period_minutes: int = 120           # G1: 2-hour periods
    first_shift_start_hour: int = 6     # shift 1 starts 06:00, shift 2 14:00, shift 3 22:00
    capacity_k: int = 600               # K: parcels per inbound trailer
    min_trucks: int = 10                # HUB_140K (was 5): T_i is kept between these two values (means 9,590-13,870 per period, K = 600)
    max_trucks: int = 30                # HUB_140K (was 7)
    types: tuple = ("A", "B", "C", "D", "E", "F", "G", "I", "J", "K", "L", "M", "N", "O")   # HUB_140K: 14 destinations (was 6, A-F); no "H": H is the hub on the map

    # Mean demand per period, parcels. Rows = shift 1..3, columns = period 1..4.
    # HUB_140K: every value x 3.553 (39,400 -> 140,000 parcels a day, about 1 million a week), same daily shape.
    # Was [3200, 3600, 3900, 3500], [3000, 3400, 3800, 3300], [2700, 2900, 3200, 2900].
    mean_demand: list = field(default_factory=lambda: [
        [11370, 12790, 13870, 12440],   # shift 1
        [10660, 12080, 13500, 11730],   # shift 2
        [9590, 10300, 11370, 10300],    # shift 3
    ])
    demand_cv: float = 0.10             # day-to-day spread of d_i (std / mean)

    # Chance that a type's probability is set to ZERO on a given truck, one value per
    # type A..F (smaller flows are zeroed more often). The zero is drawn separately for
    # every truck, so it differs from truck to truck.
    # HUB_140K: A-F unchanged; G, I-M repeat the A-F values, N 0.20, O 0.30.
    p_zero: list = field(default_factory=lambda: [0.10, 0.15, 0.20, 0.30, 0.40, 0.45,
                                                  0.10, 0.15, 0.20, 0.30, 0.40, 0.45, 0.20, 0.30])
    min_types_per_truck: int = 3        # at least this many types keep a non-zero probability
    min_part_full: int = 60             # the part-full truck holds at least this many parcels

    # Probability of each parcel type in each of the 12 periods of the day.
    # Rows = period_of_day 1..12, columns = types A..F. A 0 means that type does not occur in
    # that period. These are the same numbers as the table on the Inputs sheet of the workbook.
    # (If a row does not add up to 1 the script scales it so that it does.)
    # HUB_140K: 14 columns A-G, I-O (no H: H is the hub). A-F keep the version-2 pattern; G, I, J, K, L, M follow the A-F pattern
    # 12 hours later (the same column, rolled by 6 periods), N follows A's pattern rolled by 3 periods, O follows B's rolled by 9.
    # Each row is then scaled to add to 1, so every destination gets about 1/14 of the day (5.6-8.4%).
    # Zeros (a type absent in a period) carry over with the pattern. Version-2 table: see archive or hub v final.
    type_prob: list = field(default_factory=lambda: [
        #  A       B       C       D       E       F       G       I       J       K       L       M       N       O
        [0.1216, 0.0811, 0.0730, 0.0567, 0.0405, 0.0324, 0.0754, 0.0848, 0.0848, 0.0848, 0.0754, 0.0000, 0.1025, 0.0869],
        [0.1438, 0.1027, 0.0924, 0.0719, 0.0565, 0.0000, 0.0844, 0.0000, 0.1014, 0.1014, 0.0901, 0.0901, 0.0000, 0.0654],
        [0.1076, 0.0860, 0.0774, 0.0645, 0.0516, 0.0430, 0.0602, 0.0688, 0.0774, 0.0817, 0.0731, 0.0688, 0.0774, 0.0621],
        [0.1060, 0.0964, 0.0867, 0.0771, 0.0000, 0.0530, 0.0000, 0.0898, 0.0000, 0.1197, 0.1078, 0.1018, 0.0780, 0.0838],
        [0.0000, 0.1041, 0.0937, 0.0885, 0.0677, 0.0625, 0.0500, 0.0583, 0.0708, 0.0833, 0.0792, 0.0750, 0.0753, 0.0916],
        [0.0769, 0.0769, 0.0769, 0.0727, 0.0641, 0.0598, 0.0000, 0.0617, 0.0807, 0.0997, 0.0950, 0.0902, 0.0598, 0.0855],
        [0.0834, 0.0939, 0.0939, 0.0939, 0.0834, 0.0000, 0.1345, 0.0897, 0.0807, 0.0628, 0.0448, 0.0359, 0.0000, 0.1031],
        [0.0762, 0.0000, 0.0915, 0.0915, 0.0813, 0.0813, 0.1298, 0.0927, 0.0835, 0.0649, 0.0510, 0.0000, 0.0506, 0.1055],
        [0.0642, 0.0734, 0.0826, 0.0872, 0.0780, 0.0734, 0.1147, 0.0917, 0.0826, 0.0688, 0.0550, 0.0459, 0.0000, 0.0826],
        [0.0000, 0.0854, 0.0000, 0.1139, 0.1025, 0.0968, 0.1008, 0.0916, 0.0825, 0.0733, 0.0000, 0.0504, 0.1196, 0.0834],
        [0.0520, 0.0607, 0.0737, 0.0867, 0.0823, 0.0780, 0.0000, 0.1083, 0.0975, 0.0921, 0.0704, 0.0650, 0.1333, 0.0000],
        [0.0000, 0.0599, 0.0784, 0.0968, 0.0922, 0.0876, 0.0747, 0.0747, 0.0747, 0.0705, 0.0622, 0.0581, 0.1037, 0.0664],
    ])

    # Optional extra way to set zeros: list types here instead of typing 0 in type_prob.
    # Key = period of the day 1..12, value = list of types, e.g. {2: ["F"], 10: ["A", "C"]}.
    # Leave it empty ({}) when the zeros are already in type_prob above.
    zero_in_period: dict = field(default_factory=dict)

    def effective_prob(self) -> np.ndarray:
        """Probability table actually used: zeros applied, every period scaled to add to 1.
        Rows = period of day 1..12, columns = types."""
        p = np.array(self.type_prob, dtype=float)
        for period, zero_types in self.zero_in_period.items():
            for t in zero_types:
                p[period - 1, self.types.index(t)] = 0.0
        return p / p.sum(axis=1, keepdims=True)

    @property
    def periods_per_day(self) -> int:
        return self.shifts_per_day * self.periods_per_shift

    @property
    def shift_minutes(self) -> int:
        return self.periods_per_shift * self.period_minutes

    @property
    def demand_range(self) -> tuple:
        """Smallest and largest demand that still gives min_trucks..max_trucks trailers."""
        return (self.min_trucks - 1) * self.capacity_k + 1, self.max_trucks * self.capacity_k

    def validate(self) -> None:
        lo, hi = self.demand_range
        assert all(lo <= m <= hi for r in self.mean_demand for m in r), \
            f"mean demand must lie in {lo}..{hi} so that T is {self.min_trucks} to {self.max_trucks}"
        assert len(self.p_zero) == len(self.types)
        assert 1 <= self.min_types_per_truck <= len(self.types)
        assert len(self.mean_demand) == self.shifts_per_day
        assert all(len(r) == self.periods_per_shift for r in self.mean_demand)
        assert len(self.type_prob) == self.periods_per_day
        for i, row in enumerate(self.type_prob, 1):
            assert len(row) == len(self.types), f"period {i}: need {len(self.types)} probabilities"
            assert min(row) >= 0, f"period {i}: negative probability"
        for period, zero_types in self.zero_in_period.items():
            assert 1 <= period <= self.periods_per_day, f"zero_in_period: period {period} is not 1..{self.periods_per_day}"
            assert all(t in self.types for t in zero_types), f"zero_in_period: unknown type in {zero_types}"
        assert (self.effective_prob().sum(axis=1) > 0).all(), "a period has every type set to zero"


def day_clock(minutes_from_midnight: float) -> str:
    """Minutes from the start of a calendar day -> 'HH:MM' (wraps past midnight)."""
    m = int(round(minutes_from_midnight)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def draw_demand(cfg: Config, rng: np.random.Generator, mean: float) -> int:
    """Demand d: normal around the mean, redrawn until T = ceil(d / K) is in min_trucks..max_trucks
    and the part-full truck holds at least min_part_full parcels."""
    lo, hi = cfg.demand_range
    for _ in range(1000):
        d = int(round(rng.normal(mean, cfg.demand_cv * mean)))
        remainder = d - cfg.capacity_k * (math.ceil(d / cfg.capacity_k) - 1)
        if lo <= d <= hi and remainder >= cfg.min_part_full:
            return d
    return int(min(max(mean, lo), hi))


def load_trucks(cfg: Config, rng: np.random.Generator, period_prob: np.ndarray, loads: list):
    """Fill every truck of one period. Returns (parcels per type, probability used) for each truck.

    For each truck:
      1. start from the types that have a non-zero probability in this period, then draw which
         of them also get probability ZERO on this truck (chance p_zero per type; at least
         min_types_per_truck types stay, or all of them if the period has fewer),
      2. give the remaining types their period probability, scaled up so the truck's
         probabilities add to 1 (types that are zeroed often are scaled up a little more, so
         their overall share in the period stays close to the input probability),
      3. draw the truck's parcels with these probabilities: multinomial(load, truck probability).
    """
    n_types = len(cfg.types)
    p_zero = np.array(cfg.p_zero)
    result = []
    active = period_prob > 0
    need = min(cfg.min_types_per_truck, int(active.sum()))
    for load in loads:
        allowed = (rng.random(n_types) >= p_zero) & active
        while allowed.sum() < need:
            allowed[rng.choice(np.where(active & ~allowed)[0])] = True
        w = np.where(allowed, period_prob / (1.0 - p_zero), 0.0)
        q = w / w.sum()                                  # truck probabilities, zeros stay zero
        result.append((rng.multinomial(load, q), q))
    return result


def simulate_period(cfg: Config, rng: np.random.Generator, day: int, shift: int, period: int):
    """One 2-hour period. Returns (period_row, list_of_truck_rows)."""
    period_of_day = (shift - 1) * cfg.periods_per_shift + period
    probs = cfg.effective_prob()[period_of_day - 1]
    mean = cfg.mean_demand[shift - 1][period - 1]

    # (1) demand d_i: normal around the mean, kept inside the range that gives 5..7 trailers
    d = draw_demand(cfg, rng, mean)

    # (2) the period's probability of each type is `probs` (input table)

    # (3) trailers needed: T_i = ceil(d_i / K)
    n_trucks = math.ceil(d / cfg.capacity_k) if d > 0 else 0

    # (4) mixed trucks, some types at probability zero on each truck. n_trucks - 1 trucks are full
    #     (K parcels); one truck holds the remainder and sits at a random position in the arrival order.
    loads = [cfg.capacity_k] * n_trucks
    loads[int(rng.integers(n_trucks))] = d - cfg.capacity_k * (n_trucks - 1)
    truck_loads = load_trucks(cfg, rng, probs, loads)

    # (5) random scheduled arrival inside the period (minutes from period start), sorted
    offsets = np.sort(rng.uniform(0, cfg.period_minutes, size=n_trucks))

    period_start_in_day = (cfg.first_shift_start_hour * 60
                           + (shift - 1) * cfg.shift_minutes
                           + (period - 1) * cfg.period_minutes)   # minutes from midnight of the day
    period_start_in_shift = (period - 1) * cfg.period_minutes

    trucks = []
    prev_arrival = None
    for k, ((cnt, q), off) in enumerate(zip(truck_loads, offsets), start=1):
        arrival_abs = period_start_in_day + off
        row = {
            "day": day, "shift": shift, "period": period, "period_of_day": period_of_day,
            "truck_id": f"D{day:02d}-S{shift}-P{period}-T{k:02d}",
            "truck_no_in_period": k,
            "arrival_clock": day_clock(arrival_abs),
            "arrival_min_in_period": round(off, 1),
            "arrival_min_in_shift": round(period_start_in_shift + off, 1),
            "gap_to_previous_truck_min": None if prev_arrival is None else round(off - prev_arrival, 1),
            "parcels_on_truck": int(cnt.sum()),
            "load_pct": round(100 * cnt.sum() / cfg.capacity_k, 1),
            "n_types": int((cnt > 0).sum()),
            "types_carried": " ".join(t for t, c in zip(cfg.types, cnt) if c > 0),
            "zero_prob_types": " ".join(t for t, x in zip(cfg.types, q) if x == 0) or "-",
        }
        for t, c in zip(cfg.types, cnt):
            row[f"type_{t}"] = int(c)
        for t, x in zip(cfg.types, q):
            row[f"tprob_{t}"] = round(float(x), 4)
        trucks.append(row)
        prev_arrival = off

    full = sum(1 for r in trucks if r["parcels_on_truck"] == cfg.capacity_k)
    part_full = min((r["parcels_on_truck"] for r in trucks), default=0)   # the remainder truck (= K if d is a multiple of K)
    prow = {
        "day": day, "shift": shift, "period": period, "period_of_day": period_of_day,
        "demand_d": d, "capacity_K": cfg.capacity_k,
        "d_over_K": round(d / cfg.capacity_k, 2),
        "trucks_T": n_trucks, "full_trucks": full,
        "part_full_truck_parcels": part_full,
        "part_full_truck_load_pct": round(100 * part_full / cfg.capacity_k, 1),
    }
    prow["zero_types_in_period"] = " ".join(t for t, p in zip(cfg.types, probs) if p == 0) or "-"
    for t, p in zip(cfg.types, probs):
        prow[f"prob_{t}"] = round(float(p), 4)
    for t in cfg.types:                                  # parcels of each type = sum over the trucks
        prow[f"parcels_{t}"] = int(sum(r[f"type_{t}"] for r in trucks))
    return prow, trucks


def run_model(cfg: Config):
    cfg.validate()
    rng = np.random.default_rng(cfg.seed)
    period_rows, truck_rows = [], []
    for day in range(1, cfg.n_days + 1):
        for shift in range(1, cfg.shifts_per_day + 1):
            for period in range(1, cfg.periods_per_shift + 1):
                prow, trucks = simulate_period(cfg, rng, day, shift, period)
                period_rows.append(prow)
                truck_rows.extend(trucks)
    return pd.DataFrame(period_rows), pd.DataFrame(truck_rows)


def build_arrival_tables(cfg: Config, periods: pd.DataFrame, trucks: pd.DataFrame) -> dict:
    tcols = [f"type_{t}" for t in cfg.types]
    pcols = [f"parcels_{t}" for t in cfg.types]

    # Assignment, long form: one row per truck and type (only types on the truck)
    long = trucks.melt(
        id_vars=["truck_id", "day", "shift", "period", "arrival_clock"],
        value_vars=tcols, var_name="type", value_name="parcels")
    long["type"] = long["type"].str.replace("type_", "", regex=False)
    long = long[long["parcels"] > 0].sort_values(["truck_id", "type"]).reset_index(drop=True)

    # Arrival schedule
    schedule = trucks[["day", "shift", "period", "truck_no_in_period", "truck_id", "arrival_clock",
                       "arrival_min_in_period", "arrival_min_in_shift", "gap_to_previous_truck_min",
                       "parcels_on_truck"]]

    # Daily summary
    daily = periods.groupby("day").agg(
        demand_total=("demand_d", "sum"), trucks_total=("trucks_T", "sum"),
        part_full_trucks=("part_full_truck_parcels", lambda s: int(((s > 0) & (s < cfg.capacity_k)).sum())),
        **{f"parcels_{t}": (f"parcels_{t}", "sum") for t in cfg.types}).reset_index()
    daily["avg_load_pct"] = (100 * daily["demand_total"] / (daily["trucks_total"] * cfg.capacity_k)).round(1)

    # Average by period of the day (the 12 periods that repeat every day)
    g = periods.groupby(["shift", "period", "period_of_day"])
    by_period = g.agg(
        demand_mean=("demand_d", "mean"), demand_min=("demand_d", "min"), demand_max=("demand_d", "max"),
        trucks_mean=("trucks_T", "mean"), trucks_min=("trucks_T", "min"), trucks_max=("trucks_T", "max"),
        **{f"parcels_{t}": (f"parcels_{t}", "sum") for t in cfg.types}).reset_index()
    tot = by_period[pcols].sum(axis=1)
    for t in cfg.types:
        by_period[f"input_prob_{t}"] = [round(float(cfg.effective_prob()[i - 1][cfg.types.index(t)]), 4) for i in by_period["period_of_day"]]
        by_period[f"realised_share_{t}"] = (by_period[f"parcels_{t}"] / tot).round(4)
    by_period = by_period.drop(columns=pcols)
    by_period[["demand_mean", "trucks_mean"]] = by_period[["demand_mean", "trucks_mean"]].round(1)

    # Truck-level zeros: input chance against what happened, counted only in periods where the type
    # is not already set to zero for the whole period
    tr = trucks.merge(periods[["day", "shift", "period"] + [f"prob_{t}" for t in cfg.types]], on=["day", "shift", "period"])
    active = {t: tr[f"prob_{t}"] > 0 for t in cfg.types}
    zero = pd.DataFrame({
        "type": list(cfg.types),
        "input_chance_zero_prob": cfg.p_zero,
        "trucks_in_periods_where_type_is_active": [int(active[t].sum()) for t in cfg.types],
        "trucks_with_zero_prob": [int(((tr[f"tprob_{t}"] == 0) & active[t]).sum()) for t in cfg.types],
    })
    zero["share_of_trucks_with_zero_prob"] = (zero["trucks_with_zero_prob"] / zero["trucks_in_periods_where_type_is_active"]).round(3)
    zero["avg_parcels_when_not_zero"] = [round(float(tr.loc[tr[f"tprob_{t}"] > 0, f"type_{t}"].mean()), 1) for t in cfg.types]
    types_per_truck = trucks["n_types"].value_counts().sort_index().rename_axis("types_carried").reset_index(name="trucks")
    types_per_truck["share_of_trucks"] = (types_per_truck["trucks"] / len(trucks)).round(3)
    truck_probs = trucks[["truck_id"] + [f"tprob_{t}" for t in cfg.types]].rename(columns={f"tprob_{t}": f"P({t})" for t in cfg.types})

    # Checks
    zero_ok = all(bool((trucks.loc[trucks[f"tprob_{t}"] == 0, f"type_{t}"] == 0).all()) for t in cfg.types)
    prob_ok = bool(np.allclose(trucks[[f"tprob_{t}" for t in cfg.types]].sum(axis=1), 1.0, atol=1e-3))
    on_trucks = trucks.groupby(["day", "shift", "period"])["parcels_on_truck"].sum().reset_index(name="on_trucks")
    chk = periods.merge(on_trucks, on=["day", "shift", "period"], how="left").fillna({"on_trucks": 0})
    checks = pd.DataFrame([
        ("Parcels on trucks = demand, every period", bool((chk["on_trucks"] == chk["demand_d"]).all())),
        ("Parcel types add up to demand, every period", bool((periods[pcols].sum(axis=1) == periods["demand_d"]).all())),
        ("No truck above capacity K", bool((trucks["parcels_on_truck"] <= cfg.capacity_k).all())),
        ("Trucks per period = ceil(d / K)", bool((periods["trucks_T"] == np.ceil(periods["demand_d"] / cfg.capacity_k)).all())),
        ("All arrivals inside their 2-hour period", bool(trucks["arrival_min_in_period"].between(0, cfg.period_minutes).all())),
        ("At most one part-full truck per period", bool((periods["trucks_T"] - periods["full_trucks"] <= 1).all())),
        (f"Trailers per period between {cfg.min_trucks} and {cfg.max_trucks}", bool(periods["trucks_T"].between(cfg.min_trucks, cfg.max_trucks).all())),
        ("A type with probability zero on a truck has 0 parcels on that truck", zero_ok),
        ("Truck probabilities add up to 1", prob_ok),
        ("A type set to zero for a period has 0 parcels in that period", bool(all((periods.loc[periods[f"prob_{t}"] == 0, f"parcels_{t}"] == 0).all() for t in cfg.types))),
        (f"Every truck has at least {cfg.min_types_per_truck} types with non-zero probability", bool(((trucks[[f"tprob_{t}" for t in cfg.types]] > 0).sum(axis=1) >= cfg.min_types_per_truck).all())),
    ], columns=["check", "passed"])
    return dict(long=long, schedule=schedule, daily=daily, by_period=by_period, checks=checks,
                zero=zero, types_per_truck=types_per_truck, truck_probs=truck_probs)


def arrival_style_sheet(ws, freeze="A2", widths=None):
    for c in ws[1]:
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = freeze
    if ws.max_row > 1 and ws.max_column > 0:
        ws.auto_filter.ref = ws.dimensions
    for i, col in enumerate(ws.columns, 1):
        width = max(len(str(c.value)) if c.value is not None else 0 for c in list(col)[:200]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 9), 28)
    ws.row_dimensions[1].height = 32


def write_arrival_excel(cfg: Config, periods, trucks, tables, path: Path):
    tcols = [f"type_{t}" for t in cfg.types]
    pcols = [f"parcels_{t}" for t in cfg.types]
    probcols = [f"prob_{t}" for t in cfg.types]

    readme = pd.DataFrame({"Sheet": [
        "Inputs", "Truck_Assignment", "Parcel_Assignment", "Arrival_Schedule", "Period_Summary",
        "Daily_Summary", "Average_by_Period", "Truck_Probabilities", "Zero_Probability", "Checks"],
        "What it shows": [
        "All input values used in this run: K, periods, demand means, and the probability of each parcel type by period after the zeros you set (grey).",
        "One row per trailer: arrival time, parcels on the truck, load %, which types have probability zero on it, and how many parcels of each type A to F it carries (grey 0 = no parcels of that type).",
        "The same assignment in long form: one row per truck and parcel type (types with zero parcels left out).",
        "One row per trailer: scheduled arrival (clock time, minutes into the period and shift) and the gap to the previous trailer.",
        "One row per day and period: demand d, trailers T, full and part-full trucks, types set to zero for the period, probabilities used and the realised parcel count per type.",
        "One row per day: total demand, trailers, parcels per type, average truck load.",
        "The 12 periods of the day averaged over all days: demand and trailer range, input probability against realised share.",
        "The probability of each parcel type used for each truck (the period probabilities with zeros set and the rest scaled to add to 1).",
        "How often each parcel type got probability zero on a truck, counted in periods where the type is not already zero for the whole period (input chance against result), and how many types a truck carries.",
        "Self-checks. All should read TRUE."]})

    inputs = pd.DataFrame({"Parameter": [
        "Random seed", "Days", "Shifts per day", "Periods per shift", "Period length (min)",
        "Shift 1 start (hour)", "K, parcels per trailer", "Trailers per period (min to max)",
        "Demand spread (std / mean)", "Parcel types",
        "Minimum types per truck", "Minimum parcels on the part-full truck"],
        "Value": [cfg.seed, cfg.n_days, cfg.shifts_per_day, cfg.periods_per_shift, cfg.period_minutes,
                  cfg.first_shift_start_hour, cfg.capacity_k, f"{cfg.min_trucks} to {cfg.max_trucks}",
                  cfg.demand_cv, ", ".join(cfg.types),
                  cfg.min_types_per_truck, cfg.min_part_full]})
    demand_tbl = pd.DataFrame(cfg.mean_demand, columns=[f"Period {p}" for p in range(1, cfg.periods_per_shift + 1)])
    demand_tbl.insert(0, "Shift", range(1, cfg.shifts_per_day + 1))
    def _prob_table(values):
        tbl = pd.DataFrame(values, columns=[f"P({t})" for t in cfg.types])
        tbl.insert(0, "Period of day", range(1, cfg.periods_per_day + 1))
        tbl.insert(1, "Shift", [(i // cfg.periods_per_shift) + 1 for i in range(cfg.periods_per_day)])
        tbl.insert(2, "Period in shift", [(i % cfg.periods_per_shift) + 1 for i in range(cfg.periods_per_day)])
        return tbl
    used_tbl = _prob_table(np.round(cfg.effective_prob(), 4))          # zeros applied, rescaled
    used_tbl["Types set to zero"] = [" ".join(cfg.zero_in_period.get(i, [])) or "-"
                                     if not any(v == 0 for v in cfg.type_prob[i - 1]) else
                                     " ".join(t for t, v in zip(cfg.types, used_tbl.iloc[i - 1][3:3 + len(cfg.types)]) if v == 0)
                                     for i in range(1, cfg.periods_per_day + 1)]

    trucks_out = trucks[["day", "shift", "period", "truck_id", "arrival_clock", "parcels_on_truck", "load_pct",
                         "types_carried", "zero_prob_types"] + tcols]
    periods_out = periods[["day", "shift", "period", "demand_d", "capacity_K", "d_over_K", "trucks_T", "full_trucks",
                           "part_full_truck_parcels", "part_full_truck_load_pct", "zero_types_in_period"] + probcols + pcols]

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        readme.to_excel(xw, sheet_name="README", index=False)
        inputs.to_excel(xw, sheet_name="Inputs", index=False, startrow=0)
        demand_tbl.to_excel(xw, sheet_name="Inputs", index=False, startrow=len(inputs) + 3)
        used_start = len(inputs) + len(demand_tbl) + 6
        used_tbl.to_excel(xw, sheet_name="Inputs", index=False, startrow=used_start)
        trucks_out.to_excel(xw, sheet_name="Truck_Assignment", index=False)
        tables["long"].to_excel(xw, sheet_name="Parcel_Assignment", index=False)
        tables["schedule"].to_excel(xw, sheet_name="Arrival_Schedule", index=False)
        periods_out.to_excel(xw, sheet_name="Period_Summary", index=False)
        tables["daily"].to_excel(xw, sheet_name="Daily_Summary", index=False)
        tables["by_period"].to_excel(xw, sheet_name="Average_by_Period", index=False)
        tables["truck_probs"].to_excel(xw, sheet_name="Truck_Probabilities", index=False)
        tables["zero"].to_excel(xw, sheet_name="Zero_Probability", index=False)
        tables["types_per_truck"].to_excel(xw, sheet_name="Zero_Probability", index=False, startrow=len(tables["zero"]) + 3)
        tables["checks"].to_excel(xw, sheet_name="Checks", index=False)

        for name, ws in xw.sheets.items():
            if name == "Inputs":
                # three small tables stacked on one sheet: style each header row
                header_rows = [1, len(inputs) + 4, used_start + 1]
                for hr in header_rows:
                    for c in ws[hr]:
                        if c.value is not None:
                            c.fill, c.font = HEAD_FILL, HEAD_FONT
                ws.cell(row=len(inputs) + 3, column=1, value="Mean demand per period (parcels)").font = Font(bold=True)
                ws.cell(row=used_start, column=1,
                        value="Probability of each parcel type by period of the day (types set to zero removed, the rest scaled to add to 1; grey = zero)").font = Font(bold=True)
                zfill = PatternFill("solid", fgColor="D9D9D9")
                for row in ws.iter_rows(min_row=used_start + 2, max_row=used_start + 1 + len(used_tbl), min_col=4, max_col=3 + len(cfg.types)):
                    for c in row:
                        if c.value == 0:
                            c.fill = zfill
                ws.column_dimensions["A"].width = 30
                for col in "BCDEFGHIJ":
                    ws.column_dimensions[col].width = 14
                ws.column_dimensions["J"].width = 20
            elif name == "Zero_Probability":
                arrival_style_sheet(ws)
                ws.auto_filter.ref = None
                for c in ws[len(tables["zero"]) + 4]:
                    if c.value is not None:
                        c.fill, c.font = HEAD_FILL, HEAD_FONT
                ws.cell(row=len(tables["zero"]) + 3, column=1, value="Number of types carried per truck").font = Font(bold=True)
            else:
                arrival_style_sheet(ws, freeze="A2" if name != "Truck_Assignment" else "E2")
        xw.sheets["README"].column_dimensions["A"].width = 22
        xw.sheets["README"].column_dimensions["B"].width = 120
        # tint the type columns of the truck assignment so the mix is easy to scan
        ws = xw.sheets["Truck_Assignment"]
        fill = PatternFill("solid", fgColor="EAF1FB")
        zero_fill = PatternFill("solid", fgColor="D9D9D9")
        for row in ws.iter_rows(min_row=2, min_col=10, max_col=9 + len(cfg.types)):
            for c in row:
                c.fill = zero_fill if c.value == 0 else fill
                if c.value == 0:
                    c.font = Font(color="808080")


PALETTE = ["#245FA6", "#12776C", "#C9441A", "#8E3580", "#B08A12", "#5C6B7A"] + [matplotlib.colors.to_hex(c) for c in plt.get_cmap("tab20").colors[::2] + plt.get_cmap("tab20").colors[1::2]]   # HUB_140K: 14+ types need more colours


def _period_axis(ax, cfg: Config):
    labels = [f"S{s}\nP{p}" for s in range(1, cfg.shifts_per_day + 1) for p in range(1, cfg.periods_per_shift + 1)]
    ax.set_xticks(range(1, cfg.periods_per_day + 1))
    ax.set_xticklabels(labels, fontsize=8)
    for s in range(1, cfg.shifts_per_day):
        ax.axvline(s * cfg.periods_per_shift + 0.5, color="#999", lw=0.8, ls="--")
    ax.set_xlabel("Shift and period (2-hour periods)")
    ax.grid(axis="y", alpha=0.25)


def make_arrival_charts(cfg: Config, periods, trucks, tables, out: Path, example_day: int = 1):
    bp = tables["by_period"]
    x = bp["period_of_day"].to_numpy()

    # 1. demand per period
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.fill_between(x, bp["demand_min"], bp["demand_max"], color=PALETTE[0], alpha=0.18, label="min to max over days")
    ax.plot(x, bp["demand_mean"], marker="o", color=PALETTE[0], label="mean demand d")
    _period_axis(ax, cfg)
    ax.set_ylabel("Parcels per period")
    ax.set_title(f"Demand per period ({cfg.n_days} days)")
    ax.legend()
    fig.tight_layout(); fig.savefig(out / "1_demand_per_period.png", dpi=150); plt.close(fig)

    # 2. trailers per period
    fig, ax = plt.subplots(figsize=(10, 4.5))
    err = [bp["trucks_mean"] - bp["trucks_min"], bp["trucks_max"] - bp["trucks_mean"]]
    ax.bar(x, bp["trucks_mean"], yerr=err, capsize=3, color=PALETTE[1], alpha=0.85)
    _period_axis(ax, cfg)
    ax.set_ylabel("Inbound trailers per period, T")
    ax.set_ylim(0, cfg.max_trucks + 1)
    ax.axhspan(cfg.min_trucks, cfg.max_trucks, color="#12776C", alpha=0.07)
    ax.set_title(f"Trailers per period, T = ceil(d / K), K = {cfg.capacity_k}  (bars = mean, whiskers = min and max)")
    fig.tight_layout(); fig.savefig(out / "2_trailers_per_period.png", dpi=150); plt.close(fig)

    # 3. parcel type mix: input probability vs realised share
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharey=True)
    for ax, kind, title in zip(axes, ["input_prob", "realised_share"], ["Probability used (zeros applied)", f"Realised share ({cfg.n_days} days)"]):
        bottom = np.zeros(len(bp))
        for t, colr in zip(cfg.types, PALETTE):
            v = bp[f"{kind}_{t}"].to_numpy()
            ax.bar(x, v, bottom=bottom, color=colr, label=f"Type {t}")
            bottom += v
        _period_axis(ax, cfg)
        ax.set_title(title)
    axes[0].set_ylabel("Share of parcels")
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=len(cfg.types), loc="lower center", frameon=False)
    fig.tight_layout(rect=[0, 0.07, 1, 1]); fig.savefig(out / "3_parcel_type_mix.png", dpi=150); plt.close(fig)

    # 4. arrival schedule, example day
    d = trucks[trucks["day"] == example_day]
    fig, ax = plt.subplots(figsize=(11, 4.2))
    for s in range(1, cfg.shifts_per_day + 1):
        for p in range(1, cfg.periods_per_shift + 1):
            start = (cfg.first_shift_start_hour * 60 + (s - 1) * cfg.shift_minutes + (p - 1) * cfg.period_minutes) / 60
            ax.axvspan(start, start + cfg.period_minutes / 60, ymin=(3 - s) / 3, ymax=(4 - s) / 3,
                       color="#dfe6ee" if p % 2 else "#eef2f7", zorder=0)
    for s in range(1, cfg.shifts_per_day + 1):
        ds = d[d["shift"] == s]
        h = [(cfg.first_shift_start_hour * 60 + (s - 1) * cfg.shift_minutes + m) / 60 for m in ds["arrival_min_in_shift"]]
        ax.scatter(h, [s] * len(h), s=ds["parcels_on_truck"] / cfg.capacity_k * 90, color=PALETTE[0], edgecolor="white", zorder=3)
    ax.set_yticks(range(1, cfg.shifts_per_day + 1))
    ax.set_yticklabels([f"Shift {s}" for s in range(1, cfg.shifts_per_day + 1)])
    ax.invert_yaxis()
    ax.set_xlim(cfg.first_shift_start_hour, cfg.first_shift_start_hour + 24)
    ax.set_xticks(range(cfg.first_shift_start_hour, cfg.first_shift_start_hour + 25, 2))
    ax.set_xticklabels([f"{h % 24:02d}:00" for h in range(cfg.first_shift_start_hour, cfg.first_shift_start_hour + 25, 2)])
    ax.set_title(f"Scheduled trailer arrivals, day {example_day} (dot size = truck load, bands = 2-hour periods)")
    fig.tight_layout(); fig.savefig(out / "4_arrival_schedule_day1.png", dpi=150); plt.close(fig)

    # 5. daily demand
    dd = tables["daily"]
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(dd["day"], dd["demand_total"], marker="o", color=PALETTE[2])
    ax.axhline(dd["demand_total"].mean(), color="#666", ls="--", lw=1, label=f"mean {dd['demand_total'].mean():,.0f}")
    ax.set_xlabel("Day"); ax.set_ylabel("Parcels per day"); ax.grid(alpha=0.25); ax.legend()
    ax.set_title("Total demand per day")
    fig.tight_layout(); fig.savefig(out / "5_daily_demand.png", dpi=150); plt.close(fig)

    # 6. zero-probability types on trucks
    ab = tables["zero"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [3, 2]})
    xs = np.arange(len(ab))
    axes[0].bar(xs - 0.2, ab["input_chance_zero_prob"], 0.4, color="#9AA7B8", label="input chance")
    axes[0].bar(xs + 0.2, ab["share_of_trucks_with_zero_prob"], 0.4, color=PALETTE[2], label="share of trucks (result)")
    axes[0].set_xticks(xs); axes[0].set_xticklabels([f"Type {t}" for t in ab["type"]])
    axes[0].set_ylabel("Share of trucks"); axes[0].grid(axis="y", alpha=0.25); axes[0].legend(frameon=False)
    axes[0].set_title("Zero on a truck (periods where the type is active)")
    tp = tables["types_per_truck"]
    axes[1].bar(tp["types_carried"], tp["share_of_trucks"], color=PALETTE[0])
    axes[1].set_xlabel("Number of types carried"); axes[1].set_xticks(tp["types_carried"])
    axes[1].grid(axis="y", alpha=0.25); axes[1].set_title("Types carried per truck")
    fig.tight_layout(); fig.savefig(out / "6_zero_probability_types.png", dpi=150); plt.close(fig)


def arrival_console_report(cfg: Config, periods, trucks, tables, day: int = 1, shift: int = 1):
    line = "=" * 78
    print(line)
    print("INBOUND MODEL, BASELINE (Option A)")
    print(line)
    print(f"{cfg.n_days} days x {cfg.shifts_per_day} shifts x {cfg.periods_per_shift} periods of "
          f"{cfg.period_minutes} min | K = {cfg.capacity_k} parcels/trailer | types {', '.join(cfg.types)} | seed {cfg.seed}")
    print(f"Total parcels: {periods['demand_d'].sum():,}   Total trailers: {len(trucks):,}   "
          f"Average load: {100 * periods['demand_d'].sum() / (len(trucks) * cfg.capacity_k):.1f} %")
    ab = tables["zero"]
    print("Random zeros on trucks (periods where the type is active): " + "  ".join(f"{r['type']} {100 * r['share_of_trucks_with_zero_prob']:.0f}%" for _, r in ab.iterrows())
          + f"   | trucks with at least one zero type: {100 * (trucks['zero_prob_types'] != '-').mean():.0f}%")
    print(f"Trailers per period: min {periods['trucks_T'].min()}, mean {periods['trucks_T'].mean():.1f}, max {periods['trucks_T'].max()}")
    zp = {i: " ".join(t for t, p in zip(cfg.types, row) if p == 0) for i, row in enumerate(cfg.effective_prob(), 1)}
    print("Types at probability zero by period of day: " + ("; ".join(f"P{i}: {z}" for i, z in zp.items() if z) or "none"))
    print("\nChecks:")
    for _, r in tables["checks"].iterrows():
        print(f"  [{'OK' if r['passed'] else 'FAIL'}] {r['check']}")

    print(f"\nExample: day {day}, shift {shift}")
    sub = periods[(periods["day"] == day) & (periods["shift"] == shift)]
    for _, p in sub.iterrows():
        mix = "  ".join(f"{t}:{int(p[f'parcels_{t}']):>4}" for t in cfg.types)
        print(f"  Period {int(p['period'])}: d = {int(p['demand_d']):>5} parcels -> T = {int(p['trucks_T'])} trailers "
              f"({int(p['full_trucks'])} full, part-full {int(p['part_full_truck_parcels'])}) | {mix}")
        tr = trucks[(trucks["day"] == day) & (trucks["shift"] == shift) & (trucks["period"] == p["period"])]
        for _, t in tr.iterrows():
            tmix = " ".join(f"{int(t[f'type_{x}']):>3}" for x in cfg.types)
            print(f"      {t['truck_id']}  arrives {t['arrival_clock']}  load {int(t['parcels_on_truck']):>3}/{cfg.capacity_k}  [{' '.join(cfg.types)}] = {tmix}   zero prob: {t['zero_prob_types']}")


def main_arrivals(argv=None):
    """Run everything. Works from a terminal, from Spyder/Jupyter (just run the file), or by import."""
    ap = argparse.ArgumentParser(description="Inbound baseline model: demand, parcel types, trailers, arrivals.")
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--capacity", type=int, default=None, help="K, parcels per trailer")
    ap.add_argument("--out", default=str(DATA), help="output folder")
    ap.add_argument("--report-day", type=int, default=1)
    ap.add_argument("--report-shift", type=int, default=1)
    # parse_known_args ignores extra arguments that notebooks / IDEs add (for example "-f kernel.json")
    a, _ = ap.parse_known_args(argv)

    cfg = Config()
    if a.days: cfg.n_days = a.days
    if a.seed is not None: cfg.seed = a.seed
    if a.capacity: cfg.capacity_k = a.capacity

    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print(f"INBOUND MODEL  |  {cfg.n_days} days, seed {cfg.seed}, trailer capacity K = {cfg.capacity_k}")
    print(f"Output folder: {out}")
    print("=" * 70)
    print("Running the model ...")

    periods, trucks = run_model(cfg)
    tables = build_arrival_tables(cfg, periods, trucks)
    xlsx = out / "inbound_assignment.xlsx"
    write_arrival_excel(cfg, periods, trucks, tables, xlsx)
    make_arrival_charts(cfg, periods, trucks, tables, out, example_day=min(a.report_day, cfg.n_days))
    arrival_console_report(cfg, periods, trucks, tables, day=a.report_day, shift=a.report_shift)

    print("\n" + "=" * 70)
    print("DONE. Files written:")
    for f in sorted(out.iterdir()):
        print(f"   {f}")
    print("=" * 70)
    return periods, trucks, tables


# ----------------------------------------------------------------------------------------------
# 2. INBOUND BAYS (the yard queue and the 10 inbound bays; HUB_140K, was 4)
# ----------------------------------------------------------------------------------------------
@dataclass
class BayConfig:
    unload_rate_U: float = 15.0          # HUB_140K (was 10): parcels per minute, per bay, fixed. 15/min = 900/h, inside the 700-1,300/h per-person rate (UPS Hodgkins; Lobo's sizing, Level 3)
    pauses: dict = field(default_factory=dict)      # unloading paused because the inbound arm is backed up: {arm: [(from_min, to_min)]} (set by the hub from the sorting loop)
    rule: str = "fcfs"                  # PRIO_HOOK: inbound queue order, 'fcfs' (team baseline) or 'prio' (Inbound's Prio rule, inbound_prio.py)
    plan_path: str = ""                # PRIO_HOOK: truck_plan.xlsx, needed by the Prio rule (set by hub.py)
    out_closures: list = field(default_factory=list)   # OUTBOUND bay unavailable: [(bay index 0.., from_min, to_min)]; a trailer already docked finishes, a trailer due to dock in the window waits in the yard until the bay reopens
    closures: list = field(default_factory=list)   # bay unavailable: [(bay index 0.., from_min, to_min)]; a trailer already unloading finishes, no new trailer starts in the window; trailers wait in the yard
    changeover_min: float = 10.0         # bay is blocked this long after a trailer has finished unloading and left (next trailer cannot start earlier)
    n_arms: int = 2                      # inbound arms of the X
    bays_per_arm: int = 5                # HUB_140K (was 2): bays on each inbound arm (10 bays in total). Sized by simulation of the 30-day schedule: 10 bays at U = 15 give p95 yard wait 18.5 min, 81% use incl. changeover

    # X-legs dimensions (illustrative numbers for now; metres and degrees)
    arm_length_m: float = 110.0          # HUB_140K (was 48): junction (centre of the X) to the far end of an arm, longer for 5 bays
    arm_angle_deg: float = 35.0          # each arm leaves the centre at this angle from the long axis of the X
    arm_width_m: float = 3.0             # width of the conveyor strip
    bay_distance_m: list = field(default_factory=lambda: [20.0, 38.0, 56.0, 74.0, 92.0])   # HUB_140K (was [20, 38]): bay positions, centre to bay, per arm (same 18 m spacing)
    trailer_length_m: float = 16.0
    trailer_width_m: float = 2.8
    conveyor_speed_mps: float = 1.0      # speed of the arm conveyor towards the centre

    @property
    def n_bays(self) -> int:
        return self.n_arms * self.bays_per_arm

    def bay_table(self) -> pd.DataFrame:
        rows = []
        for b in range(self.n_bays):
            arm, k = divmod(b, self.bays_per_arm)
            d = self.bay_distance_m[k]
            rows.append({"bay": f"B{b + 1}", "arm": arm + 1, "position_on_arm": k + 1,
                         "distance_to_centre_m": d,
                         "conveyor_travel_time_s": round(d / self.conveyor_speed_mps, 1)})
        return pd.DataFrame(rows)


class ArmClock:
    """Unloading time on an inbound arm. While the arm is backed up (the loop is full and the arm conveyor holds its maximum) unloading is PAUSED:
    `act(t)` = unloading minutes elapsed at clock t (the clock without the pauses); `clk(y)` = the earliest clock at which y unloading minutes have elapsed.
    A trailer that starts at s and has `load` parcels at U/min unloads its k-th parcel at clk(act(s) + k / U). Without pauses both are the identity."""
    def __init__(self, windows):
        w = sorted((float(a), float(b)) for a, b in windows if b > a)
        m = []
        for a, b in w:
            if m and a <= m[-1][1] + 1e-9:
                m[-1] = (m[-1][0], max(m[-1][1], b))
            else:
                m.append((a, b))
        self.w0 = np.array([a for a, _ in m], dtype=float); self.w1 = np.array([b for _, b in m], dtype=float)
        self.cum = np.concatenate([[0.0], np.cumsum(self.w1 - self.w0)])          # paused minutes before window i
        self.A = self.w0 - self.cum[:-1]                                           # unloading minutes elapsed when window i starts

    def act(self, t):
        t = np.asarray(t, dtype=float)
        if not len(self.w0):
            return t
        i = np.searchsorted(self.w0, t, side="right")
        j = np.maximum(i - 1, 0)
        paused = np.where(i > 0, self.cum[j] + np.minimum(t - self.w0[j], self.w1[j] - self.w0[j]), 0.0)
        return t - paused

    def clk(self, y):
        y = np.asarray(y, dtype=float)
        if not len(self.w0):
            return y
        return y + self.cum[np.searchsorted(self.A, y, side="left")]


def arm_clock(bcfg, arm: int) -> ArmClock:
    cache = getattr(bcfg, "_clk", None)
    key = repr(sorted((a, tuple(map(tuple, w))) for a, w in bcfg.pauses.items()))
    if cache is None or cache[0] != key:
        cache = (key, {})
        bcfg._clk = cache
    if arm not in cache[1]:
        cache[1][arm] = ArmClock(bcfg.pauses.get(arm, []))
    return cache[1][arm]


def unload_times(bcfg, bay: int, s: float, load: int):
    """Start s, `load` parcels at bay `bay`: (time of each parcel's release (array), end of unloading). Pauses of the bay's arm are skipped."""
    ck = arm_clock(bcfg, bay // bcfg.bays_per_arm)
    y = float(ck.act(s)) + (np.arange(load) + 1) / bcfg.unload_rate_U
    t = ck.clk(y)
    return t, (float(t[-1]) if load else float(s))


def bay_clock(cfg: Config, minutes_from_start: float) -> str:
    m = int(round(minutes_from_start + cfg.first_shift_start_hour * 60)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def simulate_bays(cfg: Config, bcfg: BayConfig, trucks: pd.DataFrame) -> pd.DataFrame:
    """PRIO_HOOK: dispatches on bcfg.rule. 'fcfs' = the team's first-come-first-served bays (unchanged); 'prio' = Inbound's Prio order."""
    if getattr(bcfg, "rule", "fcfs") == "prio":
        return simulate_bays_prio_log(cfg, bcfg, trucks)
    return simulate_bays_fcfs(cfg, bcfg, trucks)


def simulate_bays_prio_log(cfg: Config, bcfg: BayConfig, trucks: pd.DataFrame) -> pd.DataFrame:
    """PRIO_HOOK: Prio order (inbound_prio.simulate_bays_prio: lowest needed-by score first, then load stage, arrival, id) with the
    same columns as the FCFS log. The per-trailer keys prio_score_min / load_stage are kept: hub.py passes them to the bays inside the
    sorting loop (sorting.try_start_key), so the order reaches the parcels. HUB_140K_AG: the Prio bays include the arm pauses (loop full); they used to ignore them."""
    import inbound_prio
    f = simulate_bays_fcfs(cfg, bcfg, trucks)
    p = inbound_prio.simulate_bays_prio(cfg, bcfg, trucks, bcfg.plan_path, changeover_min=bcfg.changeover_min, closures=bcfg.closures)
    p = p.sort_values(["arrival_min", "truck_id"], kind="stable").reset_index(drop=True)
    p["changeover_end_min"] = p["end_min"] + bcfg.changeover_min
    p["paused_min"] = p["end_min"] - p["start_min"] - p["parcels_on_truck"] / bcfg.unload_rate_U   # HUB_140K_AG: the Prio bays now include the arm pauses (was 0)
    keep = [c for c in f.columns if c not in p.columns]
    p = p.merge(f[["truck_id"] + keep], on="truck_id", how="left")
    if "late_min" in f.columns:
        p["late_min"] = p["truck_id"].map(f.set_index("truck_id")["late_min"])
    return p[list(f.columns) + [c for c in p.columns if c not in f.columns]]


def simulate_bays_fcfs(cfg: Config, bcfg: BayConfig, trucks: pd.DataFrame) -> pd.DataFrame:
    """FIFO queue, nB identical bays, fixed unloading speed. Returns one row per trailer."""
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    day_min = cfg.shifts_per_day * shift_min
    t = trucks.copy()
    t["arrival_min"] = (t["day"] - 1) * day_min + (t["shift"] - 1) * shift_min + t["arrival_min_in_shift"]
    t = t.sort_values(["arrival_min", "truck_id"], kind="stable").reset_index(drop=True)

    n = bcfg.n_bays
    U = bcfg.unload_rate_U
    free_at = [0.0] * n          # time at which each bay becomes free
    assigned = [0] * n           # parcels given to each bay so far
    shut = {b: sorted((s_, e_) for bb, s_, e_ in bcfg.closures if bb == b) for b in range(n)}

    def open_at(b, x):           # earliest moment >= x at which bay b may START a trailer (outside its closures)
        for s_, e_ in shut[b]:
            if s_ <= x < e_:
                x = e_
        return x
    prev_start = 0.0
    start, end, bay = [], [], []
    for load, arr in zip(t["parcels_on_truck"], t["arrival_min"]):
        # FIFO: nobody starts before the one ahead; the trailer takes the bay where it can start first, ties: fewest parcels so far, lowest number
        s, _, b = min((open_at(i, max(arr, prev_start, free_at[i])), assigned[i], i) for i in range(n))
        ck = arm_clock(bcfg, b // bcfg.bays_per_arm)
        e = float(ck.clk(float(ck.act(s)) + load / U))                 # unloading end: the pauses of the arm (loop full) are added
        free_at[b] = e + bcfg.changeover_min                           # the bay is only free again after the changeover
        assigned[b] += int(load)
        prev_start = s
        start.append(s); end.append(e); bay.append(b)

    t["bay_index"] = bay
    t["bay"] = ["B%d" % (b + 1) for b in bay]
    t["arm"] = [b // bcfg.bays_per_arm + 1 for b in bay]
    t["start_min"] = start
    t["end_min"] = end
    t["changeover_end_min"] = t["end_min"] + bcfg.changeover_min
    t["wait_min"] = t["start_min"] - t["arrival_min"]
    t["unload_min"] = t["end_min"] - t["start_min"]
    t["paused_min"] = t["unload_min"] - t["parcels_on_truck"] / U                  # minutes the unloading stood still (arm backed up)
    dist = bcfg.bay_table().set_index("bay")["distance_to_centre_m"]
    travel_min = t["bay"].map(dist) / bcfg.conveyor_speed_mps / 60.0
    t["first_parcel_at_centre_min"] = t["start_min"] + travel_min
    t["last_parcel_at_centre_min"] = t["end_min"] + travel_min
    return t


def build_bay_tables(cfg: Config, bcfg: BayConfig, log: pd.DataFrame) -> dict:
    types = cfg.types
    day_min = cfg.shifts_per_day * cfg.periods_per_shift * cfg.period_minutes
    horizon = log["end_min"].max()

    # --- truck log (readable) -------------------------------------------------------------
    out = pd.DataFrame({
        "truck_id": log["truck_id"], "day": log["day"], "shift": log["shift"], "period": log["period"],
        "arrival": log["arrival_min"].map(lambda m: bay_clock(cfg, m)),
        "bay": log["bay"], "arm": log["arm"],
        "unloading_starts": log["start_min"].map(lambda m: bay_clock(cfg, m)),
        "unloading_ends": log["end_min"].map(lambda m: bay_clock(cfg, m)),
        "wait_min": log["wait_min"].round(1), "unload_min": log["unload_min"].round(1),
        "parcels": log["parcels_on_truck"],
    })
    if "late_min" in log:                                   # a scenario made some trailers late: keep the scheduled arrival next to the actual one
        late = log["late_min"].fillna(0.0)
        out.insert(5, "scheduled_arrival", (log["arrival_min"] - late).map(lambda m: bay_clock(cfg, m)))
        out.insert(6, "late_min", late.round(1))
    for tt in types:
        out[f"type_{tt}"] = log[f"type_{tt}"]
    out["arrival_min_from_start"] = log["arrival_min"].round(1)
    out["start_min_from_start"] = log["start_min"].round(1)
    out["end_min_from_start"] = log["end_min"].round(1)
    out["bay_free_again_at"] = log["changeover_end_min"].map(lambda m: bay_clock(cfg, m))
    out["first_parcel_at_centre"] = log["first_parcel_at_centre_min"].map(lambda m: bay_clock(cfg, m))
    out["last_parcel_at_centre"] = log["last_parcel_at_centre_min"].map(lambda m: bay_clock(cfg, m))

    # --- per bay --------------------------------------------------------------------------
    rows = []
    for b, g in log.groupby("bay"):
        busy = g["unload_min"].sum()
        row = {"bay": b, "arm": int(g["arm"].iloc[0]), "trailers": len(g), "parcels_unloaded": int(g["parcels_on_truck"].sum()),
               "busy_hours": round(busy / 60, 1), "utilisation_pct": round(100 * busy / horizon, 1),
               "changeover_hours": round(len(g) * bcfg.changeover_min / 60, 1),
               "utilisation_incl_changeover_pct": round(100 * (busy + len(g) * bcfg.changeover_min) / horizon, 1),
               "avg_wait_of_its_trailers_min": round(g["wait_min"].mean(), 1)}
        for tt in types:
            row[f"parcels_{tt}"] = int(g[f"type_{tt}"].sum())
        rows.append(row)
    bay_sum = pd.DataFrame(rows)
    tot = {"bay": "All", "arm": "", "trailers": bay_sum["trailers"].sum(), "parcels_unloaded": bay_sum["parcels_unloaded"].sum(),
           "busy_hours": round(bay_sum["busy_hours"].sum(), 1),
           "utilisation_pct": round(100 * log["unload_min"].sum() / (horizon * bcfg.n_bays), 1),
           "changeover_hours": round(bay_sum["changeover_hours"].sum(), 1),
           "utilisation_incl_changeover_pct": round(100 * (log["unload_min"].sum() + len(log) * bcfg.changeover_min) / (horizon * bcfg.n_bays), 1),
           "avg_wait_of_its_trailers_min": round(log["wait_min"].mean(), 1)}
    for tt in types:
        tot[f"parcels_{tt}"] = bay_sum[f"parcels_{tt}"].sum()
    bay_sum = pd.concat([bay_sum, pd.DataFrame([tot])], ignore_index=True)

    arm_sum = log.groupby("arm").agg(trailers=("truck_id", "count"), parcels_unloaded=("parcels_on_truck", "sum")).reset_index()

    # --- per day --------------------------------------------------------------------------
    waiters = log[log["wait_min"] > 1e-9]
    ev = sorted([(a, +1) for a in waiters["arrival_min"]] + [(s, -1) for s in waiters["start_min"]], key=lambda x: (x[0], x[1]))
    qt, ql, q = [0.0], [0], 0
    for tm, d in ev:
        q += d; qt.append(tm); ql.append(q)
    queue_t, queue_len = np.array(qt), np.array(ql)

    drows = []
    for d, g in log.groupby("day"):
        lo, hi = (d - 1) * day_min, d * day_min
        m = (queue_t >= lo) & (queue_t < hi)
        busy = 0.0
        for s, e in zip(log["start_min"], log["end_min"]):
            busy += max(0.0, min(e, hi) - max(s, lo))
        drows.append({"day": d, "trailers_arrived": len(g), "parcels": int(g["parcels_on_truck"].sum()),
                      "avg_wait_min": round(g["wait_min"].mean(), 1), "max_wait_min": round(g["wait_min"].max(), 1),
                      "share_of_trailers_that_waited_pct": round(100 * (g["wait_min"] > 1e-9).mean(), 1),
                      "max_trailers_waiting": int(queue_len[m].max()) if m.any() else 0,
                      "bay_utilisation_pct": round(100 * busy / (day_min * bcfg.n_bays), 1)})
        if "late_min" in log:
            drows[-1]["trailers_late"] = int((g["late_min"] > 0).sum())
    daily = pd.DataFrame(drows)

    # --- per hour and bay (parcels unloaded) ----------------------------------------------
    n_hours = int(np.ceil(horizon / 60))
    hourly = np.zeros((n_hours, bcfg.n_bays))
    U = bcfg.unload_rate_U
    if "emit" in log.attrs:                                                    # HUB_140K_AG, agentic run: the exact release time of every parcel (crew help changes the speed)
        hh = np.clip((np.asarray(log.attrs["emit"]) // 60).astype(int), 0, n_hours - 1)
        np.add.at(hourly, (hh, np.asarray(log.attrs["emit_bay"], dtype=int)), 1)
    for s, e, b in ([] if "emit" in log.attrs else zip(log["start_min"], log["end_min"], log["bay_index"])):
        ck = arm_clock(bcfg, int(b) // bcfg.bays_per_arm)
        for h in range(int(s // 60), min(n_hours, int(e // 60) + 1)):
            lo, hi = max(s, h * 60), min(e, (h + 1) * 60)
            ov = max(0.0, float(ck.act(hi)) - float(ck.act(lo)))             # unloading minutes in this hour (pauses do not count)
            hourly[h, b] += ov * U
    hr = pd.DataFrame(hourly.round(0).astype(int), columns=[f"B{i + 1}" for i in range(bcfg.n_bays)])
    hr.insert(0, "hour_starting", [bay_clock(cfg, h * 60) for h in range(n_hours)])
    hr.insert(0, "day", [h * 60 // day_min + 1 for h in range(n_hours)])
    hr["total"] = hr[[f"B{i + 1}" for i in range(bcfg.n_bays)]].sum(axis=1)

    # --- checks ---------------------------------------------------------------------------
    chk = []
    chk.append(("Every trailer is unloaded exactly once", bool(log["truck_id"].is_unique and len(log) == len(log["truck_id"]))))
    chk.append(("Parcels unloaded over all bays = parcels on all trailers", int(bay_sum.iloc[-1]["parcels_unloaded"]) == int(log["parcels_on_truck"].sum())))
    chk.append(("Unloading never starts before arrival", bool((log["start_min"] >= log["arrival_min"] - 1e-9).all())))
    pz = []
    for s_, e_, b_ in zip(log["start_min"], log["end_min"], log["bay_index"]):
        pz.append(sum(max(0.0, min(e_, w1) - max(s_, w0)) for w0, w1 in bcfg.pauses.get(int(b_) // bcfg.bays_per_arm, [])))
    if "crew_help_min" in log:                                                 # HUB_140K_AG, agentic (I3): while a second crew helps, the trailer unloads at factor x U
        fac = float(log.attrs.get("crew_factor", 1.8))
        unl = (log["unload_min"] - np.array(pz)) * bcfg.unload_rate_U + (fac - 1.0) * bcfg.unload_rate_U * log["crew_help_min"]
        chk.append(("Parcels = U x (unloading time - paused minutes) + the extra speed of a second crew (I3) while it helps", bool(np.allclose(unl, log["parcels_on_truck"], atol=0.05))))
    else:
        chk.append(("Unloading time = parcels / U + the minutes the arm was backed up (paused)", bool(np.allclose(log["unload_min"], log["parcels_on_truck"] / bcfg.unload_rate_U + np.array(pz), atol=1e-6))))
    ok = True
    for b, g in log.sort_values("start_min").groupby("bay"):
        ok &= bool((g["start_min"].values[1:] >= g["end_min"].values[:-1] + bcfg.changeover_min - 1e-9).all())
    chk.append((f"No bay unloads two trailers at the same time, and each bay waits the {bcfg.changeover_min:g}-min changeover after a trailer leaves", ok))
    ok = True
    for bb, cs, ce in bcfg.closures:
        g = log[log["bay_index"] == bb]
        ok &= not bool(((g["start_min"] >= cs - 1e-9) & (g["start_min"] < ce - 1e-9)).any())
    chk.append(("No trailer starts unloading at a bay while it is closed (a trailer already unloading finishes)", ok))
    srt = log.sort_values(["arrival_min", "truck_id"], kind="stable")
    if "prio_band" in log:                                                     # HUB_140K_AG, agentic (I1, binding): the Inbound agent's Prio order
        key = list(zip(log["prio_band"], log["prio_stage_avg"], log["arrival_min"], log["truck_id"].astype(str)))
        arr_, sel_ = log["arrival_min"].to_numpy(dtype=float), log["released_from_yard_min"].to_numpy(dtype=float)
        o_ = np.argsort(sel_, kind="stable"); bad = 0
        for q, i in enumerate(o_):                                             # every trailer leaving the yard had the lowest key of those waiting (sorted sweep)
            for j in o_[q + 1:]:
                if arr_[j] <= sel_[i] + 1e-9 and sel_[j] > sel_[i] + 1e-9 and key[j] < key[i]:
                    bad += 1; break
        chk.append(("Yard order = the baseline rule (Prio): every trailer leaving the yard had the lowest key of the trailers waiting there", bad == 0))
    elif getattr(bcfg, "rule", "fcfs") != "prio":      # PRIO_HOOK: this check only holds for first come, first served
        chk.append(("First come, first served (start times never go backwards)", bool((np.diff(srt["start_min"].values) >= -1e-9).all())))
    chk.append(("Types add up to parcels on every trailer", bool((log[[f"type_{t}" for t in types]].sum(axis=1) == log["parcels_on_truck"]).all())))
    chk.append(("Hourly table adds up to parcels unloaded", int(hr["total"].sum()) in range(int(log["parcels_on_truck"].sum()) - 2 * n_hours, int(log["parcels_on_truck"].sum()) + 2 * n_hours + 1)))
    checks = pd.DataFrame(chk, columns=["check", "passed"])
    return {"truck_log": out, "bay": bay_sum, "arm": arm_sum, "daily": daily, "hourly": hr, "checks": checks,
            "queue_t": queue_t, "queue_len": queue_len, "horizon": horizon}


def _bay_style(ws, df, freeze=True, first_row=1):
    for c in range(1, len(df.columns) + 1):
        cell = ws.cell(row=first_row, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        width = max(len(str(df.columns[c - 1])), *(len(str(v)) for v in df.iloc[:200, c - 1])) + 2 if len(df) else len(str(df.columns[c - 1])) + 2
        ws.column_dimensions[get_column_letter(c)].width = min(max(width, 9), 34)
    ws.row_dimensions[first_row].height = 32
    if freeze:
        ws.freeze_panes = ws.cell(row=first_row + 1, column=1)


def closures_text(cfg, bcfg) -> str:
    if not bcfg.closures:
        return "none"
    by = {}
    for b, s_, e_ in bcfg.closures:
        by.setdefault(b, []).append((s_, e_))
    parts = []
    for b, w in sorted(by.items()):
        daily = len({round(s_ % 1440, 3) for s_, _ in w}) == 1 and len({round(e_ - s_, 3) for s_, e_ in w}) == 1
        s0, e0 = w[0]
        parts.append(f"B{b + 1} closed {bay_clock(cfg, s0)}-{bay_clock(cfg, e0)}" + (" every day" if daily and len(w) > 1 else f" ({len(w)} windows)") +
                     "; trailers wait in the yard, one already unloading finishes")
    return "; ".join(parts)


def write_bay_excel(cfg, bcfg, log, tables, path: Path):
    types = cfg.types
    readme = pd.DataFrame({"Sheet": ["Inputs", "Truck_Bay_Log", "Bay_Summary", "Daily_Summary", "Hourly_Unloading", "Checks"],
                           "What it shows": [
        "Unloading speed U, bay layout and X-legs dimensions used in this run.",
        "One row per trailer: arrival, bay and arm, time unloading starts and ends, when the bay is free again (after the changeover), wait, parcels by type, and when its first and last parcel reach the centre of the X.",
        "One row per bay: trailers served, parcels unloaded (also by type), busy hours, changeover hours, utilisation (unloading only, and including changeover).",
        "One row per day: parcels, waiting times, longest queue in the yard, bay utilisation.",
        "Parcels unloaded in every clock hour of the run, per bay.",
        "Self-checks of the simulation (all should be TRUE)."]})
    inputs = pd.DataFrame({"Input": ["Unloading speed U (parcels/min per bay)", "Inbound arms", "Bays per arm", "Bays in total",
                                      "Queue rule", "Bay choice when several are free", "Changeover time after a trailer leaves the bay (min)",
                                      "Arm length, centre to far end (m)", "Arm angle from the long axis of the X (deg)", "Arm (conveyor strip) width (m)",
                                      "Trailer length x width (m)", "Conveyor speed on the arms (m/s)", "Days simulated", "Bay closures (bay unavailable)"],
                           "Value": [bcfg.unload_rate_U, bcfg.n_arms, bcfg.bays_per_arm, bcfg.n_bays,
                                     ("Prio: lowest needed-by score first (5-min bands), then load stage, then arrival" if getattr(bcfg, "rule", "fcfs") == "prio" else "First come, first served, one yard queue"), "Bay with the fewest parcels unloaded so far", bcfg.changeover_min,
                                     bcfg.arm_length_m, bcfg.arm_angle_deg, bcfg.arm_width_m,
                                     f"{bcfg.trailer_length_m} x {bcfg.trailer_width_m}", bcfg.conveyor_speed_mps, cfg.n_days,
                                     closures_text(cfg, bcfg)]})
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        readme.to_excel(xw, sheet_name="README", index=False)
        inputs.to_excel(xw, sheet_name="Inputs", index=False)
        bcfg.bay_table().to_excel(xw, sheet_name="Inputs", index=False, startrow=len(inputs) + 3)
        tables["truck_log"].to_excel(xw, sheet_name="Truck_Bay_Log", index=False)
        tables["bay"].to_excel(xw, sheet_name="Bay_Summary", index=False)
        tables["arm"].to_excel(xw, sheet_name="Bay_Summary", index=False, startrow=len(tables["bay"]) + 3)
        tables["daily"].to_excel(xw, sheet_name="Daily_Summary", index=False)
        tables["hourly"].to_excel(xw, sheet_name="Hourly_Unloading", index=False)
        tables["checks"].to_excel(xw, sheet_name="Checks", index=False)
        wb = xw.book
        _bay_style(wb["README"], readme, freeze=False); wb["README"].column_dimensions["B"].width = 110
        _bay_style(wb["Inputs"], inputs, freeze=False); wb["Inputs"].column_dimensions["A"].width = 44; wb["Inputs"].column_dimensions["B"].width = 38
        _bay_style(wb["Inputs"], bcfg.bay_table(), freeze=False, first_row=len(inputs) + 4)
        _bay_style(wb["Truck_Bay_Log"], tables["truck_log"])
        _bay_style(wb["Bay_Summary"], tables["bay"], freeze=False)
        _bay_style(wb["Bay_Summary"], tables["arm"], freeze=False, first_row=len(tables["bay"]) + 4)
        _bay_style(wb["Daily_Summary"], tables["daily"])
        _bay_style(wb["Hourly_Unloading"], tables["hourly"])
        _bay_style(wb["Checks"], tables["checks"], freeze=False); wb["Checks"].column_dimensions["A"].width = 70
        for row in wb["Bay_Summary"].iter_rows(min_row=1, max_row=len(tables["bay"]) + 1):
            if row[0].value == "All":
                for c in row: c.font = Font(bold=True)
        ws = wb["Truck_Bay_Log"]                       # grey the zeros in the type columns
        first_type = list(tables["truck_log"].columns).index(f"type_{types[0]}") + 1
        for row in ws.iter_rows(min_row=2, min_col=first_type, max_col=first_type + len(types) - 1):
            for c in row:
                if c.value == 0: c.font = GREY


BAY_COLORS = ["#257de0", "#f47230", "#00b894", "#8a63d2"] + [matplotlib.colors.to_hex(c) for c in plt.get_cmap("tab20").colors]   # HUB_140K: more than 4 bays


def make_bay_charts(cfg, bcfg, log, tables, out: Path):
    day_min = cfg.shifts_per_day * cfg.periods_per_shift * cfg.period_minutes
    # 1. bay timeline, day 1
    fig, ax = plt.subplots(figsize=(13, 3.8))
    g = log[(log["start_min"] < day_min)]
    for _, r in g.iterrows():
        b = int(r["bay_index"])
        ax.barh(b, (r["end_min"] - r["start_min"]) / 60, left=r["start_min"] / 60, height=0.62,
                color=BAY_COLORS[b], edgecolor="white", linewidth=1.5)
        ax.barh(b, bcfg.changeover_min / 60, left=r["end_min"] / 60, height=0.62, color="#c9ced6", hatch="////", edgecolor="white", linewidth=1.0)
        if r["unload_min"] > 38:
            ax.text((r["start_min"] + r["end_min"]) / 120, b, f"{int(r['parcels_on_truck'])}", ha="center", va="center", color="white", fontsize=8)
    for bb, cs, ce in bcfg.closures:
        if cs < day_min:
            ax.barh(bb, (min(ce, day_min) - cs) / 60, left=cs / 60, height=0.9, color="none", hatch="xx", edgecolor="#d1495b", linewidth=0, zorder=0)
            ax.text((cs + min(ce, day_min)) / 120, bb - 0.5, "closed", ha="center", va="bottom", color="#d1495b", fontsize=8)
    ax.set_yticks(range(bcfg.n_bays)); ax.set_yticklabels([f"B{i + 1}  (arm {i // bcfg.bays_per_arm + 1})" for i in range(bcfg.n_bays)])
    ax.invert_yaxis()
    ax.set_xlim(0, 24); ax.set_xticks(range(0, 25, 2)); ax.set_xticklabels([bay_clock(cfg, h * 60) for h in range(0, 25, 2)])
    ax.set_title(f"Day 1: when each bay is unloading (number = parcels on the trailer, U = {bcfg.unload_rate_U:g}/min; grey hatch = {bcfg.changeover_min:g}-min changeover)")
    ax.grid(axis="x", alpha=.25); [ax.spines[s].set_visible(False) for s in ("top", "right")]
    fig.tight_layout(); fig.savefig(out / "1_bay_timeline_day1.png", dpi=150); plt.close(fig)

    # 2. trailers waiting in the yard, day 1
    fig, ax = plt.subplots(figsize=(13, 3.2))
    qt, ql = tables["queue_t"], tables["queue_len"]
    m = qt <= day_min
    ax.step(qt[m] / 60, ql[m], where="post", color="#257de0", linewidth=2)
    ax.fill_between(qt[m] / 60, ql[m], step="post", color="#257de0", alpha=.15)
    ax.set_xlim(0, 24); ax.set_xticks(range(0, 25, 2)); ax.set_xticklabels([bay_clock(cfg, h * 60) for h in range(0, 25, 2)])
    ax.set_ylabel("trailers waiting"); ax.set_title("Day 1: trailers waiting in the yard for a free bay")
    ax.grid(alpha=.25); [ax.spines[s].set_visible(False) for s in ("top", "right")]
    fig.tight_layout(); fig.savefig(out / "2_yard_queue_day1.png", dpi=150); plt.close(fig)

    # 3. parcels unloaded per bay per day
    fig, ax = plt.subplots(figsize=(13, 3.6))
    per = log.assign(day_of_unloading=(log["start_min"] // day_min + 1).astype(int)).groupby(["day_of_unloading", "bay_index"])["parcels_on_truck"].sum().unstack(fill_value=0)
    w = 0.8 / bcfg.n_bays                                     # HUB_140K (was 0.2 for 4 bays)
    for b in range(bcfg.n_bays):
        ax.bar(per.index + (b - (bcfg.n_bays - 1) / 2) * w, per.get(b, 0), width=w, color=BAY_COLORS[b], label=f"B{b + 1}")
    ax.set_xlabel("day"); ax.set_ylabel("parcels unloaded"); ax.set_title("Parcels unloaded per bay per day")
    ax.legend(ncol=min(bcfg.n_bays, 12), frameon=False, loc="lower right", fontsize=7); ax.grid(axis="y", alpha=.25)   # HUB_140K
    [ax.spines[s].set_visible(False) for s in ("top", "right")]
    fig.tight_layout(); fig.savefig(out / "3_parcels_per_bay_per_day.png", dpi=150); plt.close(fig)


def bay_console_report(cfg, bcfg, log, tables):
    bay, daily = tables["bay"], tables["daily"]
    print("\n" + "=" * 78)
    print(f"BAY SIMULATION  |  {bcfg.n_bays} bays ({bcfg.n_arms} arms x {bcfg.bays_per_arm}), U = {bcfg.unload_rate_U:g} parcels/min per bay")
    print("=" * 78)
    print(f"Trailers: {len(log):,}   Parcels: {int(log['parcels_on_truck'].sum()):,}   Avg wait in yard: {log['wait_min'].mean():.1f} min   "
          f"Longest wait: {log['wait_min'].max():.0f} min   Trailers that waited: {100 * (log['wait_min'] > 1e-9).mean():.0f}%")
    print("\nPer bay:")
    print(bay[["bay", "arm", "trailers", "parcels_unloaded", "busy_hours", "utilisation_pct"]].to_string(index=False))
    print("\nFirst 3 days:")
    print(daily.head(3).to_string(index=False))
    print("\nChecks:", "all passed" if tables["checks"]["passed"].all() else "SOME FAILED")
    print(tables["checks"].to_string(index=False))


# ----------------------------------------------------------------------------------------------
# 3. THE INBOUND FILE (inbound_assignment.xlsx)
# ----------------------------------------------------------------------------------------------
def compare_inbound_plan(ta: pd.DataFrame, asg: pd.DataFrame):
    """Do the parcels per (inbound trailer, destination) in the inbound file equal what the truck plan carries? Returns (ok, text)."""
    types = [c[5:] for c in ta.columns if c.startswith("type_")]
    have = ta.set_index("truck_id")[["type_" + t for t in types]]
    have.columns = types
    have = have.stack()
    have.index.names = ["inb", "dest"]
    have = have[have > 0]
    plan = asg.assign(inb=asg["group_id"].str[:-2]).groupby(["inb", "destination"])["parcels"].sum()
    plan.index.names = ["inb", "dest"]
    plan = plan[plan > 0]
    both = pd.concat([have.rename("inbound"), plan.rename("plan")], axis=1).fillna(0)
    bad = both[both["inbound"] != both["plan"]]
    if bad.empty:
        return True, ""
    ex = "; ".join(f"{i[0]} type {i[1]}: file {int(r.inbound)} vs plan {int(r.plan)}" for i, r in bad.head(2).iterrows())
    return False, f"{len(bad):,} of {len(both):,} trailer/destination totals differ (file {int(have.sum()):,} parcels, plan {int(plan.sum()):,}); e.g. {ex}"


def find_inbound(plan_path: Path, arg=None):
    """inbound_assignment.xlsx: the file given with --inbound-xlsx, else inputs/ next to this file, else the current folder.
    It must line up with the truck plan (same parcels per inbound trailer and destination). Returns (path or None, notes)."""
    from load_planning import read_assignments
    cands = [Path(arg)] if arg else [f for f in (DATA / "inbound_assignment.xlsx", HERE / "inputs" / "inbound_assignment.xlsx", Path.cwd() / "inbound_assignment.xlsx",
                                                   Path.cwd() / "inputs" / "inbound_assignment.xlsx") if f.exists()]
    asg = read_assignments(plan_path)[["group_id", "destination", "parcels"]]
    notes = []
    seen = set()
    for f in cands:
        if f.resolve() in seen:
            continue
        seen.add(f.resolve())
        if not f.exists():
            notes.append(f"{f}: file not found")
            continue
        try:
            ok, why = compare_inbound_plan(pd.read_excel(f, sheet_name="Truck_Assignment"), asg)
        except Exception as exc:
            notes.append(f"{f}: could not be read ({exc})")
            continue
        if ok:
            return f, notes
        notes.append(f"{f}: {why}")
    return None, notes


def load_inbound(cfg: Config, path: Path, days=None) -> pd.DataFrame:
    ta = pd.read_excel(path, sheet_name="Truck_Assignment")
    sc = pd.read_excel(path, sheet_name="Arrival_Schedule")[["truck_id", "arrival_min_in_shift"]]
    t = ta.merge(sc, on="truck_id", how="left", validate="one_to_one")
    if days:
        t = t[t["day"] <= days].reset_index(drop=True)
    cfg.n_days = int(t["day"].max())
    return t


def run_inbound_bays(cfg: Config, bcfg: BayConfig, trucks: pd.DataFrame, out: Path, log: pd.DataFrame | None = None):
    """Unloads the trailers at the inbound bays and writes bay_assignment.xlsx and 3 charts into `out`. Returns (log, tables)."""
    print("Assigning trailers to bays ...")
    if log is None:                                                            # HUB_140K_AG: log given (agentic) = the bay log of the run (Prio order, crew help)
        log = simulate_bays(cfg, bcfg, trucks)
    tables = build_bay_tables(cfg, bcfg, log)
    write_bay_excel(cfg, bcfg, log, tables, out / "bay_assignment.xlsx")
    make_bay_charts(cfg, bcfg, log, tables, out)
    bay_console_report(cfg, bcfg, log, tables)
    return log, tables


if __name__ == "__main__":
    # In a terminal this reads the command line; in a notebook/IDE it just runs with the defaults.
    main_arrivals(sys.argv[1:] if len(sys.argv) > 1 and not any(x.startswith("-f") or x.endswith(".json") for x in sys.argv[1:]) else [])
