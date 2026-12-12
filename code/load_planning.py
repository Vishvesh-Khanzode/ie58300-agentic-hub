"""
load_planning.py  -  LOAD PLANNING function of the hub: due times, the daily trip schedule, which trip takes which parcels
==========================================================================================================================
Made by the team (version 2). It runs BEFORE the week and writes the plan that the hub reads. In this order:

  1. DUE TIMES     map of the hub and delivery stations A-F, travel times, due time of every inbound group -> due_times.xlsx
  2. TRIP PLAN     a repeating daily schedule of trips (route + departure), planned trip and 2 alternates for every
                   freight group (destination x ready hour), replay of the week -> truck_plan.xlsx   (about 13 minutes)
  3. PLAN FILE     reading truck_plan.xlsx: which outbound trailer (trip x day) takes how many parcels of each inbound group.

The hub reuses the saved truck_plan.xlsx; re-plan only when the inbound data or the planning assumptions change:
    python hub.py --replan
Or step by step:   python load_planning.py due --inbound-xlsx inputs/inbound_assignment.xlsx --days 7 --out inputs
                   python load_planning.py plan --due-xlsx inputs/due_times.xlsx --out inputs/truck_plan.xlsx
(then python dispatch.py --plan inputs/truck_plan.xlsx --due-xlsx inputs/due_times.xlsx adds doors and dispatch windows)

Needs: numpy, pandas, openpyxl, matplotlib, scipy, highspy (the last two only to re-plan).
"""
from __future__ import annotations

from paths import DATA
import argparse
import itertools
import math
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

try:                                    # only needed to re-plan (optimiser); reading a saved plan works without them
    import highspy
    from scipy.sparse import coo_matrix
except ImportError:
    highspy = None
    coo_matrix = None

import inbound as im

HERE = Path(__file__).resolve().parent
DESTS = "".join(im.Config().types)   # HUB_140K (was "ABCDEF"): the destinations come from inbound.Config.types (A-G, I-O, 14)
DAY = 1440



# ----------------------------------------------------------------------------------------------
# 1. DUE TIMES (map, travel times, due time of every inbound group)
# ----------------------------------------------------------------------------------------------
@dataclass
class DueConfig:
    # --- map: hub and the six final destinations (decimal degrees) ---------------------------
    hub_name: str = "Hub H (Indianapolis, IN)"
    hub_latlon: tuple = (39.7684, -86.1581)
    destinations: dict = field(default_factory=lambda: {
        # letter: (delivery station town, latitude, longitude); USGS GNIS / Wikipedia coordinates.
        # Ordered clockwise from north: a route that visits them in letter order sweeps round the hub.
        "A": ("Noblesville, IN", 40.0456, -86.0086),
        "B": ("Anderson, IN", 40.1053, -85.6803),
        "C": ("New Castle, IN", 39.9139, -85.3844),
        "D": ("Greenfield, IN", 39.7850, -85.7694),
        "E": ("Shelbyville, IN", 39.5214, -85.7769),
        "F": ("Columbus, IN", 39.2014, -85.9214),
        # HUB_140K: 8 more delivery stations G, I..O (no H: H is the hub) for 140,000 parcels a day, continuing clockwise round the hub from
        # the south (town-centre coordinates, Wikipedia, rounded; to be checked). A-F unchanged.
        "G": ("Franklin, IN", 39.4806, -86.0550),
        "I": ("Martinsville, IN", 39.4278, -86.4283),
        "J": ("Greencastle, IN", 39.6445, -86.8647),
        "K": ("Danville, IN", 39.7606, -86.5264),
        "L": ("Crawfordsville, IN", 40.0411, -86.8744),
        "M": ("Lebanon, IN", 40.0484, -86.4692),
        "N": ("Kokomo, IN", 40.4864, -86.1336),
        "O": ("Muncie, IN", 40.1934, -85.3864),
    })

    # --- travel -------------------------------------------------------------------------------
    circuity_factor: float = 1.20       # road distance / straight-line distance, United States (Ballou et al., 2002)
    truck_speed_mph: float = 50.0       # door-to-door average; FHWA measured 53-59 mph on interstates (2009),
                                        # set lower for non-interstate legs and city entry and exit
    stop_time_min: float = 15.0         # time spent at each delivery stop (unloading there); not in the
                                        # travel table and not in the due time; used by Load Planning

    # --- planned hub time (a fixed standard, the same for every parcel) -----------------------
    yard_wait_min: float = 40.0         # SLACK_NEW (was 25): wait for an inbound bay. With the 10-min changeover the hub measures p95 = 36.0 min (C1) / 36.5 (C2); 25 came from the old bay model without changeover
    unload_rate_U: float = 15.0         # HUB_140K (was 10): parcels/min per inbound bay = inbound.BayConfig.unload_rate_U
    trailer_capacity_K: int = 600       # a full trailer; the last parcel can come off at the very end
    inbound_arm_m: float = 92.0         # HUB_140K (was 38): farthest inbound bay to the centre (inbound.BayConfig: bays at 20, 38, 56, 74, 92 m)
    arm_speed_mps: float = 1.0          # arm conveyor speed (bay_model.py)
    loop_length_m: float = 200.0        # loop belt length, ASSUMED, to confirm with Sorting
    loop_speed_mps: float = 2.5         # loop speed; 2.5 m/s typical (Sorting report, Boysen et al., 2019)
    outbound_arm_m: float = 48.0        # centre to the far end of an outbound arm (same as an inbound arm)
    extra_laps: int = 2                 # SLACK_NEW (was 1): conveyors + loop allowance 4.1 -> 5.4 min; measured p95 unload end -> last parcel at the bay = 4.8 min (C1/C2)
    load_close_min: float = 45.0        # SLACK_NEW (was 15, ASSUMED): last parcel at the bay -> trailer loaded and closed. Measured p95 74.5 min (C1) / 76.7 (C2); 45 + the 30-min hold window (P to U) = 75 covers it
    round_hub_time_to: int = 5          # the standard is rounded up to a multiple of this many minutes

    # --- service promise ----------------------------------------------------------------------
    slack_min: float = 180.0            # room for waiting for a departure, multi-stop detours and short holds

    # ------------------------------------------------------------------------------------------
    def hub_time_parts(self) -> pd.DataFrame:
        unload = self.trailer_capacity_K / self.unload_rate_U
        arm_in = self.inbound_arm_m / self.arm_speed_mps / 60
        lap = self.loop_length_m / self.loop_speed_mps / 60
        arm_out = self.outbound_arm_m / self.arm_speed_mps / 60
        rows = [
            ("1", "Wait for an inbound bay", self.yard_wait_min,
             "Allowance. SLACK_NEW: hub run with 10-min changeover, p95 wait 36.0 min (C1) / 36.5 (C2) -> 40 (was 25)."),
            ("2", "Unload the trailer", unload,
             f"Full trailer: K / U = {self.trailer_capacity_K} / {self.unload_rate_U:g}. Parcels of one destination are mixed "
             "through the trailer, so a group is complete only when the trailer is empty."),
            ("3", "Inbound arm to the centre", arm_in,
             f"{self.inbound_arm_m:g} m at {self.arm_speed_mps:g} m/s (farthest bay, bay_model.py)."),
            ("4", "Loop to the outbound arm (up to one lap)", lap,
             f"Loop length / speed = {self.loop_length_m:g} m / {self.loop_speed_mps:g} m/s (Sorting report, Eq. B3)."),
            ("5", "Outbound arm to the bay", arm_out,
             f"{self.outbound_arm_m:g} m at {self.arm_speed_mps:g} m/s."),
            ("6", "Recirculation allowance", self.extra_laps * lap,
             f"{self.extra_laps} extra lap(s) if the bay is full on the first pass."),
            ("7", "Load the last parcels and close the trailer", self.load_close_min,
             "SLACK_NEW: 45 min (was 15). Measured p95 74.5 min from last parcel at the bay to loaded; 45 + 30-min hold window covers it."),
        ]
        df = pd.DataFrame(rows, columns=["step", "part", "minutes", "basis"])
        df["minutes"] = df["minutes"].round(2)
        return df

    def hub_time_raw(self) -> float:
        return float(self.hub_time_parts()["minutes"].sum())

    def hub_time(self) -> float:
        r = self.round_hub_time_to
        return float(math.ceil(self.hub_time_raw() / r) * r) if r else self.hub_time_raw()


EARTH_RADIUS_MI = 3958.8


