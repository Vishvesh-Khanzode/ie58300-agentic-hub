"""
dispatch.py  -  DISPATCH function of the hub: doors, dock / planned departure / hold limit of every trip, and the departure decision
==================================================================================================================================
  1. SETTINGS      hold limit, freeze time, hold cost (below).
  2. DOOR PLAN     which of the 22 outbound doors (HUB_140K, was 6) each trip uses, dock time, last-parcel time, P, L, U  -> sheets added to truck_plan.xlsx
                   (python dispatch.py --plan inputs/truck_plan.xlsx --due-xlsx inputs/due_times.xlsx; also run by hub.py --replan)
  3. HUB USE       read_windows(): dock / P / L / U of every outbound trailer (trip x day) for the hub;
                   depart_times(): when a trailer leaves = max(P, ready), never after U (the hold limit);
                   a FULL trailer (1,200 parcels loaded) leaves as soon as it is ready, even before P.

Needs load_planning.py (settings and helpers). Time convention: minutes from 06:00 on day 1.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import load_planning as lp

DAY = 1440
# HUB_140K (was {A..F -> 1..6}): 14 destinations, 22 doors. A-G home doors 1-7 (arm 1), I-O home doors 12-18 (arm 2);
# doors 8-11 and 19-22 have no home destination and take the overflow of their arm. ASSUMED, to be confirmed with Sorting.
HOME_DOOR = {d: (i + 1 if i < 7 else i + 5) for i, d in enumerate(lp.DESTS)}   # HUB_140K


ARM = {d: (1 if d <= 11 else 2) for d in range(1, 23)}       # HUB_140K (was doors 1-3 on arm 1, 4-6 on arm 2): doors 1-11 on arm 1, 12-22 on arm 2


HOLD_MAX = 30          # H, minutes


FREEZE = 15            # minutes before P


LAMBDA = 2.0           # hold cost per minute, in late-parcel units


CHANGE_MARGIN = 60.0   # cost units a re-plan must save (centralized workflow)


def decisions_table(cfg):
    return pd.DataFrame([
        ("Decision of Dispatch", "Hold or depart, for each trip, during the shift", "Professor: focus on the execution decision; take the schedule and door plan as given", "-"),
        ("Given to Dispatch", "Repeating trip schedule (Load Planning) and trip-to-door plan (made here before the week)", "Professor's suggestion: take destination-to-door assignment and a cyclic schedule as given", "-"),
        ("Out of scope", "Moving a trip to another door during the shift; changing routes or the schedule", "Stated explicitly (feedback: door reassignment in or out?)", "-"),
        ("Objective", f"min late parcels + lambda x hold minutes, lambda = {LAMBDA:g}", "Holding is no longer free: a hold must save enough parcels to pay for itself", "LAMBDA"),
        ("Hold cost lambda", f"{LAMBDA:g} late-parcel units per minute (ASSUMED)", f"A full {HOLD_MAX}-min hold must save at least {LAMBDA*HOLD_MAX:.0f} parcels (about 5% of a planned load of 1,140). To be tested at 0.5, 1, 2 and 4", "LAMBDA"),
        ("Max hold H", f"{HOLD_MAX} min", f"Equal to the planning buffer beta: every trip has L - P >= {cfg.beta:.0f}, so a hold up to H keeps the planned freight on time", "HOLD_MAX"),
        ("Hold limit U", "min(L, P + H, next dock at the same door - 10)", "Never late for freight on board, never longer than H, never blocks the next trailer", "windows()"),
        ("Freeze time", f"{FREEZE} min before P", "The hold decision is taken 15 min before P and can only end early. (SLACK_NEW: the planned last parcel is now P - 45, so loading has 30 min more before the freeze)", "FREEZE"),
        ("Change margin", f"A re-plan is adopted only if it saves >= {CHANGE_MARGIN:.0f} cost units or one trip", f"Changing Sorting's and the doors' instructions has a cost; never change for less than the largest hold Dispatch can do alone ({HOLD_MAX} x {LAMBDA:g})", "CHANGE_MARGIN"),
        ("Door plan", "Home door of the first stop if free, else a door on the same arm, else the other arm (small integer model, fewest moves away from home)", "Keeps a destination at the same door most of the day, which is easier for Sorting", "assign_doors()"),
        ("Door layout", "HUB_140K: doors 1-11 on outbound arm 1, 12-22 on arm 2; home doors A-G = 1-7, I-O = 12-18; 8-11 and 19-22 overflow (ASSUMED; was 1-3 / 4-6, A..F = 1..6)", "To be confirmed with Sorting", "HOME_DOOR, ARM"),
        ("Dock time", f"P - {cfg.block} min", f"Trailer docked {cfg.block} min before departure (PlanConfig: full trailer / loading speed = 1,200 / 10; was 60 min at 20 per minute)", "lp.PlanConfig"),
        ("Last parcel by", f"P - {cfg.close} min", "SLACK_NEW (was P - 15): leaves the loader 45 min + the 30-min hold window after the last parcel; measured p95 need is 75 min", "lp.PlanConfig.close"),
        ("Latest departure L", "min over planned freight on the trip of (due - drive time to its stop)", "Leaving after L makes planned freight late", "windows()"),
        ("Conventional workflow", "No holds: every trip leaves at P", "Team sheet D2", "-"),
        ("Centralized and agentic workflows", "Hold rule (Hold_Rule sheet) at the freeze time", "Chen and Schonfeld (2011): weigh freight gained against the cost of holding", "-"),
    ], columns=["item", "value", "why", "where_to_change"])


def assign_doors(T: pd.DataFrame, cfg):
    """Trip-to-door plan for the repeating day. Two trips conflict if their door blocks
    [P - dock window, P + 10) overlap anywhere on the 24-hour clock."""
    n = len(T)
    s = T.departure_min.to_numpy()
    first = T.route.str.split("-").str[0].to_numpy()
    doors = list(range(1, cfg.n_doors + 1))
    var = [(k, d) for k in range(n) for d in doors]
    cost = []
    for k, d in var:
        home = HOME_DOOR[first[k]]
        cost.append(0.0 if d == home else (1.0 if ARM[d] == ARM[home] else 2.0))
    rows, cols, vals, rlo, rhi = [], [], [], [], []
    r = 0
    for k in range(n):                                   # one door per trip
        for d in doors:
            rows.append(r); cols.append(var.index((k, d))); vals.append(1.0)
        rlo.append(1.0); rhi.append(1.0); r += 1
    for i in range(n):                                   # no overlap on a door
        for j in range(i + 1, n):
            gap = abs(s[i] - s[j]) % DAY
            gap = min(gap, DAY - gap)
            if gap < cfg.door_window:
                for d in doors:
                    rows += [r, r]; cols += [var.index((i, d)), var.index((j, d))]; vals += [1.0, 1.0]
                    rlo.append(-np.inf); rhi.append(1.0); r += 1
    x, *_ = lp._solve_mip(rows, cols, vals, rlo, rhi, cost, np.zeros(len(var)), np.ones(len(var)),
                          [True] * len(var), 60.0)
    door, why = [], []
    for k in range(n):
        d = next(dd for dd in doors if x[var.index((k, dd))] > 0.5)
        home = HOME_DOOR[first[k]]
        door.append(d)
        why.append("home door" if d == home else ("same arm" if ARM[d] == ARM[home] else "other arm"))
    T = T.copy()
    T["door"] = door
    T["arm"] = T.door.map(ARM)
    T["door_choice"] = why
    return T


def windows(T: pd.DataFrame, P: pd.DataFrame, cfg):
    T = T.copy()
    m = P.groupby("trip_id").margin_to_due_min.min()
    T["P_min"] = T.departure_min
    T["dock_min"] = T.P_min - cfg.block
    T["last_parcel_min"] = T.P_min - cfg.close
    T["L_min"] = T.P_min + T.trip_id.map(m)
    T = T.sort_values(["door", "P_min"])
    nxt = T.groupby("door").P_min.shift(-1)
    first = T.groupby("door").P_min.transform("min") + DAY          # wraps to the first trip of the next day
    T["next_dock_same_door_min"] = nxt.fillna(first) - cfg.block
    T["U_min"] = np.minimum.reduce([T.L_min, T.P_min + HOLD_MAX, T.next_dock_same_door_min - cfg.changeover])
    T["U_limited_by"] = np.select([T.U_min >= T.P_min + HOLD_MAX - 1e-6, T.U_min >= T.L_min - 1e-6],
                                  ["hold limit H", "due time (L)"], "next trailer at the door")
    T["margin_L_minus_P"] = (T.L_min - T.P_min).round(1)
    T["hold_room_U_minus_P"] = (T.U_min - T.P_min).round(1)
    for c in ("dock_min", "last_parcel_min", "P_min", "L_min", "U_min"):
        T[c.replace("_min", "")] = T[c].map(lp.clock)
    return T.sort_values("P_min")


def sort_tables(T, P, A, fg, cfg):
    door = T.set_index("trip_id").door
    last = T.set_index("trip_id").last_parcel_min
    rows = []
    for a in A.itertuples(index=False):
        pl = P[P.fg_id == a.fg_id].sort_values("t_from_fg_day")
        row = {"destination": a.destination, "ready_hour": a.ready_hour, "fg_id": a.fg_id, "design_parcels": a.design_parcels}
        for i in range(2):
            if i < len(pl):
                p = pl.iloc[i]
                row.update({f"planned{i+1}_trip": p.trip_id, f"planned{i+1}_door": int(door[p.trip_id]),
                            f"planned{i+1}_parcels": int(p.planned_parcels), f"planned{i+1}_last_parcel_by": lp.clock(last[p.trip_id])})
            else:
                row.update({f"planned{i+1}_trip": None, f"planned{i+1}_door": None, f"planned{i+1}_parcels": None,
                            f"planned{i+1}_last_parcel_by": None})
        for i in (1, 2):
            tid = getattr(a, f"alt{i}_trip")
            ok = isinstance(tid, str)
            row.update({f"alt{i}_trip": tid if ok else None, f"alt{i}_door": int(door[tid]) if ok else None,
                        f"alt{i}_last_parcel_by": lp.clock(last[tid]) if ok else None})
        rows.append(row)
    SI = pd.DataFrame(rows)
    # door grid: every 15 min, doors loading a trip for each destination
    grid = []
    for m in range(0, DAY, cfg.slot):
        row = {"time": lp.clock(m)}
        for d in lp.DESTS:
            ds = sorted({int(t.door) for t in T.itertuples(index=False)
                         if d in t.route.split("-") and ((m - t.dock_min) % DAY) < (t.P_min - cfg.close - t.dock_min)})
            row[d] = ", ".join(map(str, ds)) if ds else "wait"
        grid.append(row)
    DS = T.sort_values(["door", "P_min"])[["door", "arm", "trip_id", "route", "dock", "last_parcel", "P", "planned_load"]].copy()
    DS["takes_parcels_for"] = DS.route.str.replace("-", ", ")
    DS["door_free_at"] = (T.sort_values(["door", "P_min"]).P_min + cfg.changeover).map(lp.clock).values
    return SI, pd.DataFrame(grid), DS


def inbound_tables(T, P, A, fg, G, cfg):
    last = T.set_index("trip_id").last_parcel_min
    rows = []
    for a in A.itertuples(index=False):
        pl = P[P.fg_id == a.fg_id]
        f = fg.set_index("fg_id").loc[a.fg_id]
        # cutoff times measured from the start of the freight group's day (may pass midnight)
        planned = [t - cfg.close for t in pl.t_from_fg_day]
        alt = [getattr(a, f"alt{i}_tmin") - cfg.close for i in (1, 2) if isinstance(getattr(a, f"alt{i}_trip"), str)
               and getattr(a, f"alt{i}_type", "on time") == "on time"]     # last chance = on time for the whole hour (as version 2)
        cut_plan = max(planned) if planned else np.nan
        cut_last = max(planned + alt) if (planned or alt) else np.nan
        rows.append({"fg_id": a.fg_id, "destination": a.destination, "ready_hour": a.ready_hour,
                     "cutoff_on_plan": lp.clock(cut_plan) if not np.isnan(cut_plan) else None,
                     "minutes_after_hour_ends_plan": (cut_plan - (f.w0 + cfg.window)) if not np.isnan(cut_plan) else None,
                     "cutoff_last_chance": lp.clock(cut_last) if not np.isnan(cut_last) else None,
                     "minutes_after_hour_ends_last": (cut_last - (f.w0 + cfg.window)) if not np.isnan(cut_last) else None,
                     "_cut_plan": cut_plan, "_cut_last": cut_last})
    C = pd.DataFrame(rows)
    cp = C.set_index("fg_id")
    g = G.copy()
    g["ready_bay"] = g.ready_min_from_start - cfg.close
    g["w0"] = (g.ready_bay % DAY // cfg.window * cfg.window).astype(int)
    g["fg_id"] = g.destination + "-" + g.w0.map(lambda m: lp.clock(m).replace(":", ""))
    g["day0"] = (g.ready_bay // DAY) * DAY
    g["cut_plan_abs"] = g.day0 + g.fg_id.map(cp._cut_plan)
    g["cut_last_abs"] = g.day0 + g.fg_id.map(cp._cut_last)
    g["slack_plan"] = g.cut_plan_abs - g.ready_bay
    g["slack_last"] = g.cut_last_abs - g.ready_bay
    trk = g.sort_values("slack_plan").groupby("truck_id").agg(
        day=("day", "first"), arrival_min=("arrival_min_from_start", "first"), parcels=("parcels", "sum"),
        destinations=("destination", lambda s: "".join(sorted(s))), critical_destination=("destination", "first"),
        slack_to_plan_cutoff_min=("slack_plan", "min"), slack_to_last_chance_min=("slack_last", "min")).reset_index()
    trk["arrival"] = trk.arrival_min.map(lp.dclock)
    # SLACK_NEW (was a hard-coded arrival + 90): ready at the doors = arrival + planned hub time - load-and-close allowance
    trk["planned_ready_at_doors"] = (trk.arrival_min + lp.DueConfig().hub_time() - cfg.close).map(lp.dclock)
    trk = trk.sort_values("arrival_min")
    trk["priority_in_its_hour"] = trk.groupby(trk.arrival_min // 60).slack_to_plan_cutoff_min.rank(method="first").astype(int)
    trk = trk[["truck_id", "day", "arrival", "planned_ready_at_doors", "parcels", "destinations", "critical_destination",
               "slack_to_plan_cutoff_min", "slack_to_last_chance_min", "priority_in_its_hour"]]
    trk[["slack_to_plan_cutoff_min", "slack_to_last_chance_min"]] = trk[["slack_to_plan_cutoff_min", "slack_to_last_chance_min"]].round(1)
    return C.drop(columns=["_cut_plan", "_cut_last"]), trk


def hold_rule_table():
    return pd.DataFrame([
        ("1", "When", f"At the freeze time, {FREEZE} min before the planned departure P."),
        ("2", "Look at", "Parcels planned for this trip that are not yet at the door, with the time each is expected to reach the door (from Sorting / Inbound)."),
        ("3", "Count only parcels with no other on-time option", "A parcel that an alternate trip with room can still deliver on time is not counted: moving it costs nothing."),
        ("4", "Gain of holding h minutes", "G(h) = number of counted parcels expected at the door by P + h - 15."),
        ("5", "Choose", f"Hold h* minutes, the h in 0, 5, 10, ... up to U - P with the largest G(h) - {LAMBDA:g} x h. Hold only if that value is above 0."),
        ("6", "Stop early", "If the expected parcels arrive sooner, leave as soon as the last one is loaded (never before P)."),
        ("7", "Limit", "Never past U = min(L, P + 30, next dock at the same door - 10)."),
        ("8", "Conventional workflow", "h = 0 always (team sheet D2)."),
        ("9", "Example", "P = 10:00, U = 10:20. 80 parcels with no alternate are expected at 10:05. Hold 20 min: G = 80, cost 2 x 20 = 40, value 40 > 0, so hold until 10:20 (leave at 10:20 or earlier if loaded)."),
    ], columns=["step", "rule", "what it means"])


def door_chart(T, cfg, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(15, 4.4), dpi=110)
    for t in T.itertuples(index=False):
        for start, length, color in ((t.dock_min, cfg.block, "#3B6FB6"), (t.P_min, cfg.changeover, "#C9CED6")):
            a = start % DAY
            parts = [(a, min(length, DAY - a))] + ([(0, length - (DAY - a))] if a + length > DAY else [])
            for x0, w in parts:
                ax.barh(t.door, w / 60, left=x0 / 60, height=0.62, color=color, edgecolor="white", linewidth=1.2)
        ax.text((t.dock_min % DAY) / 60 + 0.05, t.door, t.route, va="center", ha="left", fontsize=6.5, color="white")
    ax.set_yticks(range(1, cfg.n_doors + 1))
    ax.set_yticklabels([f"Door {d} (arm {ARM[d]})" for d in range(1, cfg.n_doors + 1)], fontsize=8)
    ax.invert_yaxis()
    ax.set_xticks(range(0, 25, 2))
    ax.set_xticklabels([lp.clock(h * 60) for h in range(0, 25, 2)], fontsize=8)
    ax.set_xlim(0, 24)
    ax.grid(axis="x", color="#E5E7EB", linewidth=0.8); ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title("Door plan for every day (06:00 to 06:00). Blue = trailer at the door, ending at departure; grey = 10 min changeover. Label = route.",
                 fontsize=9, loc="left", color="#111827")
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def checks(T, SI, A, trk, G, cfg):
    out = []

    def add(n, ok, d=""):
        out.append({"check": n, "result": "PASS" if ok else "FAIL", "detail": d})

    add("Every trip has one door", T.door.notna().all() and T.door.between(1, cfg.n_doors).all(), f"trips {len(T)}")
    over = 0
    for d, q in T.groupby("door"):
        s = np.sort(q.P_min.to_numpy())
        gaps = np.diff(np.r_[s, s[0] + DAY]) if len(s) > 1 else np.array([DAY])
        over += int((gaps < cfg.door_window - 1e-9).sum())
    add(f"No two trailers overlap at a door, around the clock ({cfg.block} min docked + {cfg.changeover} min changeover)", over == 0, f"overlaps {over}")
    add(f"L - P >= {cfg.beta:.0f} min for every trip (buffer kept)", T.margin_L_minus_P.min() >= cfg.beta - 1e-6,
        f"smallest {T.margin_L_minus_P.min():.1f} min")
    add("P <= U <= L for every trip", bool(((T.U_min >= T.P_min - 1e-6) & (T.U_min <= T.L_min + 1e-6)).all()),
        f"smallest hold room {T.hold_room_U_minus_P.min():.1f} min")
    add("Every destination and ready hour with parcels has a sort instruction", len(SI) == len(A) and
        SI[["planned1_trip", "alt1_trip"]].notna().any(axis=1).all(), f"rows {len(SI)}")
    add("Every inbound truck of the week has a priority", trk.truck_id.nunique() == G.truck_id.nunique(),
        f"trucks {trk.truck_id.nunique()}")
    add("Planned freight is at the door by the last-parcel time (slack to plan cutoff >= 0)",
        trk.slack_to_plan_cutoff_min.min() >= -1e-6, f"smallest {trk.slack_to_plan_cutoff_min.min():.1f} min")
    return pd.DataFrame(out)


def main_dispatch(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", default="truck_plan.xlsx")
    ap.add_argument("--due-xlsx", default="due_times.xlsx")
    ap.add_argument("--days", type=int, default=7)
    a = ap.parse_args(argv)
    G, tmin, tmi, mp, stop = lp.load_inputs(a.due_xlsx)
    G = G[G.day <= a.days].copy()
    cfg = lp.PlanConfig()
    T = pd.read_excel(a.plan, sheet_name="Trips")
    P = pd.read_excel(a.plan, sheet_name="Plan")
    A = pd.read_excel(a.plan, sheet_name="Alternates")
    fgx = pd.read_excel(a.plan, sheet_name="Freight_Groups")
    # rebuild freight group times (minutes) and alternate times from the plan
    fg = lp.freight_groups(lp.week_volumes(G, cfg, a.days)[0], tmin, cfg, float(G.slack_min.max()), "mean")
    trip_s = T.set_index("trip_id").departure_min
    for i in (1, 2):
        def tmin_of(r):
            tid = r[f"alt{i}_trip"]
            if not isinstance(tid, str):
                return np.nan
            f = fg.set_index("fg_id").loc[r.fg_id]
            for t in (trip_s[tid], trip_s[tid] + DAY):
                if t >= f.earliest_dep:
                    return t
            return np.nan
        A[f"alt{i}_tmin"] = A.apply(tmin_of, axis=1)

    T = assign_doors(T, cfg)
    T = windows(T, P, cfg)
    SI, grid, DS = sort_tables(T, P, A, fg, cfg)
    C, trk = inbound_tables(T, P, A, fg, G, cfg)
    ck = checks(T, SI, A, trk, G, cfg)
    win_cols = ["trip_id", "route", "door", "arm", "door_choice", "planned_load", "spare_to_1200", "dock", "last_parcel",
                "P", "L", "U", "U_limited_by", "margin_L_minus_P", "hold_room_U_minus_P",
                "dock_min", "last_parcel_min", "P_min", "L_min", "U_min"]
    choice = T.door_choice.value_counts()
    summ = pd.DataFrame([
        ("Trips per day", len(T)),
        ("On the home door of the first stop", int(choice.get("home door", 0))),
        ("On another door of the same arm", int(choice.get("same arm", 0))),
        ("On the other arm", int(choice.get("other arm", 0))),
        (f"Door busy share ({cfg.door_window} min per trip / {cfg.n_doors} doors / 24 h)", round(len(T) * cfg.door_window / (cfg.n_doors * DAY), 3)),   # HUB_140K (was "/ 6 doors")
        ("Average margin L - P (min)", round(T.margin_L_minus_P.mean(), 1)),
        ("Smallest margin L - P (min)", round(T.margin_L_minus_P.min(), 1)),
        ("Average hold room U - P (min)", round(T.hold_room_U_minus_P.mean(), 1)),
        ("Trips whose hold room is cut by the next trailer", int((T.U_limited_by == "next trailer at the door").sum())),
        ("Inbound trucks in the week", len(trk)),
        ("Inbound trucks with < 30 min slack to their plan cutoff", int((trk.slack_to_plan_cutoff_min < 30).sum())),
    ], columns=["item", "value"])
    chart = str(Path(a.plan).with_name("door_plan.png"))
    door_chart(T, cfg, chart)
    from openpyxl.drawing.image import Image
    with pd.ExcelWriter(a.plan, engine="openpyxl", mode="a", if_sheet_exists="replace") as xw:
        sheets = [("Dispatch_Decisions", decisions_table(cfg)), ("Dispatch_Summary", summ), ("Dispatch_Windows", T[win_cols]),
                  ("Hold_Rule", hold_rule_table()), ("Door_Schedule", DS), ("Sort_Instructions", SI), ("Door_Grid", grid),
                  ("Cutoffs", C), ("Inbound_Priority", trk), ("Dispatch_Checks", ck), ("Door_Chart", pd.DataFrame({"x": []}))]
        for name, df in sheets:
            df.to_excel(xw, sheet_name=name, index=False)
        wb = xw.book
        for name, df in sheets[:-1]:
            wrap = (2, 3) if name == "Dispatch_Decisions" else ((3,) if name in ("Hold_Rule", "Dispatch_Checks") else ())
            widths = {"Dispatch_Decisions": {"A": 28, "B": 60, "C": 90, "D": 22}, "Hold_Rule": {"A": 6, "B": 34, "C": 120},
                      "Dispatch_Checks": {"A": 80, "B": 10, "C": 50}, "Dispatch_Summary": {"A": 56, "B": 12}}.get(name)
            lp.style_sheet(wb[name], None if widths else df, wrap, widths)
        ws = wb["Door_Chart"]; ws.delete_rows(1, 2)
        ws["A1"] = "Door plan, the same every day (from Dispatch_Windows)"
        ws.add_image(Image(chart), "A3")
    print(summ.to_string(index=False))
    print(ck.to_string(index=False))


# ----------------------------------------------------------------------------------------------
# 3. HUB USE (read the windows, decide the departure)
# ----------------------------------------------------------------------------------------------
def read_windows(path: Path, inst: pd.DataFrame) -> pd.DataFrame:
    """Dispatch_Windows of the plan (one row per trip, repeating every day) -> one row per outbound trailer in `inst`
    (from load_planning.read_parcel_plan), with dock, needed-by (last parcel at the door), P, L, U in minutes from 06:00 of day 1."""
    dw = pd.read_excel(path, sheet_name="Dispatch_Windows")
    w = inst.merge(dw[["trip_id", "route", "door", "dock_min", "P_min", "L_min", "U_min"]], on="trip_id", how="left", validate="many_to_one")
    w["needed_by_min"] = w["P_min"] - lp.PlanConfig().close      # SLACK_NEW (was P - 15): the plan's last-parcel time, P - PlanConfig.close (45)
    off = (w["day_out"] - 1) * 1440
    for c in ("dock_min", "needed_by_min", "P_min", "L_min", "U_min"):
        w[c] = w[c].astype(float) + off
    w["bay"] = w["door"].astype(int); w["plan_day"] = w["day_out"]
    return w.sort_values(["P_min", "bay"], kind="stable").reset_index(drop=True)


TRAILER_CAPACITY = 1200        # physical capacity of an outbound trailer (PlanConfig.cap_phys)


FULL_LEAVES_EARLY = False      # professor: every trailer leaves at or after P, full ones too. hub.py --early-full sets True (the version-2 rule)


def depart_times(P, U, ready, full=None):
    """A trailer leaves when it is ready, but never before its planned departure P and never after its hold limit U:
    departure = min(max(P, ready), U). A FULL trailer waits for P too. Only with FULL_LEAVES_EARLY (hub.py --early-full,
    the version-2 rule) does a full trailer leave as soon as it is ready, even before P."""
    normal = np.minimum(np.maximum(P, ready), U)
    if full is None or not FULL_LEAVES_EARLY:
        return normal
    return np.where(full, np.minimum(ready, U), normal)


if __name__ == "__main__":
    main_dispatch(sys.argv[1:])


# ----------------------------------------------------------------------------------------------
# MISSED PARCELS: Dispatch gives every missed parcel another trip
# ----------------------------------------------------------------------------------------------
SHIFT_START = {1: 0, 2: 480, 3: 960}      # minutes after 06:00: shift 1 = 06:00-14:00, shift 2 = 14:00-22:00, shift 3 = 22:00-06:00


def shift_of(P_min):
    """Shift (1, 2, 3) and plan day (0 = first) of a departure time P (minutes from 06:00 of day 1)."""
    P_min = np.asarray(P_min, dtype=float)
    tod = P_min % 1440
    return np.where(tod < 480, 1, np.where(tod < 960, 2, 3)), (P_min // 1440).astype(int)


FALLBACK_MARGIN = 30.0   # HUB_140K_AG: a "possible trip" (step 2) must have its cut-off U - 15 at least this long after the miss (box, loop, floor)


def assign_missed(typ, k0, t_miss, tab, P_min, base_load, room_limit=None, U_min=None, close_min=15.0, info=None):
    """MISSED-PARCEL RULE (team rule, HUB_140K_AG 2026-12-09). A parcel a trailer left behind goes to the staging box; Dispatch / Load Planning then give it
      1) PRIORITY: the best trip in the SAME SHIFT on the NEXT plan day: the earliest trip (by P) of that shift that stops at its destination and has room;
      2) if that shift has no trip with room: ANY POSSIBLE TRIP: the earliest trip (by P) that stops there, has room and whose cut-off (U - 15) is at least
         FALLBACK_MARGIN (30) min after the miss (same day, a later shift, a later day).
    ROOM = room_limit (1,140 = 95% of 1,200) minus the parcels the trip REALLY carries (base_load: parcels actually loaded on it in this run, staged parcels
    not counted). It was the PLANNED load: a trip planned full looked full even when its parcels were stuck in the yard and it left nearly empty.
    Parcels missed in shift 1 choose first, then shift 2, then shift 3 (inside a shift: earlier day first); step 2 in order of the miss.
    Returns (target trailer or -1, shift, plan day of the miss). -1 = no trip with room before the end of the run. info (dict, optional) gets
    "phase" (1 = next-day shift, 2 = any possible trip, 0 = none) and "earliest" (start of the next-day shift)."""
    room_limit = room_limit or int(TRAILER_CAPACITY * 0.95)
    typ = np.asarray(typ, dtype=int); k0 = np.asarray(k0, dtype=int); t_miss = np.asarray(t_miss, dtype=float)
    Pm = np.asarray(P_min, dtype=float)
    sh, dy = shift_of(Pm[k0])
    earliest = (dy + 1) * 1440 + np.vectorize(SHIFT_START.get)(sh) if len(sh) else np.zeros(0)
    room = np.maximum(0, room_limit - np.asarray(base_load, dtype=int)).astype(int)
    target = -np.ones(len(typ), dtype=int)
    order = np.lexsort((np.arange(len(typ)), t_miss, dy, sh))
    SHIFT_MIN = 480.0
    # group parcels with the same (shift, day, destination) and give them out trip by trip
    i = 0
    stops = np.asarray(tab) >= 0
    by_P = np.argsort(Pm, kind="stable")
    phase = np.zeros(len(typ), dtype=int)
    Pm_sorted = Pm[by_P]
    while i < len(order):                                                     # step 1: the same shift on the next plan day
        j = i
        key = (sh[order[i]], dy[order[i]], typ[order[i]])
        while j < len(order) and (sh[order[j]], dy[order[j]], typ[order[j]]) == key:
            j += 1
        grp = order[i:j]
        e = earliest[grp[0]]; ty = key[2]
        pos = 0
        for k in by_P[np.searchsorted(Pm_sorted, e - 1e-9):]:
            if pos >= len(grp) or Pm[k] >= e + SHIFT_MIN - 1e-9:                # only the trips of that shift
                break
            if not stops[k, ty] or room[k] <= 0:
                continue
            take = min(room[k], len(grp) - pos)
            target[grp[pos:pos + take]] = k; phase[grp[pos:pos + take]] = 1
            room[k] -= take; pos += take
        i = j
    if U_min is not None:                                                     # step 2: any possible trip, in order of the miss
        Um = np.asarray(U_min, dtype=float)
        rest = np.flatnonzero(target < 0)
        rest = rest[np.lexsort((rest, typ[rest], t_miss[rest]))]
        cands = {int(ty): by_P[stops[by_P, ty]] for ty in np.unique(typ[rest])} if len(rest) else {}   # trips that stop there, by P
        a = 0
        while a < len(rest):                                                  # parcels left by the same trailer (same miss time, same destination) go together
            b = a
            while b < len(rest) and t_miss[rest[b]] == t_miss[rest[a]] and typ[rest[b]] == typ[rest[a]]:
                b += 1
            grp = rest[a:b]; pos = 0
            for k in cands[int(typ[grp[0]])]:
                if pos >= len(grp):
                    break
                if room[k] <= 0 or Um[k] - close_min < t_miss[grp[0]] + FALLBACK_MARGIN:
                    continue
                take = min(room[k], len(grp) - pos)
                target[grp[pos:pos + take]] = k; phase[grp[pos:pos + take]] = 2
                room[k] -= take; pos += take
            a = b
    if info is not None:
        info["phase"] = phase; info["earliest"] = earliest
    return target, sh, dy


def apply_bay_closures(win, closures, close_min: float):
    """OUTBOUND BAY UNAVAILABLE -> TRUCK YARD. closures = [(bay index 0.., from_min, to_min)].
    A trailer already docked when its bay closes keeps loading (its dock time is before the window). A trailer whose dock time falls inside a closure
    waits in the truck yard and docks when the bay reopens. If the bay reopens too late to load anything before the cut-off (U - close_min), the trailer
    never docks: it is shown docking at U and loads nothing. Plan values (P, L, U, due times) never move; only the dock time does.
    Adds: dock_plan_min, dock_wait_min (time in the yard), no_dock (True if it could not load)."""
    import numpy as np
    w = win.copy()
    plan = w["dock_min"].to_numpy(dtype=float).copy()
    shut = {}
    for b, a, e in closures:
        shut.setdefault(int(b), []).append((float(a), float(e)))
    for b in shut:
        shut[b].sort()
    dock = plan.copy(); nod = np.zeros(len(w), dtype=bool)
    bay0 = w["bay"].to_numpy(dtype=int) - 1; U = w["U_min"].to_numpy(dtype=float)
    for k in range(len(w)):
        x = dock[k]
        for a, e in shut.get(int(bay0[k]), []):
            if a <= x < e:
                x = e
        if x > dock[k] + 1e-9 and x >= U[k] - close_min:
            x = U[k]; nod[k] = True
        dock[k] = x
    w["dock_plan_min"] = plan; w["dock_min"] = dock; w["dock_wait_min"] = dock - plan; w["no_dock"] = nod
    return w