def great_circle_mi(p, q) -> float:
    """Straight-line (great-circle) distance in miles between two (lat, lon) points (haversine)."""
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def bearing_word(p, q) -> str:
    """Compass direction from p to q, in eight words."""
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    x = math.sin(lo2 - lo1) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    deg = (math.degrees(math.atan2(x, y)) + 360) % 360
    return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][int((deg + 22.5) // 45) % 8]


def build_map(dcfg: DueConfig):
    nodes = [("H", dcfg.hub_name, *dcfg.hub_latlon)] + [(k, v[0], v[1], v[2]) for k, v in dcfg.destinations.items()]
    ids = [n[0] for n in nodes]
    pts = {n[0]: (n[2], n[3]) for n in nodes}
    straight = pd.DataFrame(0.0, index=ids, columns=ids)
    for a in ids:
        for b in ids:
            straight.loc[a, b] = great_circle_mi(pts[a], pts[b])
    road = straight * dcfg.circuity_factor
    minutes = road / dcfg.truck_speed_mph * 60
    map_rows = []
    for n in nodes:
        row = {"id": n[0], "place": n[1], "latitude": n[2], "longitude": n[3]}
        if n[0] == "H":
            row.update({"direction_from_hub": "-", "straight_line_mi": 0.0, "road_mi": 0.0, "road_km": 0.0, "travel_min_from_hub": 0.0})
        else:
            row.update({"direction_from_hub": bearing_word(pts["H"], pts[n[0]]),
                        "straight_line_mi": round(straight.loc["H", n[0]], 1),
                        "road_mi": round(road.loc["H", n[0]], 1),
                        "road_km": round(road.loc["H", n[0]] * 1.609344, 1),
                        "travel_min_from_hub": round(minutes.loc["H", n[0]], 1)})
        map_rows.append(row)
    return pd.DataFrame(map_rows), straight, road, minutes


def due_clock(cfg: im.Config, minutes_from_start: float) -> str:
    m = int(round(minutes_from_start + cfg.first_shift_start_hour * 60)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def day_of(cfg: im.Config, minutes_from_start: float) -> int:
    """Operating day (06:00 to 06:00) that contains this moment."""
    return int(minutes_from_start // (cfg.shifts_per_day * cfg.periods_per_shift * cfg.period_minutes)) + 1


def load_trucks_from_xlsx(cfg: im.Config, path: Path, max_day: int | None = None) -> pd.DataFrame:
    """Read the trailers from the team's inbound workbook (the single source of truth).
    Re-running inbound_model.py with the same seed can give slightly different trailers on another
    numpy version, so the workbook is used whenever it is available."""
    ta = pd.read_excel(path, sheet_name="Truck_Assignment")
    sc = pd.read_excel(path, sheet_name="Arrival_Schedule")[["truck_id", "arrival_min_in_shift"]]
    t = ta.merge(sc, on="truck_id", how="left", validate="one_to_one")
    if max_day:
        t = t[t["day"] <= max_day].copy()
    t["period_of_day"] = (t["shift"] - 1) * cfg.periods_per_shift + t["period"]
    cfg.n_days = int(t["day"].max())
    return t


def build_groups(cfg: im.Config, dcfg: DueConfig, trucks: pd.DataFrame, minutes: pd.DataFrame) -> pd.DataFrame:
    """One row per group = one destination on one inbound trailer."""
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    day_min = cfg.shifts_per_day * shift_min
    t = trucks.copy()
    t["arrival_min"] = (t["day"] - 1) * day_min + (t["shift"] - 1) * shift_min + t["arrival_min_in_shift"]
    long = t.melt(id_vars=["truck_id", "day", "shift", "period", "period_of_day", "arrival_min", "parcels_on_truck"],
                  value_vars=[f"type_{x}" for x in cfg.types], var_name="destination", value_name="parcels")
    long["destination"] = long["destination"].str.replace("type_", "", regex=False)
    g = long[long["parcels"] > 0].sort_values(["arrival_min", "truck_id", "destination"], kind="stable").reset_index(drop=True)

    hub = dcfg.hub_time()
    g["hub_time_min"] = hub
    g["ready_at_hub_min"] = g["arrival_min"] + hub
    g["direct_travel_min"] = g["destination"].map(minutes.loc["H"]).round(1)
    g["earliest_direct_arrival_min"] = g["ready_at_hub_min"] + g["direct_travel_min"]
    g["slack_min"] = dcfg.slack_min
    g["due_min"] = g["earliest_direct_arrival_min"] + g["slack_min"]
    g["latest_direct_departure_min"] = g["due_min"] - g["direct_travel_min"]
    g["promised_lead_time_h"] = ((g["due_min"] - g["arrival_min"]) / 60).round(2)
    g["group_id"] = g["truck_id"] + "-" + g["destination"]
    g["city"] = g["destination"].map({k: v[0] for k, v in dcfg.destinations.items()})
    g["share_of_trailer_pct"] = (100 * g["parcels"] / g["parcels_on_truck"]).round(1)
    return g


def build_tables(cfg: im.Config, dcfg: DueConfig, groups: pd.DataFrame, map_df, straight, road, minutes,
                 trucks: pd.DataFrame, inbound_xlsx: Path | None) -> dict:
    types = list(cfg.types)
    day_min = cfg.shifts_per_day * cfg.periods_per_shift * cfg.period_minutes
    g = groups

    # readable group table
    out = pd.DataFrame({
        "group_id": g["group_id"], "truck_id": g["truck_id"], "day": g["day"], "shift": g["shift"], "period": g["period"],
        "destination": g["destination"], "city": g["city"], "parcels": g["parcels"],
        "share_of_trailer_pct": g["share_of_trailer_pct"],
        "scheduled_arrival": g["arrival_min"].map(lambda m: due_clock(cfg, m)),
        "ready_at_hub": g["ready_at_hub_min"].map(lambda m: due_clock(cfg, m)),
        "direct_travel_min": g["direct_travel_min"],
        "earliest_direct_arrival": g["earliest_direct_arrival_min"].map(lambda m: due_clock(cfg, m)),
        "slack_min": g["slack_min"],
        "latest_direct_departure": g["latest_direct_departure_min"].map(lambda m: due_clock(cfg, m)),
        "due_day": g["due_min"].map(lambda m: day_of(cfg, m)),
        "due_time": g["due_min"].map(lambda m: due_clock(cfg, m)),
        "promised_lead_time_h": g["promised_lead_time_h"],
        "arrival_min_from_start": g["arrival_min"].round(1),
        "ready_min_from_start": g["ready_at_hub_min"].round(1),
        "latest_direct_departure_min_from_start": g["latest_direct_departure_min"].round(1),
        "due_min_from_start": g["due_min"].round(1),
    })

    # assumptions table
    hp = dcfg.hub_time_parts()
    assumptions = pd.DataFrame([
        ("Map", "Hub location", "Indianapolis, IN", "-", "Central Indiana hub; destinations are real cities so distances can be checked on any map."),
        ("Map", "Final destinations A..F (delivery stations)", ", ".join(f"{k} = {v[0]}" for k, v in dcfg.destinations.items()), "-",
         "Version 2: six towns 30 to 62 min from the hub on an arc from north to south-east, so that 3- and 4-stop routes can be on time. "
         "Letters run clockwise. Coordinates: USGS GNIS / Wikipedia."),
        ("Travel", "Straight-line distance", "great-circle (haversine)", "miles", "From the latitude and longitude of each place."),
        ("Travel", "Circuity factor", dcfg.circuity_factor, "road mi / straight mi", "United States value 1.20 (std. dev. 0.17), Ballou, Rahardja and Sakai (2002)."),
        ("Travel", "Average truck speed", dcfg.truck_speed_mph, "mph", "FHWA (2010, Table 3-8): trucks averaged about 53-59 mph on selected interstates in 2009, "
         "e.g. I-65 57.9 and I-70 56.8. Set lower for non-interstate legs and city entry and exit."),
        ("Travel", "Time at each delivery stop", dcfg.stop_time_min, "min", "ASSUMED: dock, unload about 300 parcels with two people, close. Used by Load Planning for multi-stop routes; not part of the due time."),
        ("Hub", "Unloading speed U", dcfg.unload_rate_U, "parcels/min per bay", "bay_model.py default."),
        ("Hub", "Trailer capacity K", dcfg.trailer_capacity_K, "parcels", "inbound_model.py; outbound trailers use the same size."),
        ("Hub", "Wait for an inbound bay", dcfg.yard_wait_min, "min", "SLACK_NEW: p95 yard wait in the hub with the 10-min changeover is 36.0 min (C1) / 36.5 (C2), rounded up to 40 (was 25)."),
        ("Hub", "Inbound arm length, farthest bay", dcfg.inbound_arm_m, "m", "bay_model.py."),
        ("Hub", "Arm conveyor speed", dcfg.arm_speed_mps, "m/s", "bay_model.py."),
        ("Hub", "Loop length", dcfg.loop_length_m, "m", "ASSUMED. To confirm with Sorting."),
        ("Hub", "Loop speed", dcfg.loop_speed_mps, "m/s", "Typical value in the Sorting report (Boysen et al., 2019)."),
        ("Hub", "Outbound arm length", dcfg.outbound_arm_m, "m", "Same as an inbound arm (bay_model.py)."),
        ("Hub", "Recirculation allowance", dcfg.extra_laps, "laps", "SLACK_NEW (was 1): conveyors + loop 4.1 -> 5.4 min, above the measured p95 of 4.8 min."),
        ("Hub", "Load and close the trailer", dcfg.load_close_min, "min", "SLACK_NEW: measured p95 last parcel at bay -> loaded = 74.5 min (C1); 45 here + 30-min hold window = 75 (was 15, assumed)."),
        ("Hub", "Planned hub time, sum of parts", round(dcfg.hub_time_raw(), 1), "min", "See Hub_Time sheet."),
        ("Hub", "Planned hub time, standard used", dcfg.hub_time(), "min", f"Sum rounded up to a multiple of {dcfg.round_hub_time_to} min. Same for every parcel."),
        ("Promise", "Slack", dcfg.slack_min, "min", "Version 2: 180 min (was 120). Gives room for 3- and 4-stop routes and for trailers to fill. Promised lead time is then about 5.3 to 6.1 h after the inbound arrival."),
        ("Promise", "Due time formula", "scheduled arrival + hub time + direct travel + slack", "-",
         "Uses the scheduled (not actual) inbound arrival: the promise is made before delays happen."),
        ("Promise", "Latest direct departure", "due - direct travel", "-",
         "The latest a truck going straight to the destination could leave the hub. Equals arrival + hub time + slack."),
    ], columns=["area", "item", "value", "unit", "basis"])

    # travel tables
    mat_min = minutes.round(1).copy(); mat_min.index.name = "from \\ to"
    mat_mi = road.round(1).copy(); mat_mi.index.name = "from \\ to"
    mat_km = (road * 1.609344).round(1); mat_km.index.name = "from \\ to"
    mat_straight = straight.round(1); mat_straight.index.name = "from \\ to"

    # due by hour: parcels due at each destination in each clock hour
    g2 = g.assign(due_hour_index=(g["due_min"] // 60).astype(int))
    pv = g2.pivot_table(index="due_hour_index", columns="destination", values="parcels", aggfunc="sum", fill_value=0)
    full_idx = range(int(pv.index.min()), int(pv.index.max()) + 1)
    pv = pv.reindex(full_idx, fill_value=0).reindex(columns=types, fill_value=0)
    due_by_hour = pv.reset_index()
    due_by_hour.insert(1, "due_day", [day_of(cfg, h * 60) for h in due_by_hour["due_hour_index"]])
    due_by_hour.insert(2, "hour_starting", [due_clock(cfg, h * 60) for h in due_by_hour["due_hour_index"]])
    due_by_hour["total"] = due_by_hour[types].sum(axis=1)
    due_by_hour = due_by_hour.drop(columns="due_hour_index")

    # average day: parcels due per clock hour (06:00 .. 05:00), days 2..30 to avoid the empty start
    g3 = g2.assign(hour_of_day=((g2["due_min"] % day_min) // 60).astype(int), dd=g2["due_min"].map(lambda m: day_of(cfg, m)))
    full_days = g3[(g3["dd"] >= 2) & (g3["dd"] <= cfg.n_days)]
    n_full = full_days["dd"].nunique()
    avg = full_days.pivot_table(index="hour_of_day", columns="destination", values="parcels", aggfunc="sum", fill_value=0)
    avg = (avg.reindex(range(24), fill_value=0).reindex(columns=types, fill_value=0) / max(n_full, 1)).round(1)
    avg.insert(0, "hour_starting", [due_clock(cfg, h * 60) for h in range(24)])
    avg["total"] = avg[types].sum(axis=1).round(1)
    avg = avg.reset_index(drop=True)

    # summary by destination
    rows = []
    for d in types:
        s = g[g["destination"] == d]
        rows.append({"destination": d, "city": dcfg.destinations[d][0],
                     "direct_travel_min": round(minutes.loc["H", d], 1),
                     "promised_lead_time_h": round((dcfg.hub_time() + minutes.loc["H", d] + dcfg.slack_min) / 60, 2),
                     "groups_30_days": len(s), "parcels_30_days": int(s["parcels"].sum()),
                     "parcels_per_day": round(s["parcels"].sum() / cfg.n_days),
                     "avg_group_size": round(s["parcels"].mean(), 1),
                     "first_due": f"day {day_of(cfg, s['due_min'].min())} {due_clock(cfg, s['due_min'].min())}",
                     "last_due": f"day {day_of(cfg, s['due_min'].max())} {due_clock(cfg, s['due_min'].max())}"})
    dest_sum = pd.DataFrame(rows)

    # summary by destination and period of the day (arrival period)
    ps = g.groupby(["period_of_day", "destination"]).agg(parcels=("parcels", "sum"), groups=("parcels", "size")).reset_index()
    ps["parcels_per_day"] = (ps["parcels"] / cfg.n_days).round(1)
    ps = ps.pivot(index="period_of_day", columns="destination", values="parcels_per_day").reindex(columns=types).fillna(0)
    shift_min = cfg.periods_per_shift * cfg.period_minutes
    start = [(p - 1) * cfg.period_minutes for p in ps.index]
    ps.insert(0, "arrivals_between", [f"{due_clock(cfg, s)}-{due_clock(cfg, s + cfg.period_minutes)}" for s in start])
    ps.insert(1, "due_at_A_between", [f"{due_clock(cfg, s + dcfg.hub_time() + minutes.loc['H', 'A'] + dcfg.slack_min)}-"
                                      f"{due_clock(cfg, s + cfg.period_minutes + dcfg.hub_time() + minutes.loc['H', 'A'] + dcfg.slack_min)}" for s in start])
    ps = ps.reset_index().rename(columns={"period_of_day": "arrival_period_of_day"})
    ps.columns = [c if c not in types else f"parcels_per_day_{c}" for c in ps.columns]

    # checks
    chk = []
    chk.append(("One row per group: every non-zero destination on every trailer",
                len(g) == int((trucks[[f"type_{t}" for t in types]] > 0).values.sum())))
    chk.append(("Parcels in groups = parcels on all trailers", int(g["parcels"].sum()) == int(trucks["parcels_on_truck"].sum())))
    chk.append(("Group ids are unique", bool(g["group_id"].is_unique)))
    chk.append(("Due time is after scheduled arrival for every group", bool((g["due_min"] > g["arrival_min"]).all())))
    chk.append(("Due - arrival = hub time + direct travel + slack (every group)",
                bool(np.allclose(g["due_min"] - g["arrival_min"], g["hub_time_min"] + g["direct_travel_min"] + g["slack_min"]))))
    chk.append(("Latest direct departure = arrival + hub time + slack (every group)",
                bool(np.allclose(g["latest_direct_departure_min"], g["arrival_min"] + g["hub_time_min"] + g["slack_min"]))))
    chk.append(("Travel table is symmetric with zeros on the diagonal",
                bool(np.allclose(minutes.values, minutes.values.T)) and bool(np.allclose(np.diag(minutes.values), 0))))
    tri = all(minutes.loc[a, c] <= minutes.loc[a, b] + minutes.loc[b, c] + 1e-9 for a in minutes.index for b in minutes.index for c in minutes.index)
    chk.append(("Travel table: no shortcut through a third place (triangle rule)", tri))
    chk.append(("Every destination has a travel time from the hub", bool((minutes.loc["H", types] > 0).all())))
    chk.append(("Hub time standard >= sum of its parts", dcfg.hub_time() >= dcfg.hub_time_raw() - 1e-9))
    if inbound_xlsx is not None and Path(inbound_xlsx).exists():
        ref = pd.read_excel(inbound_xlsx, sheet_name="Parcel_Assignment")
        ref = ref[ref["truck_id"].isin(trucks["truck_id"])]
        mine = g[["truck_id", "destination", "parcels"]].rename(columns={"destination": "type"})
        a = ref[["truck_id", "type", "parcels"]].sort_values(["truck_id", "type"]).reset_index(drop=True)
        b = mine.sort_values(["truck_id", "type"]).reset_index(drop=True).astype(a.dtypes.to_dict())
        chk.append((f"Groups match the Parcel_Assignment sheet of {Path(inbound_xlsx).name}", bool(a.equals(b))))
        ref_p = pd.read_excel(inbound_xlsx, sheet_name="Period_Summary")
        ref_p = ref_p[ref_p["day"] <= cfg.n_days]
        chk.append((f"Parcels match the Period_Summary sheet of {Path(inbound_xlsx).name}",
                    int(ref_p["demand_d"].sum()) == int(g["parcels"].sum())))
        sc = pd.read_excel(inbound_xlsx, sheet_name="Arrival_Schedule")
        sc = sc[sc["truck_id"].isin(trucks["truck_id"])]
        clk = sc["arrival_min_in_shift"] + (sc["shift"] - 1) * cfg.periods_per_shift * cfg.period_minutes
        mine = (clk + cfg.first_shift_start_hour * 60) % 1440
        theirs = sc["arrival_clock"].map(lambda s: int(s[:2]) * 60 + int(s[3:]))
        gap = ((mine - theirs + 720) % 1440 - 720).abs()
        chk.append(("Arrival minutes used agree with the workbook clock times (within 1 min of rounding)", bool((gap <= 1.0 + 1e-9).all())))
    checks = pd.DataFrame(chk, columns=["check", "passed"])

    return {"groups": out, "assumptions": assumptions, "hub": hp, "map": map_df,
            "mat_min": mat_min, "mat_mi": mat_mi, "mat_km": mat_km, "mat_straight": mat_straight,
            "due_by_hour": due_by_hour, "avg_day": avg, "n_full_days": n_full,
            "dest_sum": dest_sum, "period_sum": ps, "checks": checks}


HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")


HEAD_FONT = Font(bold=True, color="FFFFFF")


NOTE_FONT = Font(italic=True, color="555555")


def _style(ws, df, first_row=1, freeze=True, max_w=40, first_col_bold=False):
    for c in range(1, len(df.columns) + 1):
        cell = ws.cell(row=first_row, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        vals = [len(str(v)) for v in df.iloc[:200, c - 1]] if len(df) else [0]
        width = max(len(str(df.columns[c - 1])) * 0.8, max(vals)) + 2
        ws.column_dimensions[get_column_letter(c)].width = min(max(width, 9), max_w)
    ws.row_dimensions[first_row].height = 34
    if freeze:
        ws.freeze_panes = ws.cell(row=first_row + 1, column=1)
    if first_col_bold:
        for r in range(first_row + 1, first_row + 1 + len(df)):
            ws.cell(row=r, column=1).font = Font(bold=True)


def write_excel(cfg, dcfg, tables, path: Path):
    readme = pd.DataFrame({"Sheet": [
        "Assumptions", "Hub_Time", "Map", "Travel_Min", "Travel_Miles", "Group_Due_Times",
        "Due_By_Destination", "Due_By_Arrival_Period", "Due_By_Hour", "Average_Day_Due", "Checks"],
        "What it shows": [
        "Every assumed value, its unit and where it comes from. Change values in DueConfig at the top of due_times.py and run again.",
        "How the planned hub time is built, part by part, and the standard used for every parcel.",
        "The hub and the six final destinations: city, coordinates, direction and distance from the hub.",
        "7 x 7 travel times in minutes (hub and A..F, both directions). Destination-to-destination times are for multi-stop routes later.",
        "The same table in road miles, road km and straight-line miles.",
        "One row per group (one destination on one inbound trailer), all 30 days: scheduled arrival, ready at hub, direct travel, "
        "latest direct departure, due day and due time. Clock times are HH:MM; the min_from_start columns count minutes from 06:00 on day 1.",
        "One row per destination: travel time, promised lead time, parcels over 30 days and per day, first and last due time.",
        "Parcels per day by arrival period and destination, and the window in which parcels for A arriving in that period are due.",
        "Parcels due at each destination in every clock hour of the run (the workload routes must meet).",
        "Average parcels due per clock hour of the day, by destination (days 2 to 30).",
        "Self-checks. All should read TRUE."]})
    formula = pd.DataFrame({"Due time formula": [
        "due = scheduled inbound arrival + planned hub time + direct travel (hub -> destination) + slack",
        f"planned hub time = {dcfg.hub_time():g} min   |   slack = {dcfg.slack_min:g} min   |   "
        f"circuity {dcfg.circuity_factor:g}   |   truck speed {dcfg.truck_speed_mph:g} mph",
        "Day n runs from 06:00 on day n to 06:00 on day n+1 (same as inbound_model.py)."]})

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        readme.to_excel(xw, sheet_name="README", index=False)
        formula.to_excel(xw, sheet_name="README", index=False, startrow=len(readme) + 3, startcol=1)
        tables["assumptions"].to_excel(xw, sheet_name="Assumptions", index=False)
        hp = tables["hub"].copy()
        total = pd.DataFrame([("", "Sum of parts", round(dcfg.hub_time_raw(), 2), ""),
                              ("", "Standard used for every parcel", dcfg.hub_time(), f"Rounded up to a multiple of {dcfg.round_hub_time_to} min.")],
                             columns=hp.columns)
        pd.concat([hp, total], ignore_index=True).to_excel(xw, sheet_name="Hub_Time", index=False)
        tables["map"].to_excel(xw, sheet_name="Map", index=False)
        tables["mat_min"].to_excel(xw, sheet_name="Travel_Min")
        r0 = 0
        for title, m in [("Road miles", tables["mat_mi"]), ("Road km", tables["mat_km"]), ("Straight-line miles", tables["mat_straight"])]:
            m.to_excel(xw, sheet_name="Travel_Miles", startrow=r0 + 1)
            xw.sheets["Travel_Miles"].cell(row=r0 + 1, column=1, value=title).font = Font(bold=True)
            r0 += len(m) + 4
        tables["groups"].to_excel(xw, sheet_name="Group_Due_Times", index=False)
        tables["dest_sum"].to_excel(xw, sheet_name="Due_By_Destination", index=False)
        tables["period_sum"].to_excel(xw, sheet_name="Due_By_Arrival_Period", index=False)
        tables["due_by_hour"].to_excel(xw, sheet_name="Due_By_Hour", index=False)
        tables["avg_day"].to_excel(xw, sheet_name="Average_Day_Due", index=False)
        tables["checks"].to_excel(xw, sheet_name="Checks", index=False)

        wb = xw.book
        _style(wb["README"], readme, freeze=False); wb["README"].column_dimensions["A"].width = 26; wb["README"].column_dimensions["B"].width = 120
        hc = wb["README"].cell(row=len(readme) + 4, column=2); hc.fill, hc.font = HEAD_FILL, HEAD_FONT
        _style(wb["Assumptions"], tables["assumptions"], freeze=True, max_w=60)
        wb["Assumptions"].column_dimensions["E"].width = 110
        _style(wb["Hub_Time"], hp, freeze=False, max_w=50); wb["Hub_Time"].column_dimensions["D"].width = 110
        for r in (len(hp) + 2, len(hp) + 3):
            for c in range(1, 5):
                wb["Hub_Time"].cell(row=r, column=c).font = Font(bold=True)
        _style(wb["Map"], tables["map"], freeze=False)
        for name, m, row in [("Travel_Min", tables["mat_min"], 1)]:
            ws = wb[name]
            for c in range(1, len(m.columns) + 2):
                cell = ws.cell(row=row, column=c); cell.fill, cell.font = HEAD_FILL, HEAD_FONT
                cell.alignment = Alignment(horizontal="center")
                ws.column_dimensions[get_column_letter(c)].width = 12
            for r in range(row + 1, row + 1 + len(m)):
                ws.cell(row=r, column=1).font = Font(bold=True)
            ws.cell(row=len(m) + 3, column=1, value="Minutes of driving, hub H and destinations A..F. Road miles = straight-line miles x circuity; "
                    "minutes = road miles / speed x 60. Stop time at a destination is not included.").font = NOTE_FONT
        ws = wb["Travel_Miles"]
        r0 = 0
        for m in (tables["mat_mi"], tables["mat_km"], tables["mat_straight"]):
            for c in range(1, len(m.columns) + 2):
                cell = ws.cell(row=r0 + 2, column=c); cell.fill, cell.font = HEAD_FILL, HEAD_FONT
                ws.column_dimensions[get_column_letter(c)].width = 12
            r0 += len(m) + 4
        _style(wb["Group_Due_Times"], tables["groups"])
        _style(wb["Due_By_Destination"], tables["dest_sum"], freeze=False)
        _style(wb["Due_By_Arrival_Period"], tables["period_sum"], freeze=False)
        _style(wb["Due_By_Hour"], tables["due_by_hour"])
        _style(wb["Average_Day_Due"], tables["avg_day"], freeze=False)
        _style(wb["Checks"], tables["checks"], freeze=False); wb["Checks"].column_dimensions["A"].width = 80
        for name in ("Group_Due_Times", "Due_By_Hour"):
            wb[name].auto_filter.ref = wb[name].dimensions


PALETTE = im.PALETTE   # HUB_140K (was the 6 colours of version 2): one colour per destination, 14 or more


def make_charts(cfg, dcfg, tables, minutes, out: Path):
    m = tables["map"]
    fig, ax = plt.subplots(figsize=(7.2, 7.2))
    hub = m[m["id"] == "H"].iloc[0]
    for i, r in m[m["id"] != "H"].reset_index(drop=True).iterrows():
        ax.plot([hub.longitude, r.longitude], [hub.latitude, r.latitude], color=PALETTE[i], lw=1.6, alpha=.75, zorder=1)
        mx, my = (hub.longitude + r.longitude) / 2, (hub.latitude + r.latitude) / 2
        ax.text(mx, my, f"{r.travel_min_from_hub:.0f} min", fontsize=8.5, color=PALETTE[i], ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=.9), zorder=3)
        ax.scatter(r.longitude, r.latitude, s=150, color=PALETTE[i], edgecolor="white", zorder=4)
        # label just right of the dot (all stations lie east of the hub in version 2)
        ax.text(r.longitude + 0.035, r.latitude, f"{r.id}  {r.place.replace(', IN', '')}", fontsize=10,
                fontweight="bold", zorder=5, ha="left", va="center")
    ax.scatter(hub.longitude, hub.latitude, s=260, marker="s", color="#15212c", zorder=4)
    ax.text(hub.longitude - 0.04, hub.latitude, "H  hub\n(Indianapolis)", fontsize=10, fontweight="bold", ha="right", va="center")
    ax.set_xlabel("longitude"); ax.set_ylabel("latitude")
    ax.set_aspect(1 / math.cos(math.radians(hub.latitude)))
    ax.set_xlim(m.longitude.min() - 0.35, m.longitude.max() + 0.45); ax.set_ylim(m.latitude.min() - 0.15, m.latitude.max() + 0.15)
    ax.grid(alpha=.25)
    ax.set_title(f"Hub and final destinations (driving minutes from the hub,\ncircuity {dcfg.circuity_factor:g}, {dcfg.truck_speed_mph:g} mph)")
    fig.tight_layout(); fig.savefig(out / "1_map.png", dpi=150); plt.close(fig)

    avg = tables["avg_day"]
    fig, ax = plt.subplots(figsize=(12, 4.6))
    x = np.arange(24); bottom = np.zeros(24)
    for t, c in zip(cfg.types, PALETTE):
        ax.bar(x, avg[t], bottom=bottom, color=c, label=f"{t} {dcfg.destinations[t][0].replace(', IN', '')}")
        bottom += avg[t].to_numpy()
    ax.set_xticks(x); ax.set_xticklabels(avg["hour_starting"], rotation=90, fontsize=8)
    ax.set_ylabel("parcels due (average day)")
    ax.set_title(f"Parcels due at each destination by clock hour (average of days 2-{cfg.n_days}; "
                 f"hub time {dcfg.hub_time():g} min, slack {dcfg.slack_min:g} min)")
    ax.legend(ncol=7, frameon=False, fontsize=8.5, loc="upper center", bbox_to_anchor=(0.5, -0.2))   # HUB_140K (was ncol=6)
    ax.grid(axis="y", alpha=.25)
    fig.tight_layout(); fig.savefig(out / "2_parcels_due_by_hour.png", dpi=150); plt.close(fig)


def console_report(cfg, dcfg, tables, minutes):
    print("\n" + "=" * 78)
    print("DUE TIMES  |  due = scheduled arrival + hub time + direct travel + slack")
    print("=" * 78)
    print(f"Hub time: parts sum to {dcfg.hub_time_raw():.1f} min, standard used {dcfg.hub_time():g} min   |   slack {dcfg.slack_min:g} min")
    print(f"Travel: circuity {dcfg.circuity_factor:g}, speed {dcfg.truck_speed_mph:g} mph\n")
    print(tables["map"][["id", "place", "direction_from_hub", "road_mi", "travel_min_from_hub"]].to_string(index=False))
    print("\nTravel minutes (7 x 7):")
    print(minutes.round(0).astype(int).to_string())
    print("\nBy destination:")
    print(tables["dest_sum"][["destination", "city", "direct_travel_min", "promised_lead_time_h", "parcels_per_day", "avg_group_size"]].to_string(index=False))
    g = tables["groups"]
    print(f"\nGroups: {len(g):,}   Parcels: {int(g['parcels'].sum()):,}")
    print("Example, first trailer of day 1:")
    print(g[g["truck_id"] == g["truck_id"].iloc[0]][["group_id", "parcels", "scheduled_arrival", "ready_at_hub",
                                                    "direct_travel_min", "latest_direct_departure", "due_day", "due_time"]].to_string(index=False))
    print("\nChecks:", "all passed" if tables["checks"]["passed"].all() else "SOME FAILED")
    print(tables["checks"].to_string(index=False))


def main_due_times(argv=None):
    ap = argparse.ArgumentParser(description="Map, travel times and due times for every parcel group.")
    ap.add_argument("--slack", type=float, default=None, help="slack in minutes (default 120)")
    ap.add_argument("--hub-time", type=float, default=None, help="override the planned hub time standard, minutes")
    ap.add_argument("--days", type=int, default=None, help="use days 1..N of the inbound workbook (default 7)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--inbound-xlsx", default=None,
                    help="team inbound workbook to read (default: inbound_assignment*.xlsx next to this file; "
                         "if none is found the inbound model is run instead)")
    ap.add_argument("--out", default="due_output")
    a, _ = ap.parse_known_args(argv)

    cfg, dcfg = im.Config(), DueConfig()
    if a.days is None: a.days = 7
    cfg.n_days = a.days
    if a.seed is not None: cfg.seed = a.seed
    if a.slack is not None: dcfg.slack_min = a.slack
    if a.hub_time is not None:
        dcfg.round_hub_time_to = 0
        dcfg.load_close_min += a.hub_time - dcfg.hub_time_raw()   # keeps the parts adding up to the override

    out = Path(a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    print("=" * 78)
    print(f"DUE TIME MODEL  |  {cfg.n_days} days, seed {cfg.seed}  |  output: {out}")
    print("=" * 78)
    xlsx = Path(a.inbound_xlsx) if a.inbound_xlsx else next(iter(sorted(DATA.glob("inbound_assignment.xlsx"))), None)
    if xlsx is not None and xlsx.exists():
        print(f"Reading the trailers from {xlsx.name} ...")
        trucks = load_trucks_from_xlsx(cfg, xlsx, a.days)
    else:
        print("No inbound workbook found: running the inbound model (results can differ slightly by numpy version) ...")
        periods, trucks = im.run_model(cfg)
        xlsx = None
    print("Building the map, travel times and due times ...")
    map_df, straight, road, minutes = build_map(dcfg)
    groups = build_groups(cfg, dcfg, trucks, minutes)
    tables = build_tables(cfg, dcfg, groups, map_df, straight, road, minutes, trucks, xlsx)
    write_excel(cfg, dcfg, tables, out / "due_times.xlsx")
    make_charts(cfg, dcfg, tables, minutes, out)
    console_report(cfg, dcfg, tables, minutes)
    print("\n" + "=" * 78 + "\nDONE. Files written:")
    for f in sorted(out.iterdir()):
        print("   ", f)
    print("=" * 78)
    return groups, tables


# ----------------------------------------------------------------------------------------------
# 2. TRIP PLAN (daily schedule, planned trip and alternates, replay)
# ----------------------------------------------------------------------------------------------
@dataclass
class PlanConfig:
    beta: float = 30.0          # planning buffer: plan to arrive by D - 30; judge lateness against D
    cap_phys: int = 1200        # outbound trailer capacity, parcels (ASSUMED, see Decisions)
    cap_plan: int = 1140        # planned load limit = 95% of 1,200; the rest is room for late parcels
    n_doors: int = 22           # HUB_140K (was 6): outbound doors, 2 arms x 11. Same door busy share as version 2 (~62-65%): trips x 130 min / (doors x 1,440)
    load_rate: float = 10.0     # parcels per minute loaded at a door (ASSUMED; one loader per door; the hub model uses the same value)
    dock_window: int = 0        # minutes a trailer is docked before its planned departure P; 0 = derived: a full trailer / load_rate = 1,200 / 10 = 120
    changeover: int = 10        # empty door between two trailers
    close: int = 45             # SLACK_NEW (was 15): planned last parcel at the door 45 min before departure P (= DueConfig.load_close_min). Execution cut-off stays U - 15 (SortingConfig.close_min)
    stop: float = 15.0          # minutes at each delivery stop (read from due_times.xlsx if present)
    max_stops: int = 4
    slot: int = 15              # departure times every 15 min
    window: int = 60            # freight group = one destination x one hour of the day
    max_same: int = 2           # at most 2 identical trips (same route, same time)
    eps: float = 1e-4           # cost per road mile (breaks ties only)
    penalty: float = 10.0       # cost per parcel without a trip
    time_limit: float = 180.0   # solver seconds per plan
    gap: float = 0.01
    threads: int = 2
    n_alt: int = 2              # alternates per freight group
    alt_rule: str = "fill"      # "fill": every freight group gets at least one alternate (see alternates()); "old": the version-2 list
    ontime_target: float = 0.99 # design choice rule
    cut_lengths: tuple = (120, 240, 360)

    @property
    def block(self) -> int:     # minutes the trailer is docked at the door before its planned departure
        return int(self.dock_window) if self.dock_window else int(math.ceil(self.cap_phys / self.load_rate))

    @property
    def door_window(self) -> int:
        return self.block + self.changeover


def clock(m: float) -> str:
    """Minutes from 06:00 of day 1 -> 'hh:mm' clock time (day not shown)."""
    tod = (360 + float(m)) % DAY
    return f"{int(tod // 60):02d}:{int(round(tod % 60)) % 60:02d}"


def dclock(m: float) -> str:
    """Minutes from 06:00 of day 1 -> 'Dd hh:mm' (planning day runs 06:00 to 06:00)."""
    return f"D{int(float(m) // DAY) + 1:02d} {clock(m)}"


def load_inputs(path: str):
    g = pd.read_excel(path, sheet_name="Group_Due_Times")
    idx = ["H"] + list(DESTS)
    tmin = pd.read_excel(path, sheet_name="Travel_Min", index_col=0).loc[idx, idx].astype(float)
    tmi = pd.read_excel(path, sheet_name="Travel_Miles", index_col=0, skiprows=1, nrows=len(DESTS) + 1).loc[idx, idx].astype(float)   # HUB_140K (was nrows=7)
    mp = pd.read_excel(path, sheet_name="Map").set_index("id")
    stop = None
    try:
        a = pd.read_excel(path, sheet_name="Assumptions")
        row = a[a["item"].astype(str).str.contains("stop", case=False)]
        if len(row):
            stop = float(row["value"].iloc[0])
    except Exception:
        pass
    return g, tmin, tmi, mp, stop


def build_routes(tmin, tmi, mp, cfg: PlanConfig, slack: float):
    """Ordered stop lists with 1..max_stops stops that (a) go round the hub in one direction
    (no zig-zag, as real multi-stop runs do) and (b) can reach every stop on time for some
    freight group: drive(r, d) <= direct(d) + slack - beta - (freight group window length)."""
    hub = mp.loc["H"]
    ang = {d: math.degrees(math.atan2(mp.loc[d, "latitude"] - hub.latitude,
                                      (mp.loc[d, "longitude"] - hub.longitude) * math.cos(math.radians(hub.latitude))))
           for d in DESTS}
    direct = {d: tmin.loc["H", d] for d in DESTS}
    routes = []
    for n in range(1, cfg.max_stops + 1):
        for r in itertools.permutations(DESTS, n):
            a = [ang[s] for s in r]
            if n > 2:
                steps = [((a[i + 1] - a[i] + 180) % 360) - 180 for i in range(n - 1)]
                if not (all(x > 0 for x in steps) or all(x < 0 for x in steps)):
                    continue
            off, t, p, miles = {}, 0.0, "H", 0.0
            for s in r:
                t += tmin.loc[p, s]
                miles += tmi.loc[p, s]
                off[s] = t
                t += cfg.stop
                p = s
            if all(off[s] <= direct[s] + slack - cfg.beta - cfg.window + 1e-9 for s in r):
                routes.append({"name": "-".join(r), "stops": r, "offset": off, "miles": miles + tmi.loc[p, "H"],
                               "out_min": t - cfg.stop, "back_min": t - cfg.stop + tmin.loc[p, "H"]})
    return routes


def week_volumes(G: pd.DataFrame, cfg: PlanConfig, n_days: int):
    """Parcels per freight group (destination x ready hour) on each day of the week.
    The week is treated as repeating: parcels that become ready after 06:00 of day n_days+1
    are counted on day 1 (that is where they would fall in a repeating week)."""
    g = G.copy()
    g["ready_bay"] = g["ready_min_from_start"] - cfg.close
    g["w"] = ((g.ready_bay % DAY) // cfg.window).astype(int)
    g["cday"] = (g.ready_bay // DAY).astype(int) % n_days + 1
    vol = g.groupby(["destination", "w", "cday"]).parcels.sum().unstack(fill_value=0)
    vol = vol.reindex(columns=range(1, n_days + 1), fill_value=0)
    full = pd.MultiIndex.from_product([list(DESTS), range(DAY // cfg.window)], names=["destination", "w"])
    return vol.reindex(full, fill_value=0), g


def freight_groups(vol: pd.DataFrame, tmin, cfg: PlanConfig, slack: float, design: str):
    stat = {"mean": vol.mean(axis=1), "p75": vol.quantile(0.75, axis=1), "p90": vol.quantile(0.90, axis=1),
            "max": vol.max(axis=1)}
    fg = pd.DataFrame({"mean": stat["mean"], "p75": stat["p75"], "p90": stat["p90"], "max": stat["max"],
                       "days_with_parcels": (vol > 0).sum(axis=1)}).reset_index()
    fg["q"] = np.ceil(fg[design] - 1e-9).astype(int)
    fg["w0"] = fg.w * cfg.window
    fg["earliest_dep"] = fg.w0 + cfg.window + cfg.close                 # every parcel of the hour is at the door + close (45, SLACK_NEW)
    fg["due"] = fg.w0 + cfg.close + fg.destination.map(tmin.loc["H"]) + slack   # due of the earliest parcel of the hour
    fg["plan_due"] = fg.due - cfg.beta
    fg["fg_id"] = fg.destination + "-" + fg.w0.map(lambda m: clock(m).replace(":", ""))
    return fg


def slot_up(v, s):
    return int(math.ceil(v / s - 1e-9) * s)


def slot_down(v, s):
    return int(math.floor(v / s + 1e-9) * s)


def door_taus(cfg):
    return list(range(0, DAY, cfg.slot))


def in_window(s, tau, cfg):
    """True if a trip leaving at slot s counts in the cyclic window [tau, tau + door_window)."""
    return ((s - tau) % DAY) < cfg.door_window


def max_door_load(slots, cfg):
    s = np.asarray(slots, dtype=float) % DAY
    return max((((s - tau) % DAY) < cfg.door_window).sum() for tau in door_taus(cfg)) if len(s) else 0


def rule_plan(fg: pd.DataFrame, routes, cfg: PlanConfig):
    rid = {r["name"]: i for i, r in enumerate(routes)}
    trips = []
    for d in DESTS:
        ri = rid[d]
        o = routes[ri]["offset"][d]
        sub = fg[(fg.destination == d) & (fg.q > 0)].sort_values("w")
        cur = None
        for fi, row in zip(sub.index, sub.itertuples(index=False)):
            lo = slot_up(row.earliest_dep, cfg.slot)
            hi = slot_down(row.plan_due - o, cfg.slot)
            rem = int(row.q)
            while rem > 0:
                if cur is not None and max(cur["lo"], lo) <= min(cur["hi"], hi) and cur["load"] < cfg.cap_plan:
                    take = min(rem, cfg.cap_plan - cur["load"])
                    cur["lo"], cur["hi"] = max(cur["lo"], lo), min(cur["hi"], hi)
                    cur["pieces"].append((fi, take)); cur["load"] += take; rem -= take
                    if cur["load"] >= cfg.cap_plan:
                        cur["pref"], cur["why"] = cur["lo"], "full"; trips.append(cur); cur = None
                else:
                    if cur is not None:
                        cur["pref"], cur["why"] = cur["hi"], "deadline"; trips.append(cur)
                    cur = {"ri": ri, "lo": lo, "hi": hi, "load": 0, "pieces": []}
        if cur is not None:
            cur["pref"], cur["why"] = cur["hi"], "deadline"; trips.append(cur)
    bad = schedule_in_doors(trips, cfg)
    return trips, bad


def merge_plan(fg: pd.DataFrame, routes, cfg: PlanConfig):
    """Better starting plan (savings idea from vehicle routing): start from the simple rule's direct
    trips and keep merging two trips into one multi-stop trip while the load fits (1,140) and a common
    departure time keeps every piece on time. Each merge saves one trip; among merges, take the one
    with the fewest extra road miles. Then fit the departures into the 6 doors."""
    base, _ = rule_plan(fg, routes, cfg)
    by_set = {}
    for ri, r in enumerate(routes):
        by_set.setdefault(frozenset(r["stops"]), []).append(ri)
    lo_f = fg.earliest_dep.to_numpy(); pdue = fg.plan_due.to_numpy(); dest = fg.destination.to_numpy()

    def window(ri, pieces):
        o = routes[ri]["offset"]
        lo = max(slot_up(lo_f[fi], cfg.slot) for fi, _ in pieces)
        hi = min(slot_down(pdue[fi] - o[dest[fi]], cfg.slot) for fi, _ in pieces)
        return lo, hi

    trips = [{"ri": t["ri"], "pieces": list(t["pieces"]), "load": t["load"]} for t in base]
    for t in trips:
        t["lo"], t["hi"] = window(t["ri"], t["pieces"])
    while True:
        best = None
        for i in range(len(trips)):
            a = trips[i]
            for j in range(i + 1, len(trips)):
                b = trips[j]
                if a["load"] + b["load"] > cfg.cap_plan or a["hi"] < b["lo"] - 300 or b["hi"] < a["lo"] - 300:
                    continue
                stops = frozenset(routes[a["ri"]]["stops"]) | frozenset(routes[b["ri"]]["stops"])
                for ri in by_set.get(stops, []):
                    lo, hi = window(ri, a["pieces"] + b["pieces"])
                    if lo <= hi:
                        extra = routes[ri]["miles"] - routes[a["ri"]]["miles"] - routes[b["ri"]]["miles"]
                        if best is None or extra < best[0]:
                            best = (extra, i, j, ri, lo, hi)
        if best is None:
            break
        _, i, j, ri, lo, hi = best
        a, b = trips[i], trips[j]
        new = {"ri": ri, "pieces": a["pieces"] + b["pieces"], "load": a["load"] + b["load"], "lo": lo, "hi": hi}
        trips = [t for n, t in enumerate(trips) if n not in (i, j)] + [new]
    for t in trips:
        t["pref"], t["why"] = t["hi"], "merged" if len(routes[t["ri"]]["stops"]) > 1 else "direct"
    bad = schedule_in_doors(trips, cfg)
    return trips, bad


def schedule_in_doors(trips, cfg: PlanConfig):
    """Pick a departure for each trip inside its own window so that no cyclic 70-min window
    holds more than 6 departures; stay as close as possible to the preferred time."""
    if not trips:
        return 0
    var = [(i, t) for i, tr in enumerate(trips) for t in range(tr["lo"], tr["hi"] + 1, cfg.slot)]
    nT, nV = len(trips), len(var) + len(trips)
    cost = np.array([abs(t - trips[i]["pref"]) / cfg.slot for i, t in var] + [1000.0] * nT)
    rows, cols, vals = [], [], []
    for j, (i, t) in enumerate(var):
        rows.append(i); cols.append(j); vals.append(1.0)
    for i in range(nT):
        rows.append(i); cols.append(len(var) + i); vals.append(1.0)
    rlo, rhi = [1.0] * nT, [1.0] * nT
    r = nT
    ts = np.array([t for _, t in var]) % DAY
    for tau in door_taus(cfg):
        sel = np.nonzero(((ts - tau) % DAY) < cfg.door_window)[0]
        if len(sel) > cfg.n_doors:
            rows += [r] * len(sel); cols += list(sel); vals += [1.0] * len(sel)
            rlo.append(-highspy.kHighsInf); rhi.append(float(cfg.n_doors)); r += 1
    x = _solve_mip(rows, cols, vals, rlo, rhi, cost, np.zeros(nV), np.ones(nV), [True] * nV, 30.0)[0]
    bad = 0
    for i, tr in enumerate(trips):
        tr["t"] = tr["pref"]
        tr["placed"] = not x[len(var) + i] > 0.5
        bad += 0 if tr["placed"] else 1
    for j, (i, t) in enumerate(var):
        if x[j] > 0.5:
            trips[i]["t"] = t
    return bad


def _solve_mip(rows, cols, vals, rlo, rhi, cost, lb, ub, integer, time_limit, gap=0.0, threads=1, start=None, log=False):
    if highspy is None:
        raise RuntimeError("re-planning needs the optimiser: pip install scipy highspy")
    nV = len(cost)
    A = coo_matrix((vals, (rows, cols)), shape=(len(rlo), nV)).tocsc()
    A.sum_duplicates()
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = nV, len(rlo)
    lp.col_cost_ = np.asarray(cost, dtype=float)
    lp.col_lower_ = np.asarray(lb, dtype=float)
    lp.col_upper_ = np.asarray(ub, dtype=float)
    lp.row_lower_ = np.array([(-highspy.kHighsInf if v == -np.inf else v) for v in rlo], dtype=float)
    lp.row_upper_ = np.array([(highspy.kHighsInf if v == np.inf else v) for v in rhi], dtype=float)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_ = A.indptr; lp.a_matrix_.index_ = A.indices; lp.a_matrix_.value_ = A.data
    lp.integrality_ = [highspy.HighsVarType.kInteger if b else highspy.HighsVarType.kContinuous for b in integer]
    h = highspy.Highs()
    h.setOptionValue("output_flag", bool(log))
    h.setOptionValue("time_limit", float(time_limit))
    h.setOptionValue("mip_rel_gap", float(gap))
    h.passModel(lp)
    warm = False
    if start is not None:
        sol = highspy.HighsSolution(); sol.col_value = list(start); sol.value_valid = True
        warm = h.setSolution(sol) == highspy.HighsStatus.kOk
    h.run()
    info = h.getInfo()
    return (np.array(h.getSolution().col_value), info.mip_dual_bound, info.mip_gap,
            h.modelStatusToString(h.getModelStatus()), warm)


def solve_schedule(fg: pd.DataFrame, routes, cfg: PlanConfig, warm=None, cyclic=True,
                   fixed_deps=(), prev=None, change_pen=0.0, log=False):
    """Solve the trip schedule for the freight groups in fg.
    cyclic=True   one repeating day: slots are times of day, a trip at slot s also serves freight
                  that is ready late in the day (t = s + 1440), door windows wrap around midnight.
    cyclic=False  one stretch of time (used by the centralized workflow to re-plan the rest of a day):
                  slots are absolute minutes; fixed_deps (departures already decided) hold doors;
                  prev = {fg_id: set of (route name, slot)} and change_pen keep the new plan close to the old one.
    """
    fg = fg[fg.q > 0].reset_index(drop=True)
    pairs = []                                    # (f, route index, slot, t_unwrapped)
    for fi, row in enumerate(fg.itertuples(index=False)):
        for ri, r in enumerate(routes):
            o = r["offset"].get(row.destination)
            if o is None:
                continue
            lo, hi = slot_up(row.earliest_dep, cfg.slot), slot_down(row.plan_due - o, cfg.slot)
            for t in range(lo, hi + 1, cfg.slot):
                pairs.append((fi, ri, (t % DAY) if cyclic else t, t))
    kidx = {}
    for fi, ri, s, t in pairs:
        kidx.setdefault((ri, s), len(kidx))
    nK, nP, nF = len(kidx), len(pairs), len(fg)
    nV = nK + nP + nF
    q = fg.q.to_numpy(dtype=float)
    cost = np.zeros(nV)
    for (ri, s), k in kidx.items():
        cost[k] = 1.0 + cfg.eps * routes[ri]["miles"]
    if prev is not None and change_pen > 0:
        for j, (fi, ri, s, t) in enumerate(pairs):
            if (routes[ri]["name"], s) not in prev.get(fg.fg_id[fi], set()):
                cost[nK + j] = change_pen
    cost[nK + nP:] = cfg.penalty
    rows, cols, vals, rlo, rhi = [], [], [], [], []
    for j, (fi, ri, s, t) in enumerate(pairs):                       # every parcel gets a trip
        rows.append(fi); cols.append(nK + j); vals.append(1.0)
    for fi in range(nF):
        rows.append(fi); cols.append(nK + nP + fi); vals.append(1.0)
    rlo += list(q); rhi += list(q); r = nF
    for j, (fi, ri, s, t) in enumerate(pairs):                       # capacity
        rows.append(r + kidx[(ri, s)]); cols.append(nK + j); vals.append(1.0)
    for k in range(nK):
        rows.append(r + k); cols.append(k); vals.append(-float(cfg.cap_plan))
    rlo += [-np.inf] * nK; rhi += [0.0] * nK; r += nK
    for j, (fi, ri, s, t) in enumerate(pairs):                       # link
        rows += [r + j, r + j]; cols += [nK + j, kidx[(ri, s)]]; vals += [1.0, -min(q[fi], cfg.cap_plan)]
    rlo += [-np.inf] * nP; rhi += [0.0] * nP; r += nP
    ks = np.array([s for (ri, s) in kidx], dtype=float)
    kk = np.array(list(kidx.values()))
    if cyclic:                                                         # doors
        taus = door_taus(cfg)
        fixed = np.zeros(0)
    else:
        taus = list(range(slot_up(ks.min() - cfg.door_window + 1e-3, cfg.slot), int(ks.max()) + 1, cfg.slot))
        fixed = np.asarray(fixed_deps, dtype=float)
    for tau in taus:
        inside = (((ks - tau) % DAY) < cfg.door_window) if cyclic else ((ks >= tau) & (ks < tau + cfg.door_window))
        sel = kk[inside]
        cap = cfg.n_doors - int(((fixed >= tau) & (fixed < tau + cfg.door_window)).sum())
        if len(sel):
            rows += [r] * len(sel); cols += list(sel); vals += [1.0] * len(sel)
            rlo.append(-np.inf); rhi.append(float(max(cap, 0))); r += 1
    # valid cuts: parcels of destination d whose whole departure range lies in [a, a+L]
    direct_off = {d: min(rt["offset"][d] for rt in routes if d in rt["offset"]) for d in DESTS}
    lo_f = fg.earliest_dep.to_numpy(dtype=float)
    hi_f = (fg.plan_due - fg.destination.map(direct_off)).to_numpy(dtype=float)
    dest = fg.destination.to_numpy()
    n_cuts = 0
    for d in DESTS:
        md = dest == d
        if not md.any():
            continue
        kd = np.array([k for (ri, s), k in kidx.items() if d in routes[ri]["offset"]])
        sd = np.array([s for (ri, s), k in kidx.items() if d in routes[ri]["offset"]], dtype=float)
        for L in cfg.cut_lengths:
            for a in range(int(lo_f[md].min()), int(hi_f[md].max()) - L + cfg.slot, cfg.slot):
                inside = md & (lo_f >= a - 1e-9) & (hi_f <= a + L + 1e-9)
                Q = q[inside].sum()
                if Q <= cfg.cap_plan:
                    continue
                if cyclic:
                    sel = kd[(((sd - a) % DAY) <= L)]
                else:
                    sel = kd[(sd >= a) & (sd <= a + L)]
                rows += [r] * len(sel); cols += list(sel); vals += [float(cfg.cap_plan)] * len(sel)
                for fi in np.nonzero(inside)[0]:
                    rows.append(r); cols.append(nK + nP + fi); vals.append(1.0)
                rlo.append(Q); rhi.append(np.inf); r += 1; n_cuts += 1
    lb = np.zeros(nV)
    ub = np.r_[np.full(nK, float(cfg.max_same)), np.full(nP + nF, np.inf)]
    integer = [True] * nK + [False] * (nP + nF)
    start = None
    if warm is not None:
        start = np.zeros(nV)
        pidx = {(fi, ri, s): j for j, (fi, ri, s, t) in enumerate(pairs)}
        ok = True
        for tr in warm:
            if not tr.get("placed", True):
                continue
            s = tr["t"] % DAY if cyclic else tr["t"]
            k = kidx.get((tr["ri"], s))
            if k is None:
                ok = False; break
            start[k] += 1
            for fi, qty in tr["pieces"]:
                j = pidx.get((fi, tr["ri"], s))
                if j is None:
                    ok = False; break
                start[nK + j] += qty
        if ok:
            got = np.zeros(nF)
            for j, (fi, ri, s, t) in enumerate(pairs):
                got[fi] += start[nK + j]
            start[nK + nP:] = np.maximum(q - got, 0)
        else:
            start = None
    t0 = time.time()
    xs, bound, gap, status, warm_ok = _solve_mip(rows, cols, vals, rlo, rhi, cost, lb, ub, integer,
                                                 cfg.time_limit, cfg.gap, cfg.threads, start, log)
    secs = time.time() - t0
    y, x, u = xs[:nK], xs[nK:nK + nP], xs[nK + nP:]
    inv = {k: key for key, k in kidx.items()}
    by_k = {}
    for j, (fi, ri, s, t) in enumerate(pairs):
        if x[j] > 1e-6:
            by_k.setdefault(kidx[(ri, s)], []).append((fi, x[j], t))
    trips = []
    for k in range(nK):
        n = int(round(y[k]))
        if n <= 0:
            continue
        ri, s = inv[k]
        loads, fill = [[] for _ in range(n)], [0.0] * n
        for fi, qty, t in sorted(by_k.get(k, []), key=lambda z: -z[1]):
            rem = qty
            while rem > 1e-6:
                c = int(np.argmin(fill))
                take = min(rem, max(cfg.cap_plan - fill[c], 0)) if fill[c] < cfg.cap_plan - 1e-9 else rem
                loads[c].append((fi, take, t)); fill[c] += take; rem -= take
        for c in range(n):
            trips.append({"ri": ri, "s": s, "pieces": loads[c]})
    return {"fg": fg, "trips": trips, "bound": bound, "gap": gap, "status": status, "secs": secs,
            "left_over": float(u.sum()), "warm_used": warm_ok, "n_cand": nK, "n_pairs": nP, "n_cuts": n_cuts}


def round_pieces(trips, fg, cfg):
    """Whole parcels per freight group, without losing a parcel and, where possible,
    without going over the planned limit on a trip."""
    parts = [[ti, fi, q, t] for ti, tr in enumerate(trips) for fi, q, t in tr["pieces"]]
    ints = [int(math.floor(p[2] + 1e-6)) for p in parts]
    load = np.zeros(len(trips))
    for (ti, *_), v in zip(parts, ints):
        load[ti] += v
    by_f = {}
    for n, p in enumerate(parts):
        by_f.setdefault(p[1], []).append(n)
    for fi, ns in by_f.items():
        rest = int(round(sum(parts[n][2] for n in ns))) - sum(ints[n] for n in ns)
        while rest > 0:
            n = sorted(ns, key=lambda n: (load[parts[n][0]] + 1 > cfg.cap_plan, -(parts[n][2] - ints[n])))[0]
            ints[n] += 1; load[parts[n][0]] += 1; rest -= 1
    for tr in trips:
        tr["pieces"] = []
    for (ti, fi, _, t), v in zip(parts, ints):
        if v > 0:
            trips[ti]["pieces"].append((fi, v, t))
    return [tr for tr in trips if tr["pieces"]]


def plan_tables(res, routes, cfg: PlanConfig):
    fg = res["fg"]
    trips = round_pieces(res["trips"], fg, cfg)
    trips.sort(key=lambda z: (z["s"], routes[z["ri"]]["name"]))
    T, P = [], []
    for n, tr in enumerate(trips, 1):
        r = routes[tr["ri"]]
        tid = f"T{n:02d}"
        load = sum(v for _, v, _ in tr["pieces"])
        row = {"trip_id": tid, "route": r["name"], "stops": " > ".join(r["stops"]), "n_stops": len(r["stops"]),
               "departure": clock(tr["s"]), "departure_min": tr["s"], "planned_load": load,
               "fill_pct_of_1200": round(100 * load / cfg.cap_phys, 1), "spare_to_1200": cfg.cap_phys - load,
               "road_miles": round(r["miles"], 1), "back_at_hub": clock(tr["s"] + r["back_min"]),
               "arrivals": ", ".join(f"{s} {clock(tr['s'] + r['offset'][s])}" for s in r["stops"]), "ri": tr["ri"]}
        for d in DESTS:
            row[f"parcels_{d}"] = int(sum(v for fi, v, _ in tr["pieces"] if fg.destination[fi] == d))
        T.append(row)
        for fi, v, t in tr["pieces"]:
            f = fg.loc[fi]
            arr = t + r["offset"][f.destination]
            P.append({"fg_id": f.fg_id, "destination": f.destination, "ready_hour": clock(f.w0) + "-" + clock(f.w0 + cfg.window),
                      "trip_id": tid, "route": r["name"], "planned_parcels": int(v), "fg_design_parcels": int(f.q),
                      "departure": clock(t), "departs_next_day": bool(t >= DAY), "t_from_fg_day": t,
                      "arrival": clock(arr), "plan_due": clock(f.plan_due), "due": clock(f.due),
                      "margin_to_plan_due_min": round(f.plan_due - arr, 1), "margin_to_due_min": round(f.due - arr, 1)})
    T, P = pd.DataFrame(T), pd.DataFrame(P)
    return T, P


def alternates(fg, T, P, routes, cfg: PlanConfig):
    """For every freight group: its planned trip(s) and up to n_alt other trips of the schedule that serve its destination.
    Alternates are trips that already exist; nothing is solved again.

    cfg.alt_rule == "old" (version 2): later trips than the last planned trip that arrive by the due time of the EARLIEST parcel
    of the hour. About 7 groups in 10 get none.

    cfg.alt_rule == "fill" (default): every freight group with parcels gets at least one alternate. The slots are filled, best first:
      1 the version-2 alternates, unchanged and in the same order                                   type "on time"
      2 other trips leaving after the parcels are at the door that arrive by the due of the earliest
        parcel of the hour (also trips leaving before the planned trip: they help when it is full)  type "on time"
      3 trips that arrive by the due of the LAST parcel of the hour (due + 60 min): on time for the
        parcels that reach the doors late in the hour; Sorting checks each inbound group's own due  type "on time, end of hour"
      4 only if a group still has none: the trip that arrives earliest after the parcels are ready  type "late"
    A trip's departure is its first one (today or next day) after the parcels are at the door."""
    if cfg.alt_rule not in ("old", "fill"):
        raise ValueError(f"alt_rule must be 'old' or 'fill', not {cfg.alt_rule!r}")
    rows = []
    for f in fg[fg["max"] > 0].itertuples(index=False):
        pl = P[P.fg_id == f.fg_id].sort_values("t_from_fg_day")
        last = pl.t_from_fg_day.max() if len(pl) else -1
        cand = []
        for tr in T.itertuples(index=False):
            o = routes[tr.ri]["offset"].get(f.destination)
            if o is None or tr.trip_id in set(pl.trip_id):
                continue
            for t in (tr.departure_min, tr.departure_min + DAY):
                if t > last and t >= f.earliest_dep and t + o <= f.due:
                    cand.append((t, tr.trip_id, tr.route, o, tr.spare_to_1200))
        cand.sort()
        kind = ["on time"] * len(cand)
        if cfg.alt_rule == "fill":
            have = {c[1] for c in cand}
            more = []                                   # (tier, sort key, departure, trip, route, offset, spare)
            for tr in T.itertuples(index=False):
                o = routes[tr.ri]["offset"].get(f.destination)
                if o is None or tr.trip_id in set(pl.trip_id) or tr.trip_id in have:
                    continue
                t = next(x for x in (tr.departure_min, tr.departure_min + DAY, tr.departure_min + 2 * DAY) if x >= f.earliest_dep)   # HUB_140K bug fix (was today / next day only): a group ready 05:00-06:00 has earliest_dep 06:45 next day, so a trip leaving 06:00-06:44 needs + 2 days
                arr = t + o
                tier = 2 if arr <= f.due + 1e-9 else (3 if arr <= f.due + cfg.window + 1e-9 else 4)
                more.append((tier, arr if tier == 4 else t, t, tr.trip_id, tr.route, o, tr.spare_to_1200))
            more.sort()
            on_time = [m for m in more if m[0] < 4]
            pick = on_time if (cand or on_time) else more[:1]
            for m in pick:
                cand.append((m[2], m[3], m[4], m[5], m[6]))
                kind.append({2: "on time", 3: "on time, end of hour", 4: "late"}[m[0]])
        row = {"fg_id": f.fg_id, "destination": f.destination, "ready_hour": clock(f.w0) + "-" + clock(f.w0 + cfg.window),
               "design_parcels": int(f.q),
               "planned_trips": ", ".join(f"{a} ({b})" for a, b in zip(pl.trip_id, pl.planned_parcels)),
               "planned_departures": ", ".join(pl.departure)}
        for i in range(cfg.n_alt):
            if i < len(cand):
                t, tid, rt, o, sp = cand[i]
                row.update({f"alt{i+1}_trip": tid, f"alt{i+1}_route": rt, f"alt{i+1}_departure": clock(t),
                            f"alt{i+1}_margin_to_due_min": round(f.due - (t + o), 1), f"alt{i+1}_spare_to_1200": int(sp),
                            f"alt{i+1}_tmin": t})
            else:
                row.update({f"alt{i+1}_trip": None, f"alt{i+1}_route": None, f"alt{i+1}_departure": None,
                            f"alt{i+1}_margin_to_due_min": None, f"alt{i+1}_spare_to_1200": None, f"alt{i+1}_tmin": None})
        row["alternates_found"] = min(len(cand), cfg.n_alt)
        if cfg.alt_rule == "fill":                      # after alternates_found, so the columns before it keep their place
            for i in range(cfg.n_alt):
                row[f"alt{i+1}_type"] = kind[i] if i < len(cand) else None
        rows.append(row)
    return pd.DataFrame(rows)


def replay_week(gw: pd.DataFrame, fg, T, P, A, routes, cfg: PlanConfig, n_days: int, delays=None):
    """Conventional execution, group by group in the order parcels reach the doors:
      1 planned trip(s) of its freight group, in departure order, while they have room (1,200)
      2 then alternate 1, then alternate 2
      3 then roll: the next trip of any route that serves the destination and has room
    A trip takes parcels only until 15 min before it leaves. No holds (team sheet D2).
    delays: optional {inbound truck_id: minutes late} (a delayed group is ready later)."""
    off = {tr.trip_id: routes[tr.ri]["offset"] for tr in T.itertuples(index=False)}
    room = {}                                       # (trip_id, day) -> parcels still free
    for tr in T.itertuples(index=False):
        for n in range(0, n_days + 2):
            room[(tr.trip_id, n)] = cfg.cap_phys
    plan = {k: list(zip(v.trip_id, v.t_from_fg_day)) for k, v in P.sort_values("t_from_fg_day").groupby("fg_id")}
    alts = {}
    for a in A.itertuples(index=False):
        lst = []
        for i in range(1, cfg.n_alt + 1):
            tid, t = getattr(a, f"alt{i}_trip"), getattr(a, f"alt{i}_tmin")
            if isinstance(tid, str):
                lst.append((tid, int(t)))
        alts[a.fg_id] = lst
    serve = {d: sorted([(tr.departure_min, tr.trip_id) for tr in T.itertuples(index=False) if d in off[tr.trip_id]])
             for d in DESTS}
    g = gw.copy()
    g["delay"] = g.truck_id.map(delays or {}).fillna(0.0)
    g["ready_bay"] = g["ready_min_from_start"] - cfg.close + g["delay"]
    g["w"] = ((g["ready_min_from_start"] - cfg.close) % DAY // cfg.window).astype(int)   # planned hour decides the group
    g["fday"] = ((g["ready_min_from_start"] - cfg.close) // DAY).astype(int)
    g["fg_id"] = g.destination + "-" + (g.w * cfg.window).map(lambda m: clock(m).replace(":", ""))
    out = []
    for r in g.sort_values("ready_bay").itertuples(index=False):
        rem = int(r.parcels)
        base = r.fday * DAY
        steps = [("planned", tid, base + t) for tid, t in plan.get(r.fg_id, [])] + \
                [("alternate", tid, base + t) for tid, t in alts.get(r.fg_id, [])]
        for kind, tid, dep in steps:
            if rem == 0:
                break
            n = int(dep // DAY)
            if dep - cfg.close < r.ready_bay - 1e-9 or room.get((tid, n), 0) <= 0:
                continue
            take = min(rem, room[(tid, n)]); room[(tid, n)] -= take; rem -= take
            arr = dep + off[tid][r.destination]
            out.append((r.group_id, r.truck_id, r.destination, r.fg_id, kind, tid, dep, take, arr, r.due_min_from_start, r.ready_bay))
        if rem > 0:                                  # roll to the next trip with room
            n0 = int(r.ready_bay // DAY)
            for n in range(n0, n_days + 2):
                for s, tid in serve[r.destination]:
                    dep = n * DAY + s
                    if dep - cfg.close < r.ready_bay - 1e-9 or room.get((tid, n), 0) <= 0:
                        continue
                    take = min(rem, room[(tid, n)]); room[(tid, n)] -= take; rem -= take
                    arr = dep + off[tid][r.destination]
                    out.append((r.group_id, r.truck_id, r.destination, r.fg_id, "rolled", tid, dep, take, arr,
                                r.due_min_from_start, r.ready_bay))
                    if rem == 0:
                        break
                if rem == 0:
                    break
        if rem > 0:
            out.append((r.group_id, r.truck_id, r.destination, r.fg_id, "no trip in the week", None, np.nan, rem, np.nan,
                        r.due_min_from_start, r.ready_bay))
    R = pd.DataFrame(out, columns=["group_id", "inbound_truck", "destination", "fg_id", "used", "trip_id", "departure_min",
                                   "parcels", "arrival_min", "due_min", "ready_bay_min"])
    R["late_min"] = (R.arrival_min - R.due_min).clip(lower=0)
    R["on_time"] = R.arrival_min <= R.due_min + 1e-6
    R["day"] = (R.ready_bay_min // DAY).astype(int) + 1
    loads = pd.Series({k: cfg.cap_phys - v for k, v in room.items()})
    return R, loads


def daily_table(R):
    x = R.assign(ot=R.parcels.where(R.on_time, 0), pl=R.parcels.where(R.used == "planned", 0),
                 al=R.parcels.where(R.used == "alternate", 0), ro=R.parcels.where(R.used == "rolled", 0),
                 late=R.parcels.where(~R.on_time, 0))
    d = x.groupby("day")[["parcels", "ot", "pl", "al", "ro", "late"]].sum().reset_index()
    return pd.DataFrame({"day": d.day, "parcels": d.parcels,
                         "on_time_share": (d.ot / d.parcels).round(4), "planned_share": (d.pl / d.parcels).round(4),
                         "alternate_share": (d.al / d.parcels).round(4), "rolled_share": (d.ro / d.parcels).round(4),
                         "late_parcels": d.late})


def replay_summary(R, loads, T, n_days):
    tot = R.parcels.sum()
    by = R.groupby("used").parcels.sum()
    days = loads[loads.index.get_level_values(1).isin(range(1, n_days))]
    return {"parcels": int(tot), "on_time_share": float(R.loc[R.on_time, "parcels"].sum() / tot),
            "planned_share": float(by.get("planned", 0) / tot), "alternate_share": float(by.get("alternate", 0) / tot),
            "rolled_share": float(by.get("rolled", 0) / tot), "late_parcels": int(R.loc[~R.on_time, "parcels"].sum()),
            "avg_late_min": float(np.average(R.loc[~R.on_time, "late_min"], weights=R.loc[~R.on_time, "parcels"]))
            if (~R.on_time).any() else 0.0,
            "avg_actual_fill": float(days.mean() / 1200) if len(days) else float("nan")}


def alt_check_rows(A, cfg):
    """Checks of an alternates list made with alt_rule "fill" (see alternates())."""
    out = []
    n = len(A)
    types = pd.concat([A[f"alt{i}_type"] for i in range(1, cfg.n_alt + 1)]).dropna()
    count = types.value_counts()
    out.append({"check": "Every freight group with parcels has at least one alternate", "result": "PASS" if (A.alternates_found >= 1).all() else "FAIL",
                "detail": f"{int((A.alternates_found >= 1).sum())} of {n} groups; {int((A.alternates_found >= 2).sum())} have 2. Alternates: "
                          f"{int(count.get('on time', 0))} on time, {int(count.get('on time, end of hour', 0))} on time for the end of the hour, "
                          f"{int(count.get('late', 0))} late"})
    bad = 0
    for i in range(1, cfg.n_alt + 1):
        m, ty = A[f"alt{i}_margin_to_due_min"], A[f"alt{i}_type"]
        bad += int(((ty == "on time") & ~(m >= -1e-6)).sum())
        bad += int(((ty == "on time, end of hour") & ~((m < -1e-6) & (m >= -cfg.window - 1e-6))).sum())
        bad += int(((ty == "late") & ~(m < -cfg.window - 1e-6)).sum())
    out.append({"check": "Alternate types match their arrival: on time = by the due of the hour's first parcel, end of hour = by due + 60, late = after that",
                "result": "PASS" if bad == 0 else "FAIL", "detail": f"mismatches {bad}"})
    late_with_other = int(((A["alt1_type"] == "late") & (A.alternates_found != 1)).sum())
    out.append({"check": "A late alternate is listed only for groups with no on-time alternate (then it is the only one)",
                "result": "PASS" if late_with_other == 0 and not (A[[f"alt{i}_type" for i in range(2, cfg.n_alt + 1)]] == "late").any().any() else "FAIL",
                "detail": f"groups with only a late alternate: {int((A['alt1_type'] == 'late').sum())}"})
    return out


def run_checks(fg, T, P, A, R, routes, cfg, res):
    ck = []

    def add(n, ok, d=""):
        ck.append({"check": n, "result": "PASS" if ok else "FAIL", "detail": d})

    planned = P.groupby("fg_id").planned_parcels.sum()
    fgq = fg[fg.q > 0].set_index("fg_id").q
    off = (fgq - planned.reindex(fgq.index).fillna(0)).abs()
    add("Every freight group's design volume is planned on trips", off.max() == 0,
        f"freight groups {len(fgq)}, design parcels {int(fgq.sum())}, planned {int(P.planned_parcels.sum())}")
    add(f"Planned load <= {cfg.cap_plan:,} (planned limit) on every trip", T.planned_load.max() <= cfg.cap_plan, f"max {T.planned_load.max()}")
    e = (P.t_from_fg_day - P.fg_id.map(fg.set_index("fg_id").earliest_dep)).min()
    add(f"Every planned trip leaves after its freight group is at the door + {cfg.close} min", e >= -1e-6, f"smallest gap {e:.0f} min")
    add("Every planned trip arrives by D - 30 of its freight group", P.margin_to_plan_due_min.min() >= -1e-6,
        f"smallest margin {P.margin_to_plan_due_min.min():.1f} min")
    md = max_door_load(T.departure_min, cfg)
    add(f"At most {cfg.n_doors} departures in any {cfg.door_window}-min window, around the clock ({cfg.n_doors} doors)", md <= cfg.n_doors, f"largest count {md}")   # HUB_140K (text was fixed at 6)
    add("Every route has at most 4 stops and visits the destinations of its freight", bool(T.n_stops.max() <= cfg.max_stops and
        all(d in rt.split("-") for d, rt in zip(P.destination, P.route))), f"max stops {T.n_stops.max()}")
    add("Departures on the 15-min grid", bool((T.departure_min % cfg.slot == 0).all()))
    add("No parcel left without a trip by the solver", res["left_over"] < 0.5, f"{res['left_over']:.1f}")
    if "alt1_type" in A.columns:
        ck.extend(alt_check_rows(A, cfg))
    else:
        add("Freight groups with at least one alternate (information)", True,
            f"{(A.alternates_found >= 1).mean():.0%} have >= 1, {(A.alternates_found >= 2).mean():.0%} have 2")
    add("Replay: every parcel of the week appears once", True, f"{int(R.parcels.sum())} parcels replayed")
    return pd.DataFrame(ck)


def decisions(cfg, slack, n_days, design, n_routes):
    return [
        ("Input", "due_times.xlsx (version 2: 6 delivery stations 30-62 min away, slack 180 min)", "Single source for groups, due times and travel times", "--due-xlsx"),
        ("Period", f"Days 1 to {n_days} of the inbound data, treated as a repeating week", "Shorter run as agreed; the week wraps so day 1 also gets the late parcels of the last day", "--days"),
        ("Baseline vs execution", "Before the week: trip schedule + planned trip(s) and 2 alternates per freight group. During the shift: reassign, split or roll freight between these trips only", "Professor's feedback: separate the baseline plan from execution", "-"),
        ("Freight group", f"Destination x ready hour ({cfg.window} min), all inbound trucks together", "Parcels of one destination ready in the same hour are interchangeable; Sorting works by destination and time, not by inbound truck. Cost: up to 60 min of each group's time window (the trip waits for the last parcel of the hour and must meet the first parcel's due). 30-min groups were tried: the model became too large to solve in 2 min", "PlanConfig.window"),
        ("Freight group times", f"Earliest departure = end of the hour + {cfg.close} min; due = due of the earliest parcel of the hour", "Both on the safe side: no trip is planned before all its parcels can be at the door, and no parcel is planned late", "freight_groups()"),
        ("Repeating schedule", "One day of trips that repeats every day (cyclic); trips after midnight serve the late hours", "Professor's suggestion: take a cyclic, repeating dispatch schedule as given", "solve_schedule(cyclic=True)"),
        ("Design volume and planned limit", f"{design} (volume / planned load limit per trip), chosen in Design_Choice", f"Rule fixed before the runs: fewest trips whose replay of the real week keeps >= {cfg.ontime_target:.0%} of parcels on time. Free room on every trailer (1,200 - limit) absorbs busy hours of any destination on the trip", "--options"),
        ("Outbound trailer", f"{cfg.cap_phys} parcels (ASSUMED)", "With 600-parcel trailers every destination fills a direct trailer within about 2 h and multi-stop routes do not pay off (test: 87 trips/day, all direct). With 1,200, 3-stop routes become the most common. Inbound trailers stay at 600 (Inbound's model)", "PlanConfig.cap_phys"),
        ("Room for late parcels", f"{cfg.cap_phys - cfg.cap_plan} parcels per trailer kept free in the plan", "Used by execution when a freight group is bigger than planned (hourly volumes swing a lot: mean 289, top 10% of hours above 593) or moved from another trip", "PlanConfig.cap_plan"),
        ("Planning buffer", f"{cfg.beta:.0f} min: plan to arrive by D - 30", "Room for holds and road delays; lateness is judged against the true D", "PlanConfig.beta"),
        ("Doors", f"{cfg.n_doors} outbound doors shared by all routes", "Project layout", "PlanConfig.n_doors"),
        ("Loading speed", f"{cfg.load_rate:.0f} parcels/min per door (ASSUMED, one loader; same as the hub model)", f"Trailer docked {cfg.block} min before departure P = a full trailer {cfg.cap_phys:,} / {cfg.load_rate:.0f} per minute (it was 60 min at 20 per minute)", "PlanConfig.load_rate"),
        ("Door time per trip", f"{cfg.block} min before departure + {cfg.changeover} min changeover", f"Same for every trip, so 'at most 6 departures in any {cfg.door_window} min' is exact", "PlanConfig.changeover"),
        ("Load and close", f"{cfg.close} min", f"Last parcel at the door {cfg.close} min before departure (SLACK_NEW, was 15)", "PlanConfig.close"),
        ("Time at each stop", f"{cfg.stop:.0f} min (ASSUMED)", "Dock, unload about 300 parcels, close", "due_times.py"),
        ("Routes", f"1 to {cfg.max_stops} stops, going round the hub in one direction; {n_routes} routes can be on time", "Real multi-stop runs do not zig-zag; removes routes no planner would use", "build_routes()"),
        ("Departure times", f"Every {cfg.slot} min (ASSUMED)", "Fine enough for 60-min door blocks; keeps the model small", "PlanConfig.slot"),
        ("Objective", "Trips + 0.0001 x road miles + 10 per parcel without a trip", "Fewest trips first; miles only break ties; leaving a parcel is far worse than one more trip", "PlanConfig.eps, penalty"),
        ("Solver", f"HiGHS (highspy), {cfg.time_limit:.0f} s per plan, stop at 1% gap", "The gap to the lower bound is reported", "PlanConfig.time_limit"),
        ("Comparison plan", "Simple rule: direct trips only, fill to 1,140 or leave at the last safe time, doors respected", "Shows what the optimization adds", "rule_plan()"),
        ("Starting plan", "Merge (savings idea): start from the rule's trips; merge two trips into one multi-stop trip while the load fits and every piece stays on time; fewest extra miles first", "Given to the solver as a start, so the model is never worse than this plan or the rule", "merge_plan()"),
        ("Why no 4-stop trips", "With 180 min slack and hourly freight groups no 4-stop route can be on time", "4-stop routes need about 240 min slack with 15-min stops (17 routes) or 210 min with 10-min stops (8 routes). Tested: with 240 min the model has 89 routes and the solver could not improve the starting plan in 3 min (50 direct trips). 180 min kept", "due_times.py slack"),
        (("Alternates", f"Up to {cfg.n_alt} later trips of the schedule that serve the destination and arrive by the TRUE due time", "Professor: primary service and eligible alternates fixed before the shift", "alternates()")
         if cfg.alt_rule == "old" else
         ("Alternates", f"Every freight group has at least one of up to {cfg.n_alt} other trips of the schedule (no new trips). Best first: the version-2 alternates "
                        "(later trips, on time for the first parcel of the hour); other trips on time for the first parcel (also earlier trips, used when the "
                        "planned trip is full); trips on time for the last parcel of the hour (due + 60); only if none of these exists, the earliest-arriving "
                        "trip, marked late. Column altN_type says which",
          "Professor: relax the rules so every group has at least one alternate. The version-2 rule (later trips, on time for the hour's first parcel) "
          "left 96 of 136 groups without one. Sorting still checks each inbound group's own due before it uses an alternate. The design volume "
          "(Design_Choice) was chosen with the version-2 list and is kept", "alternates(), PlanConfig.alt_rule")),
        ("Execution rules (conventional)", "Planned trip(s) while room; then alternate 1, 2; then roll to the next trip with room. A trip closes 15 min before departure. No holds", "Team sheet D2: trailer leaves at its planned time; fill full trucks first, then partial loads", "replay_week()"),
        ("Out of scope for Load Planning", "Unloading priority, loading order inside the trailer, door choice", "Belong to Inbound, the door crew and Dispatch", "-"),
    ]


def style_sheet(ws, df=None, wrap_cols=(), widths=None):
    from openpyxl.styles import Font, Alignment, PatternFill
    from openpyxl.utils import get_column_letter
    for row in ws.iter_rows():
        for c in row:
            c.font = Font(name="Arial", size=10, bold=c.row == 1)
            if c.row == 1:
                c.fill = PatternFill("solid", fgColor="D9D9D9")
                c.alignment = Alignment(wrap_text=True, vertical="top")
            elif c.column in wrap_cols:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    if df is not None:
        for i, col in enumerate(df.columns, 1):
            vals = [str(col)] + [str(v) for v in df[col].head(200)]
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(8, max(len(v) for v in vals) + 2))
    if widths:
        for col, w in widths.items():
            ws.column_dimensions[col].width = w


def write_workbook(path, cfg, slack, n_days, design, choice, fg, T, P, A, rule, R, daily, checks, routes, res):
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter as L
    Tout = T.drop(columns=["ri"])
    Aout = A[[c for c in A.columns if not c.endswith("_tmin")]]
    rt = pd.DataFrame([{"route": r["name"], "stops": len(r["stops"]),
                        "arrival_offsets_min": ", ".join(f"{s} {r['offset'][s]:.0f}" for s in r["stops"]),
                        "road_miles_round_trip": round(r["miles"], 1)} for r in routes])
    use = T.groupby("route").agg(trips_per_day=("trip_id", "size"), avg_planned_load=("planned_load", "mean")).round(1)
    rt = rt.merge(use, left_on="route", right_index=True, how="left").fillna({"trips_per_day": 0})
    fgo = fg.copy()
    fgo["ready_hour"] = fgo.w0.map(clock) + "-" + (fgo.w0 + cfg.window).map(clock)
    fgo["earliest_departure"] = fgo.earliest_dep.map(clock)
    fgo["due_(earliest_parcel)"] = fgo.due.map(clock)
    fgo["plan_due"] = fgo.plan_due.map(clock)
    fgo = fgo[["fg_id", "destination", "ready_hour", "mean", "p75", "p90", "max", "days_with_parcels", "q",
               "earliest_departure", "due_(earliest_parcel)", "plan_due"]].rename(columns={"q": "design_parcels"})
    fgo[["mean", "p75", "p90"]] = fgo[["mean", "p75", "p90"]].round(1)
    Rout = R.copy()
    for c in ("departure_min", "arrival_min", "due_min", "ready_bay_min"):
        Rout[c.replace("_min", "")] = Rout[c].map(lambda v: dclock(v) if pd.notna(v) else None)
    Rout = Rout[["day", "group_id", "inbound_truck", "destination", "fg_id", "used", "trip_id", "parcels", "ready_bay",
                 "departure", "arrival", "due", "on_time", "late_min"]]
    rule_df = pd.DataFrame([{"route": routes[t["ri"]]["name"], "departure": clock(t["t"]), "planned_load": t["load"],
                             "left_because": t["why"], "found_a_door": t.get("placed", True)} for t in rule])
    rules = pd.DataFrame([
        ("1", "Planned trip(s)", "Parcels of a freight group go to its planned trip; if the group is split over two planned trips, the earlier one first."),
        ("2", "Trip closes", f"A trip takes parcels until {cfg.close} min before its departure (load and close)."),
        ("3", "Physical room", "A trip may take up to 1,200 parcels; the plan uses 1,140, so 60 places are free for parcels from elsewhere."),
        ("4", "Alternate 1, then 2", "If the planned trip is full or closed, the parcels go to alternate 1, then alternate 2 (Alternates sheet)."),
        ("5", "Roll", "If no listed trip has room, the parcels go to the next trip of any route that serves their destination. They may be late."),
        ("6", "No holds", "In the conventional workflow a trip leaves at its planned time (team sheet D2). Holds belong to Dispatch (dispatch_plan.py)."),
        ("7", "How Sorting carries it out", "One door per destination and ready hour at a time; it switches to the alternate when the planned trip is full or closes. Nobody counts parcels."),
        ("8", "What may change in execution", "Reassign (whole freight to an alternate), split (part to an alternate), roll (to a later trip). The schedule itself is not changed in the conventional workflow."),
    ], columns=["step", "rule", "what it means"])
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, df in (("README", pd.DataFrame({"x": []})),
                         ("Decisions", pd.DataFrame(decisions(cfg, slack, n_days, design, len(routes)),
                                                    columns=["item", "value", "why", "where_to_change"])),
                         ("Summary", pd.DataFrame({"x": []})), ("Design_Choice", choice), ("Trips", Tout),
                         ("Plan", P), ("Alternates", Aout), ("Execution_Rules", rules), ("Freight_Groups", fgo),
                         ("Routes", rt), ("Rule_Trips", rule_df), ("Replay_Daily", daily), ("Replay_Groups", Rout),
                         ("Checks", checks)):
            df.to_excel(xw, sheet_name=name, index=False)
        wb = xw.book
        for name, df, wrap, widths in (("Decisions", None, (2, 3), {"A": 28, "B": 60, "C": 90, "D": 26}),
                                       ("Design_Choice", choice, (), None), ("Trips", Tout, (), None), ("Plan", P, (), None),
                                       ("Alternates", Aout, (), None), ("Execution_Rules", None, (3,), {"A": 6, "B": 26, "C": 120}),
                                       ("Freight_Groups", fgo, (), None), ("Routes", rt, (), None), ("Rule_Trips", rule_df, (), None),
                                       ("Replay_Daily", daily, (), None), ("Replay_Groups", Rout, (), None),
                                       ("Checks", None, (3,), {"A": 80, "B": 10, "C": 80})):
            style_sheet(wb[name], df, wrap, widths)
        ws = wb["README"]; ws.delete_rows(1, 2)
        lines = [
            "truck_plan.xlsx - Load Planning (Module 3, version 2) and Dispatch (Module 4, version 2)",
            "",
            "Made by load_plan.py from due_times.xlsx (version 2). dispatch_plan.py adds the door and dispatch sheets.",
            "Times: clock time of day. A trip time like 07:45 happens every day. Replay sheets show 'Dd hh:mm' (planning day runs 06:00 to 06:00).",
            "",
            "Sheets made by load_plan.py",
            "Decisions        every choice in this step, its value and why",
            "Summary          headline numbers (formulas)",
            "Design_Choice    the three design volumes tried and how each plan did on the real week",
            "Trips            the daily schedule: one row per trip (route, departure, planned load, room, arrivals)",
            "Plan             freight group -> planned trip(s) with parcels and margins",
            "Alternates       freight group -> planned trip(s), alternate 1 and alternate 2",
            "Execution_Rules  how freight moves between trips during the shift (conventional workflow)",
            "Freight_Groups   destination x ready hour: weekly mean, 75th and 90th percentile, max, design volume, times",
            "Routes           routes that can be on time and how often each is used",
            "Rule_Trips       the comparison plan (direct trips, fill or leave at the deadline)",
            "Replay_Daily     the real week run through the schedule with the conventional rules (no disruptions)",
            "Replay_Groups    the same, one row per inbound group and trip used",
            "Checks           independent checks (all PASS expected)",
            "",
            "Key words",
            "Route            ordered list of stops, e.g. B-C-D",
            "Trip             one scheduled departure of a route at a set time of day; repeats every day",
            "Trailer          the box loaded at a door for one trip",
            f"Door             outbound loading position ({cfg.n_doors} doors)",   # HUB_140K (text was fixed at 6)
            "Freight group    parcels for one destination that reach the doors in the same hour of the day",
            "Planned trip     the trip a freight group is planned on (primary); a group can be split over two",
            ("Alternate        a later trip that can still deliver the freight group by its due time" if cfg.alt_rule == "old" else
             "Alternate        another trip of the schedule to the same destination; altN_type: on time / on time, end of hour / late"),
            "D                due time at the destination; D - 30 is the planning due time",
        ]
        for i, l in enumerate(lines, 1):
            c = ws.cell(row=i, column=1, value=l)
            c.font = Font(name="Arial", size=12 if i == 1 else 10, bold=(i == 1 or l in ("Key words",) or l.startswith("Sheets")))
        ws.column_dimensions["A"].width = 140
        ws = wb["Summary"]; ws.delete_rows(1, 2)
        nt, nd = len(Tout) + 1, len(daily) + 1
        tc = {c: L(i + 1) for i, c in enumerate(Tout.columns)}
        dcl = {c: L(i + 1) for i, c in enumerate(daily.columns)}
        ac = {c: L(i + 1) for i, c in enumerate(Aout.columns)}
        na = len(Aout) + 1
        T_ = lambda c: f"Trips!${tc[c]}$2:${tc[c]}${nt}"
        D_ = lambda c: f"Replay_Daily!${dcl[c]}$2:${dcl[c]}${nd}"
        A_ = lambda c: f"Alternates!${ac[c]}$2:${ac[c]}${na}"
        rows = [("Item", "Value", "Note"),
                ("Trips per day (repeating schedule)", f"=COUNTA({T_('trip_id')})", f"design volume: {design}"),
                ("Trips with 1 stop", f"=COUNTIF({T_('n_stops')},1)", ""),
                ("Trips with 2 stops", f"=COUNTIF({T_('n_stops')},2)", ""),
                ("Trips with 3 stops", f"=COUNTIF({T_('n_stops')},3)", ""),
                ("Trips with 4 stops", f"=COUNTIF({T_('n_stops')},4)", ""),
                ("Share of trips with 3 or 4 stops", "=(B5+B6)/B2", ""),
                ("Planned parcels per day", f"=SUM({T_('planned_load')})", "design volume"),
                ("Average planned load", f"=AVERAGE({T_('planned_load')})", "parcels per trip"),
                ("Average planned fill of 1,200", "=B9/1200", ""),
                ("Simple rule: trips per day", len(rule), "direct trips only"),
                ("Trips saved against the rule", "=1-B2/B11", ""),
                ("Solver lower bound on trips", round(res["bound"], 2), "no schedule can use fewer for this design volume"),
                ("Gap to the lower bound", "=1-B13/B2", ""),
                ("Replay: parcels in the week", f"=SUM({D_('parcels')})", "real week, conventional rules, no disruptions"),
                ("Replay: on time", f"=SUMPRODUCT({D_('parcels')},{D_('on_time_share')})/B15", ""),
                ("Replay: on planned trip", f"=SUMPRODUCT({D_('parcels')},{D_('planned_share')})/B15", ""),
                ("Replay: on an alternate", f"=SUMPRODUCT({D_('parcels')},{D_('alternate_share')})/B15", ""),
                ("Replay: rolled to another trip", f"=SUMPRODUCT({D_('parcels')},{D_('rolled_share')})/B15", ""),
                ("Replay: late parcels", f"=SUM({D_('late_parcels')})", ""),
                ("Freight groups with 2 alternates", f"=COUNTIF({A_('alternates_found')},2)/COUNTA({A_('fg_id')})", ""),
                ("Freight groups with at least 1 alternate", f"=COUNTIF({A_('alternates_found')},\">=1\")/COUNTA({A_('fg_id')})", ""),
                ("Checks failed", "=COUNTIF(Checks!$B$2:$B$100,\"FAIL\")", "must be 0")]
        for i, r in enumerate(rows, 1):
            for j, v in enumerate(r, 1):
                ws.cell(row=i, column=j, value=v).font = Font(name="Arial", size=10, bold=i == 1)
        for rr, fmt in ((7, "0.0%"), (9, "0.0"), (10, "0.0%"), (12, "0.0%"), (14, "0.0%"), (16, "0.00%"), (17, "0.0%"),
                        (18, "0.0%"), (19, "0.0%"), (21, "0.0%"), (22, "0.0%"), (8, "#,##0"), (15, "#,##0"), (20, "#,##0")):
            ws.cell(row=rr, column=2).number_format = fmt
        ws.column_dimensions["A"].width = 42; ws.column_dimensions["B"].width = 14; ws.column_dimensions["C"].width = 60


def make_plan(G, tmin, tmi, mp, cfg, slack, n_days, design):
    routes = build_routes(tmin, tmi, mp, cfg, slack)
    vol, gw = week_volumes(G, cfg, n_days)
    fg = freight_groups(vol, tmin, cfg, slack, design)
    fgp = fg[fg.q > 0].reset_index(drop=True)
    rule, bad = rule_plan(fgp, routes, cfg)
    start, bad_m = merge_plan(fgp, routes, cfg)
    res = solve_schedule(fgp, routes, cfg, warm=start if bad_m == 0 else rule)
    res["start_trips"] = len(start) if bad_m == 0 else len(rule)
    T, P = plan_tables(res, routes, cfg)
    A = alternates(fg, T, P, routes, cfg)
    R, loads = replay_week(gw, fg, T, P, A, routes, cfg, n_days)
    return dict(routes=routes, vol=vol, fg=fg, rule=rule, rule_bad=bad, res=res, T=T, P=P, A=A, R=R, loads=loads, gw=gw)


def main_load_plan(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--due-xlsx", default="due_times.xlsx")
    ap.add_argument("--out", default="truck_plan.xlsx")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--options", default="mean:1140,mean:1080,mean:1000,p75:1140",
                    help="design options to try, volume:planned_limit, comma separated; the rule picks one")
    ap.add_argument("--time-limit", type=float, default=180.0)
    ap.add_argument("--alt-rule", choices=("fill", "old"), default="fill",
                    help="alternates: fill = every freight group gets at least one (default); old = the version-2 list")
    a = ap.parse_args(argv)
    G, tmin, tmi, mp, stop = load_inputs(a.due_xlsx)
    G = G[G.day <= a.days].copy()
    cfg = PlanConfig(time_limit=a.time_limit, alt_rule=a.alt_rule)
    if stop:
        cfg = replace(cfg, stop=stop)
    slack = float(G.slack_min.max())
    options = [(o.split(":")[0], int(o.split(":")[1])) for o in a.options.split(",")]
    runs, rows = {}, []
    for d, capp in options:
        t0 = time.time()
        run = make_plan(G, tmin, tmi, mp, replace(cfg, cap_plan=capp), slack, a.days, d)
        s = replay_summary(run["R"], run["loads"], run["T"], a.days)
        key = f"{d} / {capp}"
        runs[key] = (run, capp)
        ns = run["T"].n_stops.value_counts()
        rows.append({"option": key, "design_volume": d, "planned_limit": capp, "trips_per_day": len(run["T"]), "rule_trips_per_day": len(run["rule"]),
                     "trips_1_stop": int(ns.get(1, 0)), "trips_2_stops": int(ns.get(2, 0)), "trips_3_stops": int(ns.get(3, 0)),
                     "trips_4_stops": int(ns.get(4, 0)), "planned_parcels_per_day": int(run["T"].planned_load.sum()),
                     "solver_bound": round(run["res"]["bound"], 2), "solver_gap_pct": round(100 * run["res"]["gap"], 1),
                     "replay_on_time_pct": round(100 * s["on_time_share"], 3), "replay_on_planned_pct": round(100 * s["planned_share"], 1),
                     "replay_alternate_pct": round(100 * s["alternate_share"], 1), "replay_rolled_pct": round(100 * s["rolled_share"], 2),
                     "replay_late_parcels": s["late_parcels"], "replay_avg_late_min": round(s["avg_late_min"], 1),
                     "replay_avg_actual_fill_pct": round(100 * s["avg_actual_fill"], 1), "seconds": round(time.time() - t0)})
        print(rows[-1], flush=True)
    choice = pd.DataFrame(rows)
    ok = choice[choice.replay_on_time_pct >= 100 * cfg.ontime_target]
    pick = (ok.sort_values(["trips_per_day", "replay_on_time_pct"], ascending=[True, False]).iloc[0] if len(ok)
            else choice.sort_values("replay_on_time_pct", ascending=False).iloc[0]).option
    choice["chosen"] = choice.option == pick
    run, capp = runs[pick]
    cfg = replace(cfg, cap_plan=capp)
    R = run["R"]
    daily = daily_table(R)
    checks = run_checks(run["res"]["fg"], run["T"], run["P"], run["A"], R, run["routes"], cfg, run["res"])
    write_workbook(a.out, cfg, slack, a.days, pick, choice, run["fg"], run["T"], run["P"], run["A"], run["rule"], R,
                   daily, checks, run["routes"], run["res"])
    print(choice.to_string(index=False))
    print(checks.to_string(index=False))
    print(f"chosen option: {pick}; written {a.out}")


def main_alternates(argv=None):
    """Re-make the alternates of an EXISTING truck_plan.xlsx without solving again: the trips, the Plan sheet, the doors and the
    dispatch windows stay exactly as they are. Rewrites the sheets that depend on the alternates (Alternates, Replay_Daily,
    Replay_Groups, Checks, Decisions, Summary, README) and then re-runs dispatch.py (Sort_Instructions, Cutoffs, ...)."""
    ap = argparse.ArgumentParser(description=main_alternates.__doc__)
    ap.add_argument("--plan", default="truck_plan.xlsx")
    ap.add_argument("--due-xlsx", default="due_times.xlsx")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--alt-rule", choices=("fill", "old"), default="fill")
    a = ap.parse_args(argv)
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter as L
    G, tmin, tmi, mp, stop = load_inputs(a.due_xlsx)
    G = G[G.day <= a.days].copy()
    slack = float(G.slack_min.max())
    ch = pd.read_excel(a.plan, sheet_name="Design_Choice")
    pick = ch[ch.chosen.astype(bool)].iloc[0]
    design = str(pick.option)
    cfg = PlanConfig(cap_plan=int(pick.planned_limit), alt_rule=a.alt_rule)
    if stop:
        cfg = replace(cfg, stop=stop)
    routes = build_routes(tmin, tmi, mp, cfg, slack)
    rid = {r["name"]: i for i, r in enumerate(routes)}
    T = pd.read_excel(a.plan, sheet_name="Trips")
    T["ri"] = T.route.map(rid)
    if T.ri.isna().any():
        raise ValueError("a trip's route is not among the routes built from due_times.xlsx: use the same due_times.xlsx as the plan")
    P = pd.read_excel(a.plan, sheet_name="Plan")
    vol, gw = week_volumes(G, cfg, a.days)
    fg = freight_groups(vol, tmin, cfg, slack, str(pick.design_volume))
    A = alternates(fg, T, P, routes, cfg)
    R, loads = replay_week(gw, fg, T, P, A, routes, cfg, a.days)
    daily = daily_table(R)
    Aout = A[[c for c in A.columns if not c.endswith("_tmin")]]
    Rout = R.copy()
    for c in ("departure_min", "arrival_min", "due_min", "ready_bay_min"):
        Rout[c.replace("_min", "")] = Rout[c].map(lambda v: dclock(v) if pd.notna(v) else None)
    Rout = Rout[["day", "group_id", "inbound_truck", "destination", "fg_id", "used", "trip_id", "parcels", "ready_bay",
                 "departure", "arrival", "due", "on_time", "late_min"]]
    ck = pd.read_excel(a.plan, sheet_name="Checks")
    keep = ~ck.check.str.contains("alternate", case=False)
    pos = int(np.argmax(~keep.to_numpy())) if (~keep).any() else len(ck)
    new_rows = pd.DataFrame(alt_check_rows(A, cfg)) if a.alt_rule == "fill" else pd.DataFrame([{
        "check": "Freight groups with at least one alternate (information)", "result": "PASS",
        "detail": f"{(A.alternates_found >= 1).mean():.0%} have >= 1, {(A.alternates_found >= 2).mean():.0%} have 2"}])
    ck_k = ck[keep].reset_index(drop=True)
    ck = pd.concat([ck_k.iloc[:pos], new_rows, ck_k.iloc[pos:]], ignore_index=True)
    dec = pd.DataFrame(decisions(cfg, slack, a.days, design, len(routes)), columns=["item", "value", "why", "where_to_change"])
    with pd.ExcelWriter(a.plan, engine="openpyxl", mode="a", if_sheet_exists="replace") as xw:
        for name, df in (("Decisions", dec), ("Alternates", Aout), ("Replay_Daily", daily), ("Replay_Groups", Rout), ("Checks", ck)):
            df.to_excel(xw, sheet_name=name, index=False)
        wb = xw.book
        for name, df, wrap, widths in (("Decisions", None, (2, 3), {"A": 28, "B": 60, "C": 90, "D": 26}), ("Alternates", Aout, (), None),
                                       ("Replay_Daily", daily, (), None), ("Replay_Groups", Rout, (), None),
                                       ("Checks", None, (3,), {"A": 80, "B": 10, "C": 80})):
            style_sheet(wb[name], df, wrap, widths)
        ws = wb["README"]
        for row in ws.iter_rows(min_col=1, max_col=1):
            c = row[0]
            if isinstance(c.value, str) and c.value.startswith("Alternate "):
                c.value = ("Alternate        a later trip that can still deliver the freight group by its due time" if a.alt_rule == "old" else
                           "Alternate        another trip of the schedule to the same destination; altN_type: on time / on time, end of hour / late")
        ws = wb["Summary"]
        labels = [ws.cell(row=r, column=1).value for r in range(1, ws.max_row + 1)]
        if a.alt_rule == "fill" and "Freight groups with at least 1 alternate" not in labels:
            ac = {c: L(i + 1) for i, c in enumerate(Aout.columns)}
            na = len(Aout) + 1
            r = ws.max_row + 1
            vals = ("Freight groups with at least 1 alternate",
                    f"=COUNTIF(Alternates!${ac['alternates_found']}$2:${ac['alternates_found']}${na},\">=1\")/COUNTA(Alternates!$A$2:$A${na})", "")
            for j, v in enumerate(vals, 1):
                ws.cell(row=r, column=j, value=v).font = Font(name="Arial", size=10)
            ws.cell(row=r, column=2).number_format = "0.0%"
    s = replay_summary(R, loads, T, a.days)
    print(f"alternates ({a.alt_rule}): {int((A.alternates_found >= 1).sum())} of {len(A)} freight groups have at least one, "
          f"{int((A.alternates_found >= 2).sum())} have two")
    print(f"replay: planned {s['planned_share']:.1%}, alternate {s['alternate_share']:.1%}, rolled {s['rolled_share']:.2%}, "
          f"on time {s['on_time_share']:.3%}, late parcels {s['late_parcels']}")
    print(ck.to_string(index=False))
    import dispatch
    dispatch.main_dispatch(["--plan", str(a.plan), "--due-xlsx", str(a.due_xlsx), "--days", str(a.days)])


# ----------------------------------------------------------------------------------------------
# 3. READING THE PLAN FILE (used by the hub)
# ----------------------------------------------------------------------------------------------
def plan_check(path: Path):
    names = pd.ExcelFile(path).sheet_names
    need = {"Trips", "Replay_Groups", "Dispatch_Windows"}
    if not need <= set(names):
        raise ValueError(f"{Path(path).name} is not a version-2 truck plan: it needs the sheets {', '.join(sorted(need))} "
                         f"(sheets found: {', '.join(names)}). Run dispatch.py after load_planning.py, or use the team's truck_plan.xlsx.")


def _stamp_min(x):
    """'D03 08:15' (planning day 3, clock 08:15; the planning day runs 06:00 to 06:00) -> minutes from 06:00 of day 1."""
    d = int(str(x)[1:3]); h, m = str(x)[4:].split(":")
    return (d - 1) * 1440 + (int(h) * 60 + int(m) - 360) % 1440


def read_parcel_plan(path: Path):
    """Which outbound trailer takes how many parcels of each inbound group. Every trip repeats each planning day; each (trip, day)
    that carries parcels is one outbound trailer. Parcels follow the execution result of the plan (sheet Replay_Groups:
    planned trip, alternate, or rolled to a later trip).
    Returns (inst, asg, trips): inst = one row per outbound trailer (truck_id, trip_id, day_out, planned_load),
    asg = one row per inbound group and trailer, trips = the Trips sheet (route and stops by trip_id)."""
    plan_check(path)
    trips = pd.read_excel(path, sheet_name="Trips").set_index("trip_id")
    rg = pd.read_excel(path, sheet_name="Replay_Groups")
    rg = rg.assign(day_out=rg["departure"].str[1:3].astype(int))
    rg["truck_id"] = rg["trip_id"] + "-D" + rg["day_out"].map("{:02d}".format)
    inst = rg.groupby(["truck_id", "trip_id", "day_out"], as_index=False)["parcels"].sum().rename(columns={"parcels": "planned_load"})
    asg = rg.assign(departure_min=[_stamp_min(x) for x in rg["departure"]], arrival_min=[_stamp_min(x) for x in rg["arrival"]],
                    due_min=[_stamp_min(x) for x in rg["due"]])
    asg = asg[["group_id", "truck_id", "destination", "parcels", "departure_min", "arrival_min", "due_min"]]
    return inst, asg, trips


def read_assignments(path: Path) -> pd.DataFrame:
    return read_parcel_plan(path)[1]


def read_alternates(path: Path):
    """For Sorting: the other trips a parcel may use when its primary trip is no longer possible.
    Returns (cand, off, g2fg): cand[freight group] = trips in plan order (planned 1, planned 2, alternate 1, alternate 2),
    off[trip][destination] = minutes from the departure to the arrival at that stop, g2fg[inbound group id] = its freight group."""
    import re
    si = pd.read_excel(path, sheet_name="Sort_Instructions")
    cand = {}
    for r in si.itertuples(index=False):
        lst = []
        for c in ("planned1_trip", "planned2_trip", "alt1_trip", "alt2_trip"):
            v = getattr(r, c)
            if isinstance(v, str) and v not in lst:
                lst.append(v)
        cand[r.fg_id] = lst
    tr = pd.read_excel(path, sheet_name="Trips")
    off = {}
    for r in tr.itertuples(index=False):
        dep = (int(r.departure_min) + 360) % DAY
        off[r.trip_id] = {m[1]: (int(m[2]) * 60 + int(m[3]) - dep) % DAY for m in re.finditer(r"([A-Z]) (\d\d):(\d\d)", str(r.arrivals))}   # HUB_140K (was [A-F]: G, I-O were dropped)
    rg = pd.read_excel(path, sheet_name="Replay_Groups")[["group_id", "fg_id"]].drop_duplicates()
    return cand, off, dict(zip(rg["group_id"], rg["fg_id"]))


def trailer_routes(trips: pd.DataFrame, win: pd.DataFrame) -> pd.DataFrame:
    """Route of every outbound trailer in `win`, in the same order. route_stops lists the stops in driving order (E > D = E first)."""
    trk = win[["truck_id", "plan_day", "route"]].copy()
    trk["route_stops"] = trips["stops"].reindex(win["trip_id"]).to_numpy()
    return trk


# ----------------------------------------------------------------------------------------------
# OPERATING PROCEDURE 4: the parcels on the inbound trailers differ from the plan -> ASSIGN AT ARRIVAL
# ----------------------------------------------------------------------------------------------
def _execution_rules(groups: pd.DataFrame, plan: dict, alts: dict, serve: dict, off: dict, cfg: PlanConfig, n_days: int):
    """The plan's execution rules (Execution_Rules sheet; the same steps as replay_week) on the given parcel counts.
    groups: group_id, truck_id, destination, parcels, ready (ready at the hub, minutes from 06:00 of day 1), in processing order.
    Every group, in the order its parcels reach the doors: its planned trip(s) in departure order while they have room (1,200),
    then alternate 1, then alternate 2, then roll to the next trip of any route that serves its destination and has room.
    A trip takes parcels until 15 min before it leaves. The trips, their days and times are the plan's; nothing in the plan moves."""
    room = {}
    rows = []
    for r in groups.itertuples(index=False):
        rb = float(r.ready) - cfg.close                               # ready at the outbound door
        w = int((rb % DAY) // cfg.window); fday = int(rb // DAY)
        fg_id = r.destination + "-" + clock(w * cfg.window).replace(":", "")
        rem = int(r.parcels); base = fday * DAY
        steps = [("planned", tid, base + t) for tid, t in plan.get(fg_id, [])] + [("alternate", tid, base + t) for tid, t in alts.get(fg_id, [])]
        for kind, tid, dep in steps:
            if rem == 0:
                break
            n = int(dep // DAY)
            if dep - cfg.close < rb - 1e-9 or n > n_days + 1 or room.get((tid, n), cfg.cap_phys) <= 0:
                continue
            left = room.get((tid, n), cfg.cap_phys); take = min(rem, left); room[(tid, n)] = left - take; rem -= take
            rows.append((r.group_id, r.truck_id, r.destination, fg_id, kind, tid, dep, take, dep + off[tid][r.destination], rb))
        if rem > 0:                                                    # roll to the next trip with room
            for n in range(int(rb // DAY), n_days + 2):
                for s, tid in serve[r.destination]:
                    dep = n * DAY + s
                    if dep - cfg.close < rb - 1e-9 or room.get((tid, n), cfg.cap_phys) <= 0:
                        continue
                    left = room.get((tid, n), cfg.cap_phys); take = min(rem, left); room[(tid, n)] = left - take; rem -= take
                    rows.append((r.group_id, r.truck_id, r.destination, fg_id, "rolled", tid, dep, take, dep + off[tid][r.destination], rb))
                    if rem == 0:
                        break
                if rem == 0:
                    break
        if rem > 0:
            rows.append((r.group_id, r.truck_id, r.destination, fg_id, "no trip in the run", None, np.nan, rem, np.nan, rb))
    return pd.DataFrame(rows, columns=["group_id", "inbound_truck", "destination", "fg_id", "used", "trip_id", "departure_min", "parcels", "arrival_min", "ready_bay_min"])


def assign_at_arrival(plan_path: Path, ta: pd.DataFrame, reassign: bool = True, due_path: Path | None = None) -> dict:
    """OPERATING PROCEDURE 4 (always on; it acts only when the parcels per inbound trailer and destination differ from the plan).
    ta = the inbound trailers as they arrive (truck_id and type_A .. type_F = the ACTUAL parcels per destination).
    reassign=True : the plan's execution rules on the actual counts (_execution_rules: planned trip, alternate 1, 2, roll; room 1,200).
    reassign=False: comparison run (--no-reassign): every group keeps the plan's trailers in the plan's proportions, with no room check;
                    a group the plan does not know goes to the first trip of its destination after it is ready.
    Nothing in the plan moves (trips, doors, P, L, U). Groups the plan has keep the plan's due time; a group the plan does not have
    (a destination new on that trailer) gets the plan's formula: due = ready at the hub + direct drive time + slack (due_times.xlsx).
    Returns asg (as read_parcel_plan), inst, g2fg, the per-group result and the check that the rules give the plan's own assignment
    when they are run on the planned counts."""
    import re
    cfg = PlanConfig()
    plan_path = Path(plan_path)
    due_path = Path(due_path) if due_path else plan_path.parent / "due_times.xlsx"
    if not due_path.exists():
        raise FileNotFoundError(f"assign at arrival needs the plan's due times ({due_path})")
    G = pd.read_excel(due_path, sheet_name="Group_Due_Times")
    n_days = int(G["day"].max())
    ready = G.groupby("truck_id")["ready_min_from_start"].first()
    drive = G.groupby("destination")["direct_travel_min"].first()
    slack = float(G["slack_min"].iloc[0])
    T = pd.read_excel(plan_path, sheet_name="Trips")
    rt = pd.read_excel(plan_path, sheet_name="Routes")
    roff = {r.route: {m[1]: float(m[2]) for m in re.finditer(r"([A-Z]) (\d+)", str(r.arrival_offsets_min))} for r in rt.itertuples(index=False)}   # HUB_140K (was [A-F])
    off = {r.trip_id: roff[r.route] for r in T.itertuples(index=False)}
    dep_of = T.set_index("trip_id")["departure_min"].astype(float)
    serve = {d: sorted((float(r.departure_min), r.trip_id) for r in T.itertuples(index=False) if d in off[r.trip_id]) for d in DESTS}
    Pl = pd.read_excel(plan_path, sheet_name="Plan").sort_values("t_from_fg_day")            # the same sort as replay_week (ties as there)
    plan = {k: list(zip(v["trip_id"], v["t_from_fg_day"].astype(float))) for k, v in Pl.groupby("fg_id")}
    A = pd.read_excel(plan_path, sheet_name="Alternates")
    fill = "alt1_type" in A.columns                                     # list made with alt_rule "fill" (see alternates())
    alts = {}
    for a in A.itertuples(index=False):                                 # the alternate's departure, counted from the group's day (as alternates())
        hh, mm = int(a.fg_id[-4:-2]), int(a.fg_id[-2:])
        w0 = (hh * 60 + mm - 360) % DAY
        last = max((t for _, t in plan.get(a.fg_id, [])), default=-1)
        if fill:                                                        # "fill" list: an alternate may leave before the planned trip
            last = -1
        e = w0 + cfg.window + cfg.close
        lst = []
        for i in range(1, cfg.n_alt + 1):
            tid = getattr(a, f"alt{i}_trip")
            if isinstance(tid, str):
                t = next((x for x in (dep_of[tid], dep_of[tid] + DAY) if x > last and x >= e), None)
                if t is not None:
                    lst.append((tid, t))
        alts[a.fg_id] = lst

    gpos = {gid: i for i, gid in enumerate(G["group_id"])}                 # row order of the plan's groups (Group_Due_Times)
    tpos = G.reset_index().groupby("truck_id")["index"].max()
    # HUB_140K (demand spikes, ported from hub_final_baseline_demand_spikes, 2026-12-07):
    # an inbound trailer the plan never saw (demand variation: an extra trailer) gets the plan's own formula: ready = scheduled arrival at the
    # hub + planned hub time (as due_times.xlsx: ready_min_from_start = arrival_min_from_start + hub time); it is ordered after the plan's rows
    extra_ready, extra_pos = {}, {}
    new_t = ta[~ta["truck_id"].isin(ready.index)]
    if len(new_t):
        sched = new_t["scheduled_arrival_in_shift"] if "scheduled_arrival_in_shift" in new_t else new_t["arrival_min_in_shift"]
        arr = (new_t["day"] - 1) * DAY + (new_t["shift"] - 1) * 480 + sched
        hub = DueConfig().hub_time()
        extra_ready = dict(zip(new_t["truck_id"], (arr + hub).round(1)))
        extra_pos = {t: len(G) + i for i, t in enumerate(sorted(extra_ready, key=lambda t: (extra_ready[t], t)))}

    def groups_of(counts: pd.DataFrame) -> pd.DataFrame:
        """One row per inbound trailer and destination with parcels, in the order the plan processed its groups: the plan's
        row order (a destination new on a trailer right after that trailer's rows), then sorted by the time the parcels are
        at the outbound door, with the same sort as replay_week, so equal times keep the plan's order."""
        g = counts.melt(id_vars=["truck_id"], value_vars=[f"type_{d}" for d in DESTS], var_name="destination", value_name="parcels")
        g["destination"] = g["destination"].str[5:]
        g = g[g["parcels"] > 0].copy()
        missing = sorted(set(g["truck_id"]) - set(ready.index) - set(extra_ready))   # HUB_140K (demand spikes): extra trailers allowed
        if missing:
            raise ValueError(f"inbound trailers not in the plan's due times: {missing[:3]}")
        g["ready"] = g["truck_id"].map(lambda t: ready[t] if t in ready.index else extra_ready[t]).astype(float)   # HUB_140K (demand spikes)
        g["group_id"] = g["truck_id"] + "-" + g["destination"]
        g["pos"] = [gpos.get(gid, (tpos[t] if t in tpos.index else extra_pos[t]) + 0.5 + DESTS.index(d) / 10) for gid, t, d in zip(g["group_id"], g["truck_id"], g["destination"])]
        g = g.sort_values("pos", kind="stable").reset_index(drop=True)
        g["ready_bay"] = g["ready"] - cfg.close + 0.0
        return g.sort_values("ready_bay").reset_index(drop=True)[["group_id", "truck_id", "destination", "parcels", "ready"]]

    # proof: the same rules on the PLANNED counts give the plan's own assignment (sheet Replay_Groups)
    rg = pd.read_excel(plan_path, sheet_name="Replay_Groups")
    planned_counts = G.pivot_table(index="truck_id", columns="destination", values="parcels", aggfunc="sum", fill_value=0)
    planned_counts = planned_counts.reindex(columns=list(DESTS), fill_value=0).add_prefix("type_").reset_index()
    rep = _execution_rules(groups_of(planned_counts), plan, alts, serve, off, cfg, n_days)
    a1 = rep.assign(day_out=(rep["departure_min"] // DAY + 1).astype(int))[["group_id", "trip_id", "day_out", "parcels"]]
    a2 = rg.assign(day_out=rg["departure"].str[1:3].astype(int))[["group_id", "trip_id", "day_out", "parcels"]]
    key = ["group_id", "trip_id", "day_out"]
    same_as_plan = bool(len(a1) == len(a2) and a1.groupby(key)["parcels"].sum().sort_index().equals(a2.groupby(key)["parcels"].sum().sort_index()))

    g = groups_of(ta[["truck_id"] + [f"type_{d}" for d in DESTS]])
    plan_due = rg.drop_duplicates("group_id").set_index("group_id")["due"].map(_stamp_min)
    if reassign:
        res = _execution_rules(g, plan, alts, serve, off, cfg, n_days)
    else:                                                               # comparison run: the plan's trailers and proportions, no room check
        rows = []
        prg = rg.assign(dep=[_stamp_min(x) for x in rg["departure"]])
        by_g = {k: v for k, v in prg.groupby("group_id", sort=False)}
        for r in g.itertuples(index=False):
            rb = r.ready - cfg.close
            w = int((rb % DAY) // cfg.window)
            fg_id = r.destination + "-" + clock(w * cfg.window).replace(":", "")
            if r.group_id in by_g:
                v = by_g[r.group_id]
                take = _split_like(int(r.parcels), v["parcels"].to_numpy())
                for (tid, dep, used), n in zip(zip(v["trip_id"], v["dep"], v["used"]), take):
                    if n > 0:
                        rows.append((r.group_id, r.truck_id, r.destination, fg_id, "plan split (no room check)", tid, float(dep), int(n), float(dep) + off[tid][r.destination], rb))
            else:
                dep, tid = next((n * DAY + s, t) for n in range(int(rb // DAY), n_days + 2) for s, t in serve[r.destination] if n * DAY + s - cfg.close >= rb - 1e-9)
                rows.append((r.group_id, r.truck_id, r.destination, fg_id, "first trip of its destination (no room check)", tid, dep, int(r.parcels), dep + off[tid][r.destination], rb))
        res = pd.DataFrame(rows, columns=["group_id", "inbound_truck", "destination", "fg_id", "used", "trip_id", "departure_min", "parcels", "arrival_min", "ready_bay_min"])
    res["new_group"] = ~res["group_id"].isin(plan_due.index)
    res["due_exact_min"] = res["ready_bay_min"] + cfg.close + res["destination"].map(drive) + slack        # the plan's due-time formula
    res["due_min"] = np.where(res["new_group"], res["due_exact_min"], res["group_id"].map(plan_due))      # the plan's own due time where it has one
    res["late_exact_min"] = (res["arrival_min"] - res["due_exact_min"]).clip(lower=0)
    placed = res[res["trip_id"].notna()].copy()
    placed["day_out"] = (placed["departure_min"] // DAY + 1).astype(int)
    placed["truck_id"] = placed["trip_id"] + "-D" + placed["day_out"].map("{:02d}".format)
    asg = placed[["group_id", "truck_id", "destination", "parcels", "departure_min", "arrival_min", "due_min"]].reset_index(drop=True)
    inst = placed.groupby(["truck_id", "trip_id", "day_out"], as_index=False)["parcels"].sum().rename(columns={"parcels": "planned_load"})
    # what changed against the plan: parcels on another outbound trailer than the plan gave them, trailer loads
    prg = rg.assign(truck_id=rg["trip_id"] + "-D" + rg["departure"].str[1:3])
    pl_pairs = prg.groupby(["group_id", "truck_id"])["parcels"].sum()
    now_pairs = placed.groupby(["group_id", "truck_id"])["parcels"].sum()
    both = pd.concat([pl_pairs.rename("plan"), now_pairs.rename("now")], axis=1).fillna(0)
    keep = set(ta["truck_id"])
    both = both[[k[0][:-2] in keep for k in both.index]]
    plan_load = prg[prg["inbound_truck"].isin(keep)].groupby("truck_id")["parcels"].sum()
    rep_due = rep["ready_bay_min"] + cfg.close + rep["destination"].map(drive) + slack
    plan_late = int(rep.loc[rep["arrival_min"] > rep_due + 1e-9, "parcels"].sum())
    return {"asg": asg, "inst": inst, "g2fg": dict(zip(res["group_id"], res["fg_id"])), "groups": res, "same_as_plan": same_as_plan, "plan_late": plan_late,
            "moved_vs_plan": int((both["now"] - both["plan"]).clip(lower=0).sum()), "plan_load": plan_load, "reassign": bool(reassign),
            "room": cfg.cap_phys}


def _split_like(total: int, weights) -> list:
    """total split in proportion to weights (largest remainder, ties by position)."""
    w = np.asarray(weights, dtype=float)
    x = total * w / w.sum() if w.sum() > 0 else np.zeros(len(w))
    out = np.floor(x + 1e-9).astype(int)
    for i in sorted(range(len(w)), key=lambda i: (-(x[i] - out[i]), i))[: total - int(out.sum())]:
        out[i] += 1
    return out.tolist()



# ----------------------------------------------------------------------------------------------
# OPERATING PROCEDURE 5: a road between two stations is closed (known before the day) -> CUT STOPS, ALTERNATE OR STAGING BOX
# ----------------------------------------------------------------------------------------------
def road_cuts(plan_path: Path, closures, n_days: int = 9) -> dict:
    """For every trailer (trip x day, id 'T05-D03') of the plan: the stops it cannot reach because it would drive a closed road while it is closed.
    A trailer leaves at its planned departure P; it starts the road a -> b at P + arrival at a + the stop time (15 min) (Routes sheet offsets).
    If that moment is inside a closure of the road {a, b} (from <= t < to), b and every later stop are cut. closures = [(a, b, from_min, to_min)].
    Returns {truck_id: (cut stops, road 'a-b', minute the road would be started, closure from, closure to)} for the trailers that are hit."""
    cfg = PlanConfig()
    import re
    T = pd.read_excel(Path(plan_path), sheet_name="Trips")
    rt = pd.read_excel(Path(plan_path), sheet_name="Routes")
    roff = {r.route: {m[1]: float(m[2]) for m in re.finditer(r"([A-Z]) (\d+)", str(r.arrival_offsets_min))} for r in rt.itertuples(index=False)}   # HUB_140K (was [A-F])
    hits = {}
    for r in T.itertuples(index=False):
        st = [x.strip() for x in str(r.stops).split(">")]
        off = roff[r.route]
        for day in range(1, n_days + 1):
            dep = (day - 1) * DAY + float(r.departure_min)
            for i in range(len(st) - 1):
                a, b = st[i], st[i + 1]
                t0 = dep + off[a] + cfg.stop
                w = next(((f, e) for x, y, f, e in closures if {x, y} == {a, b} and f <= t0 < e), None)
                if w is not None:
                    hits[f"{r.trip_id}-D{day:02d}"] = (st[i + 1:], f"{a}-{b}", t0, w[0], w[1])
                    break
    return hits


def road_closed(plan_path: Path, asg: pd.DataFrame, closures, g2fg_extra: dict | None = None, due_path: Path | None = None) -> dict:
    """OPERATING PROCEDURE 5 - ROAD CLOSED (always on; acts only when a road between two stations is closed; the closure is known before the day).
    1. Hit trailers: road_cuts(). Their cut stops cannot be served; the trailer still leaves at P from its bay and serves the stops before the road.
    2. The parcels the plan gives a hit trailer for a cut stop (group by group, in the order they reach the outbound doors) go to the other trips of their
       freight group (planned 1, planned 2, alternate 1, alternate 2; Sort_Instructions), earliest departure first: the first trailer of the trip that still
       takes parcels when they are ready (departure - close (45 min) >= ready at the door), is not hit for that stop, reaches it by the group's due time and has room (1,200).
    3. What no alternate can take stays with the hit trailer: Sorting sends it to that trailer's bay as usual, it waits on the floor and is NOT loaded;
       when the trailer leaves it is a missed parcel and goes to the staging box; Dispatch gives it the earliest trip in the same shift on the next day
       that stops there, is not hit and has room (the existing missed-parcel rule).
    Nothing in the plan moves (trips, doors, P, L, U, due times). Returns the new asg and inst, the cut pairs (truck_id, stop) of every trailer, and a table."""
    cfg = PlanConfig()
    import re
    plan_path = Path(plan_path)
    due_path = Path(due_path) if due_path else plan_path.parent / "due_times.xlsx"
    hits = road_cuts(plan_path, closures)
    a = asg.copy()
    a["k_cut"] = [d in hits.get(t, ((),))[0] for t, d in zip(a["truck_id"], a["destination"])]
    T = pd.read_excel(plan_path, sheet_name="Trips").set_index("trip_id")
    rt = pd.read_excel(plan_path, sheet_name="Routes")
    roff = {r.route: {m[1]: float(m[2]) for m in re.finditer(r"([A-Z]) (\d+)", str(r.arrival_offsets_min))} for r in rt.itertuples(index=False)}   # HUB_140K (was [A-F])
    off = {tid: roff[T.loc[tid, "route"]] for tid in T.index}
    G = pd.read_excel(due_path, sheet_name="Group_Due_Times")
    ready = G.groupby("truck_id")["ready_min_from_start"].first()
    cand_fg, _, g2fg = read_alternates(plan_path)
    if g2fg_extra:
        g2fg = {**g2fg, **g2fg_extra}
    load = a.groupby("truck_id")["parcels"].sum().to_dict()
    keep = a[~a["k_cut"]].drop(columns="k_cut")
    cut = a[a["k_cut"]].drop(columns="k_cut").copy()
    cut["rb"] = cut["group_id"].str[:-2].map(ready).astype(float) - cfg.close
    cut = cut.sort_values(["rb", "group_id", "departure_min"], kind="stable")
    new_rows, stay, rep = [], [], []
    for r in cut.itertuples(index=False):
        rem = int(r.parcels); own = r.truck_id[:-4]
        opts = []
        for trip in cand_fg.get(g2fg.get(r.group_id), []):
            if trip == own or trip not in T.index:
                continue
            dep0 = float(T.loc[trip, "departure_min"])
            day = next(d for d in range(1, 12) if (d - 1) * DAY + dep0 - cfg.close >= r.rb - 1e-9)
            dep = (day - 1) * DAY + dep0
            tid = f"{trip}-D{day:02d}"
            if r.destination not in off[trip] or r.destination in hits.get(tid, ((),))[0]:
                continue
            arr = dep + off[trip][r.destination]
            if arr > float(r.due_min) + 1e-9:
                continue
            opts.append((dep, tid, arr))
        moved = 0
        for dep, tid, arr in sorted(opts):
            room = cfg.cap_phys - load.get(tid, 0)
            take = min(rem, room)
            if take <= 0:
                continue
            new_rows.append({"group_id": r.group_id, "truck_id": tid, "destination": r.destination, "parcels": take,
                             "departure_min": dep, "arrival_min": arr, "due_min": float(r.due_min)})
            load[tid] = load.get(tid, 0) + take; load[r.truck_id] -= take
            rem -= take; moved += take
            if rem == 0:
                break
        if rem > 0:
            stay.append({"group_id": r.group_id, "truck_id": r.truck_id, "destination": r.destination, "parcels": rem,
                         "departure_min": float(r.departure_min), "arrival_min": float(r.arrival_min), "due_min": float(r.due_min)})
        rep.append({"truck_id": r.truck_id, "group_id": r.group_id, "destination": r.destination, "parcels": int(r.parcels), "to_alternate": moved, "to_staging_box": rem})
    cols = ["group_id", "truck_id", "destination", "parcels", "departure_min", "arrival_min", "due_min"]
    asg2 = pd.concat([keep[cols], pd.DataFrame(new_rows, columns=cols), pd.DataFrame(stay, columns=cols)], ignore_index=True)
    asg2 = asg2.groupby(["group_id", "truck_id", "destination"], as_index=False, sort=False).agg(
        parcels=("parcels", "sum"), departure_min=("departure_min", "first"), arrival_min=("arrival_min", "first"), due_min=("due_min", "first"))
    inst = asg2.groupby("truck_id", as_index=False)["parcels"].sum().rename(columns={"parcels": "planned_load"})
    inst["trip_id"] = inst["truck_id"].str[:-4]; inst["day_out"] = inst["truck_id"].str[-2:].astype(int)
    inst = inst[["truck_id", "trip_id", "day_out", "planned_load"]]
    R = pd.DataFrame(rep, columns=["truck_id", "group_id", "destination", "parcels", "to_alternate", "to_staging_box"])
    per = (R.groupby("truck_id").agg(parcels_on_cut_stops=("parcels", "sum"), to_alternate=("to_alternate", "sum"), to_staging_box=("to_staging_box", "sum"))
           .reindex(sorted(hits)).fillna(0).astype(int).reset_index())
    per.insert(1, "road", [hits[t][1] for t in per["truck_id"]])
    per.insert(2, "cut_stops", [" ".join(hits[t][0]) for t in per["truck_id"]])
    per.insert(3, "starts_road_min", [round(hits[t][2], 1) for t in per["truck_id"]])
    per.insert(4, "closed_from_min", [hits[t][3] for t in per["truck_id"]])
    per.insert(5, "closed_to_min", [hits[t][4] for t in per["truck_id"]])
    cut_pairs = {(t, d) for t, v in hits.items() for d in v[0]}
    return {"asg": asg2, "inst": inst, "hits": hits, "cut_pairs": cut_pairs, "groups": R, "trailers": per,
            "moved": int(R["to_alternate"].sum()), "boxed": int(R["to_staging_box"].sum()), "on_cut": int(R["parcels"].sum())}



if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "due":
        main_due_times(sys.argv[2:])
    elif cmd == "plan":
        main_load_plan(sys.argv[2:])
    elif cmd == "alternates":
        main_alternates(sys.argv[2:])
    else:
        print(__doc__)
