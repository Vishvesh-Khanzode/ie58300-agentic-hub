"""
hub.py  -  the hub: calls the four functions and writes the results
===================================================================
    python hub.py                       run everything, open the live dashboard
    python hub.py --no-open --days 3    quick test, first 3 inbound days, no browser
    python hub.py --no-lifo             parcels are loaded as they arrive (no last-stop-first order)
    python hub.py --no-alternates       Sorting never re-routes a parcel to an alternate trip (comparison run)
    python hub.py --replan              re-make inputs/truck_plan.xlsx first (Load Planning + Dispatch, about 14 minutes)

Who does what
    inbound.py        INBOUND        trailers (inbound_assignment.xlsx) -> yard queue -> 4 inbound bays
    load_planning.py  LOAD PLANNING  the daily trip schedule and which trip takes which parcels (truck_plan.xlsx)
    dispatch.py       DISPATCH       door, dock / P / L / U of every trip and when a trailer leaves
    sorting.py        SORTING        arm -> loop -> outbound arm -> bay floor -> trailer (LIFO load order, floor worker, loader)
    dashboard/        the live dashboard page (template + data)

Inputs (folder inputs/):  inbound_assignment.xlsx, truck_plan.xlsx        Results (folder outputs/<preset>/<case>/): hub_results.xlsx,
bay_assignment.xlsx, 3 charts and hub_data.js, the run's data for the ONE hub dashboard outputs/hub_dashboard.html (every case, both workflows).
Time convention: minutes from 06:00 on day 1.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from paths import DATA, ROOT
import inbound
import scenarios
import load_planning
import dispatch
from dashboard import hub_page, kpi_page
from inbound import Config, BayConfig, compare_inbound_plan
from sorting import (bm_clock, SortingConfig, build_parcels, stage_tables, alt_tables, simulate_sorting, load_times, truck_outcomes, piece_table,
                     lifo_order_ok, missed_mask, staging_release, staged_parcels)

HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
HEAD_FONT = Font(bold=True, color="FFFFFF")


# ----------------------------------------------------------------------------------------------
# RESULTS: summary, checks, Excel
# ----------------------------------------------------------------------------------------------
def outbound_closures_text(cfg, bcfg) -> str:
    by = {}
    for b, a, e in bcfg.out_closures:
        by.setdefault(b, []).append((a, e))
    return "; ".join(f"outbound bay {b + 1} closed " + ", ".join(f"{bm_clock(a)}-{bm_clock(e)} (day {int((a + 360) // 1440) + 1})" for a, e in sorted(w)) for b, w in sorted(by.items())) + "; a trailer already docked finishes, a trailer due to dock waits in the yard"


def _yard_peak(log):
    ev = sorted([(float(a), 1) for a in log["arrival_min"]] + [(float(b), -1) for b in log["start_min"]], key=lambda x: (x[0], x[1]))
    cur = peak = 0
    for _, d in ev:
        cur += d; peak = max(peak, cur)
    return int(peak)


def summarise(hc, P, S, outs, pieces, win, asg, L, sg=None, scenario=None, log=None, bcfg=None, cfg=None, arrival=None, road=None, alt=None, n_in=None):
    delay = S["t_bay"] - S["t_free"]
    merge_wait = S["entry"] - S["t_a"]
    N = len(delay)
    dk = win["dock_min"].to_numpy(dtype=float)[P["out_truck"]]
    lo = L["ok"]; start_ld = np.maximum(S["t_floor"], dk)[lo]; ld_t = L["comp"][lo] - start_ld          # time from "on the floor and trailer docked" to loaded
    sw = L["seq_wait"][L["ok"]]; waited = sw[sw > 1e-9]
    rows = []
    if scenario is not None:
        rows += [("SCENARIO", scenario["text"])] + list(scenario["rows"])           # the scenario module decides its rows
    if arrival is not None:
        rows += arrival_rows(arrival, outs)
    if road is not None:
        rows += road_rows(road, outs, sg, P, alt, n_in)
    if log is not None:
        rows += [("INBOUND YARD (trailers wait here for a free or open bay)", ""),
                 ("  trailers that waited / average wait / longest wait (min)", f"{int((log['wait_min'] > 1e-9).sum())} / {log['wait_min'].mean():.1f} / {log['wait_min'].max():.1f}"),
                 ("  most trailers in the yard at once", _yard_peak(log))]
        if bcfg is not None:
            rows.append(("  bay closures (bay unavailable)", inbound.closures_text(cfg, bcfg) if bcfg.closures else "none"))
            pz = getattr(bcfg, "pauses", None) or {}
            npz = sum(len(w) for w in pz.values())
            rows.append(("LOOP FULL: unloading paused until the arm has room (times / minutes in total / trailers affected)",
                         f"{npz} / {sum(b - a for w in pz.values() for a, b in w):,.0f} / {int((log['paused_min'] > 1e-6).sum()) if 'paused_min' in log else 0}"))
    if "dock_wait_min" in win:
        wt = win["dock_wait_min"].to_numpy(dtype=float); wd = wt > 1e-9
        ev = sorted([(float(a), 1) for a in win["dock_plan_min"].to_numpy()[wd]] + [(float(b), -1) for b in win["dock_min"].to_numpy()[wd]], key=lambda x: (x[0], x[1]))
        cur = pk = 0
        for _, dd in ev:
            cur += dd; pk = max(pk, cur)
        rows += [("OUTBOUND YARD (an outbound trailer waits here while its bay is closed)", ""),
                 ("  outbound bay closures (bay unavailable)", (outbound_closures_text(cfg, bcfg) if bcfg is not None and getattr(bcfg, "out_closures", None) else "none")),
                 ("  trailers that waited for their bay / average wait / longest wait (min)", f"{int(wd.sum())} / {(wt[wd].mean() if wd.any() else 0.0):.1f} / {(wt.max() if len(wt) else 0.0):.1f}"),
                 ("  most trailers in the outbound yard at once", int(pk)),
                 ("  trailers that could not dock in time (bay reopened after the cut-off): they load nothing", int(win["no_dock"].sum()))]
    rows += [
        ("Parcels (from the inbound trailers)", int(outs["planned_load"].sum())),
        ("Parcel journeys through the loop (parcels staged and sent again count twice)", N),
        ("Load order at the outbound bays", "LIFO: last stop of the route loaded first, first stop last" if hc.lifo else "parcels are loaded as they arrive (no load sequence)"),
        ("Conveyor to floor speed (parcels/min per outbound bay)", "instant" if hc.floor_rate <= 0 else hc.floor_rate),
        ("Floor to trailer loading speed (parcels/min per outbound bay)", "instant" if hc.load_rate <= 0 else hc.load_rate),
        ("Staging box to loop speed (parcels/min per box)", hc.stage_rate if hc.staging else "staging off"),
        ("Conveyor to floor: wait + handling per parcel, mean (min)", round(float((S["t_floor"] - S["t_bay"]).mean()), 3)),
        ("Conveyor to floor: wait + handling per parcel, longest (min)", round(float((S["t_floor"] - S["t_bay"]).max()), 2)),
        ("Floor to loaded in trailer (from floor + trailer docked), mean (min)", round(float(ld_t.mean()), 3)),
        ("Floor to loaded in trailer (from floor + trailer docked), longest (min)", round(float(ld_t.max()), 2)),
        ("Sorting delay, mean (min)", round(float(delay.mean()), 3)),
        ("Sorting delay, 95th percentile (min)", round(float(np.percentile(delay, 95)), 3)),
        ("Sorting delay, 99th percentile (min)", round(float(np.percentile(delay, 99)), 3)),
        ("Sorting delay, longest (min)", round(float(delay.max()), 2)),
        ("Parcels delayed more than 1 min by sorting", int((delay > 1).sum())),
        ("Share of parcels that took an extra lap (%)", round(100 * float((S["passes"] > 0).mean()), 2)),
        ("Parcels sent to the overflow floor (floor full after the extra laps)", int((S["floor_flag"] == 2).sum())),
        ("Parcels Sorting re-routed to an alternate trip (primary trip not possible)", int((S["moves"] > 0).sum()) if "moves" in S else 0),
        ("  share of all parcels (%)", round(100 * float((S["moves"] > 0).mean()), 2) if "moves" in S else 0.0),
        ("  of which rode the loop until the alternate's bay was assigned", int((S["rot"] > 0).sum()) if "rot" in S else 0),
        ("Longest wait to merge onto the loop (min)", round(float(merge_wait.max()), 3)),
        ("Most parcels on the loop at once (capacity %d)" % hc.loop_capacity, int(S["loop_occ_max"])),
        ("Longest queue of parcels waiting to merge", int(S["merge_queue_max"])),
    ]
    for b in range(hc.n_out):                                                       # HUB_140K_SORT (was range(6))
        rows.append((f"Peak floor at outbound bay {b + 1} (capacity {hc.bay_floor_capacity})", int(S["floor_peak"][b])))
    rows += [
        ("Parcels that waited at the bay for their stop's turn or the loader", len(waited)),
        ("  share of all parcels (%)", round(100 * len(waited) / N, 2)),
        ("  mean wait beyond arrival/dock (min)", round(float(waited.mean()), 2) if len(waited) else 0.0),
        ("  longest wait (min)", round(float(waited.max()), 2) if len(waited) else 0.0),
        ("Outbound trailers", len(outs)),
        ("  of which with 2 or more stops (load order matters)", int(sum(1 for r in win["route"] if "-" in str(r)))),
        ("Trailers full (" + ("leave as soon as loaded and closed" if dispatch.FULL_LEAVES_EARLY else "they still wait for P") + ")", int(outs["full_trailer"].sum())),
        ("Trailers that left before P", int((outs["depart_min"] < outs["P_min"] - 1e-6).sum())),
        ("  of which left before the planned departure P", int((outs["held_min"] < -1e-6).sum())),
        ("Trailers held past planned departure P", int((outs["held_min"] > 1e-6).sum())),
        ("  of which held more because of sorting", int((outs["held_caused_by_sorting_min"] > 1e-6).sum())),
        ("Average hold of held trailers (min)", round(float(outs.loc[outs["held_min"] > 1e-6, "held_min"].mean()), 1) if (outs["held_min"] > 1e-6).any() else 0.0),
        ("Longest hold (min)", round(float(outs["held_min"].max()), 1)),
        ("Trailers that leave with parcels left behind", int((outs["parcels_left_behind"] > 0).sum())),
        ("MISSED PARCELS STILL OUTSTANDING AT THE END OF THE RUN (missed and not yet loaded on a later trailer)", kpi_page.pending_missed(sg, outs, [np.inf])[0]),   # HUB_140K_AG (was no_box + no_trip only)
        (("Parcel misses over the whole run (each counted when its trailer left without it; staged ones are loaded the next day)" if hc.staging else "Parcels left behind (need a backup truck)"), int(outs["parcels_left_behind"].sum())),
        ("  missed the bay (after U - %g min)" % hc.close_min, int(outs["left_behind_missed_the_bay"].sum())),
        ("  at the bay in time, but not loaded by U", int(outs["left_behind_not_loaded_by_U"].sum())),
        ("  of which would still be left behind with no sorting delay", int(outs["parcels_left_behind_if_no_sorting_delay"].sum())),
    ] + ([("  left at the bay: a closed road cuts their stop from the trailer (procedure 5)", int(outs["left_behind_stop_cut_by_road"].sum()))]
         if "left_behind_stop_cut_by_road" in outs else []) + [
        ("Pieces with a parcel after the needed-by time (P - %d)" % load_planning.PlanConfig().close, int((pieces["slack_to_needed_by_min"] < -1e-9).sum())),
    ]
    if sg and sg.get("on") and "missed" in sg:
        rows += [
            ("MISSED-PARCEL STAGING", ""),
            ("  passes until the same parcels were staged on the same trips", f"{sg['passes']}" + ("" if sg["converged"] else "  (did not settle)")),
            ("  parcels missed at their trailer (all journeys)", sg["missed"]),
            ("  placed in a staging box (Dispatch gave them a trip with room)", sg["placed"]),
            ("  put in the other box because the box beside their arm was full", sg["other_box"]),
            ("  OVERFLOW: both boxes were full, the parcel went into the box beside its arm anyway (box above its capacity)", sg["overflow"]),
            ("  not placed: both boxes were full (only with the overflow switched off; needs a backup truck)", sg["no_box"]),
            ("  not placed: no trip with room before the end of the run", sg["no_trip"]),
            ("  of the placed: same shift next day (rule step 1) / another possible trip (step 2) / same-day trip (agentic D5)", sg.get("by_step", "")),
            ("  MORE THAN A DAY LATE: parcels that left on a later trailer more than 24 h after the planned departure of their first trip", sg.get("late1d", 0)),
            ("  staged parcels that were loaded: mean time after the planned departure of their first trip (hours)", sg.get("late_hours_mean", 0.0)),
            ("  of the missed parcels, ones that had already been through staging once", sg["restaged"]),
            ("  staged parcels loaded on their new trailer", sg["loaded_again"]),
            ("  staged parcels missed again", sg["missed_again"]),
            ("  most parcels in the west / east box at once (capacity %d each)" % hc.stage_box_cap, f"{sg['peak_box'][0]} / {sg['peak_box'][1]}"),
            ("  time in the box, mean / longest (hours)", f"{sg['hold_mean_h']} / {sg['hold_max_h']}"),
        ]
        if "late_mean_h" in sg:
            rows += [("  staged parcels loaded: share reaching their stop after the due time (%)", sg["late_share"]),
                     ("  staged parcels loaded: mean hours after the due time, over all of them", sg["late_mean_h"])]
    return pd.DataFrame(rows, columns=["item", "value"], dtype=object)      # object keeps whole numbers whole


def arrival_rows(arrival, outs):
    """Summary rows of operating procedure 4 (ASSIGN AT ARRIVAL), only when it acted."""
    g = arrival["groups"]
    ng = g["group_id"].nunique(); nnew = g.loc[g["new_group"], "group_id"].nunique()
    used = g.groupby("used")["parcels"].sum()
    late = g[g["late_exact_min"] > 0]
    pl = arrival["plan_load"]; now = arrival["inst"].set_index("truck_id")["planned_load"]
    both = pd.concat([pl.rename("plan"), now.rename("now")], axis=1).fillna(0)
    order = ["planned", "alternate", "rolled", "plan split (no room check)", "first trip of its destination (no room check)", "no trip in the run"]
    return [("ASSIGN AT ARRIVAL (procedure 4): the parcels per inbound trailer and destination differ from the plan",
             "the plan's execution rules place them (planned trip, alternate 1-2, roll; room %d); the plan does not move" % arrival["room"] if arrival["reassign"]
             else "COMPARISON RUN (--no-reassign): the plan's trailers and proportions, no room check"),
            ("  inbound trailer / destination groups (of them new: a destination the plan did not have on that trailer)", f"{ng:,} ({nnew})"),
            ("  parcels by how they were placed", " / ".join(f"{k} {int(used[k]):,}" for k in order if k in used)),
            ("  parcels on another outbound trailer than the plan gave them", arrival["moved_vs_plan"]),
            ("  parcels whose trip reaches their stop after the due time, as assigned (the plan on its own counts: %d)" % arrival["plan_late"], int(late["parcels"].sum())),
            ("  of them, mean minutes after the due time", round(float((late["late_exact_min"] * late["parcels"]).sum() / late["parcels"].sum()), 1) if len(late) else 0.0),
            ("  outbound trailers above / below their planned load; largest load (capacity %d)" % arrival["room"],
             f"{int((both['now'] > both['plan']).sum())} / {int((both['now'] < both['plan']).sum())}; {int(both['now'].max())}"),
            ("  outbound trailers the plan did not use that now carry parcels", int(((both["plan"] == 0) & (both["now"] > 0)).sum())),
            ("  parcels with no trip with room before the end of the run", int(used.get("no trip in the run", 0)))]


def arrival_checks(arrival, asg, trips, plan_path):
    """Checks of operating procedure 4 (ASSIGN AT ARRIVAL), only when it acted."""
    _, asg0, _ = load_planning.read_parcel_plan(Path(plan_path))
    due0 = asg0.drop_duplicates("group_id").set_index("group_id")["due_min"]
    old = asg[asg["group_id"].isin(due0.index)]
    trip = asg["truck_id"].str[:-4]
    stops_ok = all(d in str(trips.loc[t, "stops"]) for t, d in zip(trip, asg["destination"]))
    load = asg.groupby("truck_id")["parcels"].sum()
    return [["Assign at arrival: run on the PLANNED counts, the rules give exactly the plan's own assignment (sheet Replay_Groups)", arrival["same_as_plan"]],
            ["Assign at arrival: every parcel of the inbound trailers is on exactly one outbound trailer (per inbound trailer and destination)", arrival["every_parcel_placed"]],
            ["Assign at arrival: every outbound trailer stops at the destination of every parcel it was given", bool(stops_ok)],
            ["Assign at arrival: groups the plan has keep the plan's due time (the plan does not move)", bool((old["due_min"].to_numpy() == old["group_id"].map(due0).to_numpy()).all())],
            ["Assign at arrival: no outbound trailer is given more than %d parcels" % arrival["room"] + ("" if arrival["reassign"] else " (comparison run --no-reassign: expected to fail)"),
             bool((load <= arrival["room"]).all())]]


def road_rows(road, outs, sg, P, alt, n_in):
    """Summary rows of operating procedure 5 (ROAD CLOSED), only when a road is closed."""
    tr = road["trailers"]
    rows = [("ROAD CLOSED (procedure 5): a trailer that would drive a closed road while it is closed cannot reach the stops after it",
             "their parcels go to an alternate trip that avoids the road and arrives by the due time, else they are left at the bay for the staging box; the plan does not move"),
            ("  trailers hit (stops cut) / of them carrying parcels for a cut stop", f"{len(tr)} / {int((tr['parcels_on_cut_stops'] > 0).sum())}"),
            ("  hit trailers (trailer road cut stops: parcels to alternate / to staging box)",
             "; ".join(f"{r.truck_id} {r.road} {r.cut_stops.replace(' ', '')}: {r.to_alternate}/{r.to_staging_box}" for r in tr.itertuples()) or "none"),
            ("  parcels the plan gives the hit trailers for their cut stops", road["on_cut"]),
            ("  moved to an alternate trip that avoids the road and arrives by the due time", road["moved"]),
            ("  left at the bay for the staging box (no alternate had room in time)", road["boxed"])]
    if sg and sg.get("on") and "missed" in sg and "cut" in P:
        g = sg["stg"]; cutm = np.asarray(P["cut"], dtype=bool)[g["mi"]]
        pl = g["placed"] & cutm
        rows += [("  of them placed in a staging box / no trip with room before the end of the run", f"{int(pl.sum())} / {int((cutm & (g['target'] < 0)).sum())}"),
                 ("  time in the box, mean (hours)", round(float(((g["t_rel"] - g["t_miss"])[pl]).mean() / 60), 1) if pl.any() else 0.0)]
        jr = np.flatnonzero(np.asarray(P["trailer"]) >= n_in) if n_in is not None else np.zeros(0, dtype=int)
        pl_all = np.flatnonzero(g["placed"])
        if len(jr) == len(pl_all) and len(jr) and alt is not None:          # the staged journeys, in the order staged_parcels built them
            e = pl_all[np.lexsort((np.arange(len(pl_all)), g["t_rel"][pl_all], g["box"][pl_all]))]
            sel = jr[cutm[e]]
            if len(sel):
                k = P["out_truck"][sel]; ty = P["type"][sel].astype(int)
                late = np.maximum(0.0, outs["depart_min"].to_numpy(dtype=float)[k] + alt["off"][k, ty] - np.array([alt["due"].get(int(x), np.inf) for x in P["grp"][sel]])) / 60.0
                late = late[np.isfinite(late)]
                if len(late):
                    rows += [("  of them, mean hours after the due time when they reach their stop", round(float(late.mean()), 1))]
    return rows


def road_checks(road, P, L, win, cutk, plan_path):
    """Checks of operating procedure 5 (ROAD CLOSED), only when a road is closed."""
    from scenarios import road_closure as _rc
    trips = pd.read_excel(Path(plan_path), sheet_name="Trips")
    k = np.asarray(P["out_truck"]); ty = np.asarray(P["type"]).astype(int)
    on_cut = cutk[k, ty]
    loaded = np.isfinite(L["comp"]) & np.asarray(L["ok"], dtype=bool)
    g = road["groups"]; moved = road["asg"].merge(g[g["to_alternate"] > 0][["group_id"]].drop_duplicates(), on="group_id")
    moved_ok = bool((moved["arrival_min"] <= moved["due_min"] + 1e-9).all()) if len(moved) else True
    return [["Road closed: no parcel is loaded on a trailer for a stop that a closed road cuts from it", bool(not (loaded & on_cut).any())],
            ["Road closed: no re-routed or staged parcel is sent to a trailer for a stop that a closed road cuts from it", bool(not (on_cut & ~np.asarray(P["cut"], dtype=bool)).any())],
            ["Road closed: every parcel for a cut stop went to an alternate trip (which reaches it by the due time) or was left for the staging box",
             bool(road["moved"] + road["boxed"] == road["on_cut"] and moved_ok)],
            ["Road closed: the roads and their weights in the scenario are the plan's (Trips sheet)", _rc.road_weights(trips) == _rc.ROADS]]


def run_checks(hc, P, S, outs, win, L, sg=None, agentic=False, rules=None, d5_same_day=None):
    """rules: run B (same_rules.py) - the Dispatch rules it uses; the checks of those rules follow the agentic run's versions. SAME_RULES_B"""
    rules = tuple(rules or ())
    ok = []
    N = len(P["emit"])
    ok.append(("Every parcel reaches an outbound bay", bool((S["t_bay"] > 0).all())))
    ok.append(("No parcel reaches its bay earlier than the delay-free time", bool((S["t_bay"] - S["t_free"] >= -1e-9).all())))
    ok.append(("Loop never holds more than its capacity", S["loop_occ_max"] <= hc.loop_capacity))
    rin = outs["rerouted_in"].to_numpy() if "rerouted_in" in outs else 0; rout = outs["rerouted_out"].to_numpy() if "rerouted_out" in outs else 0
    sin = outs["staged_in"].to_numpy() if "staged_in" in outs else 0
    ok.append(("Parcels per outbound trailer = planned load + re-routed in - re-routed out + parcels from staging", bool((outs["parcels_sorted_to_trailer"].to_numpy() == outs["planned_load"].to_numpy() + rin - rout + sin).all())))
    held_in = outs["parcels_sorted_to_trailer"] - outs["parcels_left_behind"]       # HUB_140K_AG: parcels the trailer really LOADS (was: sorted to it minus cut stops). With room counted
                                                                                    # from real loads a trailer planned full also takes staged parcels in the space its own late parcels left
    ok.append(("No trailer holds more than its capacity (%d) after re-routing and staging: parcels actually loaded (left-behind and cut-stop parcels take no room)" % dispatch.TRAILER_CAPACITY, bool((held_in <= max(dispatch.TRAILER_CAPACITY, int(outs["planned_load"].max()))).all())))
    if "k_plan" in P:
        mv = S["moves"] > 0
        ok.append(("Every re-routed parcel went to a trip " + ("of its own freight group, or one Load gave it (SLR8), " if agentic else "of its own freight group ") + "that serves its destination", bool(S["stage"][mv].min(initial=0) >= 0)))
    live = "live" in S                                                               # LIVE_BUILD: departures come from the play (their checks are in agents/policy.py)
    if live:
        ok.append(("Every trailer leaves by its limit in force (U, or the new limit of a D3 hold)", bool((outs["depart_min"] <= outs["U_min"] + 0.006).all())))   # depart_min is rounded to 0.01
    elif dispatch.FULL_LEAVES_EARLY:
        ok.append(("Every trailer leaves between P and U (a full trailer may leave before P: " + ("D3, the owner's decision)" if agentic else ("rule 3 of run B)" if 3 in rules else "--early-full)")), bool((((outs["depart_min"] >= outs["P_min"] - 1e-6) | outs["full_trailer"]) & (outs["depart_min"] <= outs["U_min"] + 1e-6)).all())))
    elif 2 in rules:                                                                 # SAME_RULES_B: run B with rule 2 has no 30-min cap (checked in same_rules.checks)
        ok.append(("Every trailer leaves at or after P and never after U, full trailers too (U from rule 2 of run B)", bool(((outs["depart_min"] >= outs["P_min"] - 1e-6) & (outs["depart_min"] <= outs["U_min"] + 1e-6)).all())))
    else:
        ok.append(("Every trailer leaves at or after P and never after U, full trailers too (U <= P + 30)", bool(((outs["depart_min"] >= outs["P_min"] - 1e-6) & (outs["depart_min"] <= outs["U_min"] + 1e-6) & (outs["U_min"] <= outs["P_min"] + dispatch.HOLD_MAX + 1e-6)).all())))
    fewer = outs["parcels_left_behind"] > outs["parcels_left_behind_if_no_sorting_delay"]      # a trailer that drops more parcels may leave sooner: not a fault
    tol = 1e-6 if hc.floor_rate <= 0 else 5.0           # with a shared floor worker, sorting can reorder who is served first, so a trailer may finish a few minutes sooner
    if not live:
        ok.append(("Sorting never makes a trailer leave earlier than without it (unless it leaves more parcels behind" + ("" if hc.floor_rate <= 0 else "; 5 min allowed for the shared floor worker") + ")", bool(((outs["held_caused_by_sorting_min"] >= -tol) | fewer).all())))
    n_stg = int(sg["n_staged_journeys"]) if sg else 0
    ok.append(("Parcels in = parcels out (parcels staged and sent again are not counted twice)", N - n_stg == int(outs["planned_load"].sum())))
    m = L["ok"]
    ok.append(("No parcel is loaded before it is at the bay", bool((L["comp"][m] >= S["t_floor"][m] - 1e-9).all())))
    ok.append(("No parcel is on the bay floor before it reaches the bay", bool((S["t_floor"] >= S["t_bay"] - 1e-9).all())))
    if sg and sg.get("on") and "missed" in sg:
        stg = sg["stg"]; dockv = win["dock_sched_min"].to_numpy(dtype=float) if "dock_sched_min" in win else win["dock_min"].to_numpy(dtype=float)   # LIVE_BUILD: the box works to the scheduled docks
        pl = stg["placed"]
        ok.append(("The staging passes settled (the same parcels staged on the same trips twice in a row)", bool(sg["converged"])))
        ok.append(("Every missed parcel is placed, or counted as not placed (box full / no trip)", sg["missed"] == sg["placed"] + sg["no_box"] + sg["no_trip"]))
        ok.append(("Staging boxes: above the capacity (%d each) only through counted overflow parcels" % hc.stage_box_cap,
                   (max(sg["peak_box"]) <= hc.stage_box_cap) if not hc.stage_overflow else (max(sg["peak_box"]) - hc.stage_box_cap <= sg["overflow"])))
        ok.append(("A staged parcel leaves its box only after the trailer Dispatch gave it has docked", bool((stg["t_rel"][pl] >= dockv[stg["target"][pl]] - 1e-9).all())))
        Pm = win["P_min"].to_numpy(dtype=float)
        if (agentic if d5_same_day is None else d5_same_day) or 1 in rules:          # D5: same day allowed; the trip docks after the parcel is in the box (SAME_RULES_B: also run B rule 1; LIVE_BUILD: D5 switch)
            ok.append(("D5: staged parcels go only to trips that stop at their destination and dock after the parcel is in the staging box (same day allowed)",
                       bool((stg["stop_ok"][pl]).all() and (dockv[stg["target"][pl]] >= stg["t_miss"][pl] - 1e-9).all())))
        else:
            ph = stg["phase"][pl]; tg = stg["target"][pl]; Uv = win["U_min"].to_numpy(dtype=float)
            ok.append(("Missed-parcel rule: staged parcels go to a trip that stops at their destination: in the same shift of the next plan day (step 1), "
                       "else any trip whose cut-off is at least %g min after the miss (step 2)" % dispatch.FALLBACK_MARGIN,
                       bool(stg["stop_ok"][pl].all()
                            and ((ph != 1) | ((Pm[tg] >= stg["earliest"][pl] - 1e-9) & (Pm[tg] < stg["earliest"][pl] + 480 - 1e-9))).all()
                            and ((ph != 2) | (Uv[tg] - hc.close_min >= stg["t_miss"][pl] + dispatch.FALLBACK_MARGIN - 1e-9)).all()
                            and (ph > 0).all())))
        ok.append(("Staged parcels per trailer stay within the room Dispatch counts on (parcels the trip really carries + staged <= %d, unless it already carries more)" % hc.stage_room,
                   bool((stg["real_load"] + np.bincount(stg["target"][pl], minlength=len(win)) <= np.maximum(hc.stage_room, stg["real_load"])).all())))
    if hc.lifo and not agentic and 6 not in rules:                                   # agentic: the LIFO check with the D6 exceptions is in agents/policy.py (run B rule 6: in same_rules.checks)
        ok.append(("LIFO: on every trailer the last stop is loaded first, the first stop last", lifo_order_ok(P, S, L)))
    return pd.DataFrame(ok, columns=["check", "passed"])


def staging_info(hc, P, S, L, win, outs, stg, alt, n_in, is_stg, npass, conv):
    """Numbers and tables for the missed-parcel staging area (from the last pass)."""
    info = {"on": bool(hc.staging), "passes": npass, "converged": conv, "n_staged_journeys": int(is_stg.sum())}
    if not hc.staging or stg is None:
        return info
    mi = stg["mi"]; has = stg["target"] >= 0; pl = stg["placed"]
    mm = missed_mask(hc, P, S, win, L)
    ph_ = stg.get("phase", np.zeros(len(mi), dtype=int))
    info["by_step"] = f"{int((pl & (ph_ == 1)).sum()):,} / {int((pl & (ph_ == 2)).sum()):,} / {int((pl & (ph_ == 3)).sum()):,}"     # HUB_140K_AG
    info.update(missed=int(len(mi)), placed=int(pl.sum()), no_box=int((has & ~pl).sum()), no_trip=int((~has).sum()), restaged=int(is_stg[mi].sum()),
                other_box=int((pl & (stg["box"] != stg["pref_box"])).sum()), overflow=int(stg["over"][pl].sum()), loaded_again=int((is_stg & ~mm).sum()), missed_again=int((is_stg & mm).sum()))
    peaks = []
    for b in (0, 1):
        m = pl & (stg["box"] == b)
        ev = np.concatenate([np.column_stack([stg["t_miss"][m], np.ones(int(m.sum()))]), np.column_stack([stg["t_rel"][m], -np.ones(int(m.sum()))])])
        if len(ev):
            ev = ev[np.lexsort((ev[:, 1], ev[:, 0]))]                   # at the same minute the releases come before the entries
            peaks.append(int(np.cumsum(ev[:, 1]).max()))
        else:
            peaks.append(0)
    info["peak_box"] = peaks
    wait = (stg["t_rel"] - stg["t_miss"])[pl] / 60.0
    info["hold_mean_h"] = round(float(wait.mean()), 1) if len(wait) else 0.0
    info["hold_max_h"] = round(float(wait.max()), 1) if len(wait) else 0.0
    # how late the parcels that went through staging reach their destination (departure of their new trailer + time to the stop, against the due time)
    ld = np.flatnonzero(is_stg & ~mm)
    if len(ld) and alt is not None:
        k = P["out_truck"][ld]; ty = P["type"][ld].astype(int)
        dep = outs["depart_min"].to_numpy(dtype=float)[k]
        off = alt["off"][k, ty]
        due = np.array([alt["due"].get(int(g), np.inf) for g in P["grp"][ld]])
        late = np.maximum(0.0, dep + off - due) / 60.0
        late = late[np.isfinite(late)]
        info["late_mean_h"] = round(float(late.mean()), 1) if len(late) else 0.0
        info["late_share"] = round(100 * float((late > 1e-9).mean()), 1) if len(late) else 0.0
    letters = np.array(list(Config().types))                                        # HUB_140K_SORT (was A-F)
    dfm = pd.DataFrame({"missed_day": stg["day"] + 1, "missed_shift": stg["shift"], "from_trailer": win["truck_id"].to_numpy()[stg["k0"]],
                        "from_route": win["route"].to_numpy()[stg["k0"]], "destination": letters[stg["typ"]],
                        "box": np.where(stg["box"] == 0, "west", "east"), "to_trailer": np.where(has, win["truck_id"].to_numpy()[np.where(has, stg["target"], 0)], ""),
                        "to_route": np.where(has, win["route"].to_numpy()[np.where(has, stg["target"], 0)], ""),
                        "outcome": np.select([~has, has & ~pl], ["no trip with room before the end of the run", "both staging boxes full: needs a backup truck"], "staged, goes to the trailer shown"),
                        "t_in": stg["t_miss"], "t_rel": stg["t_rel"], "already_staged_once": is_stg[mi], "other_box": pl & (stg["box"] != stg["pref_box"]), "overflow": stg["over"] & pl})
    tbl = (dfm.groupby(["missed_day", "missed_shift", "from_trailer", "from_route", "destination", "box", "to_trailer", "to_route", "outcome"], dropna=False)
           .agg(parcels=("t_in", "size"), entered_box_at=("t_in", "min"), first_released=("t_rel", "min"), last_released=("t_rel", "max"), already_staged_once=("already_staged_once", "sum"), in_other_box_because_full=("other_box", "sum"), overflow_above_box_capacity=("overflow", "sum"))
           .reset_index().sort_values(["missed_shift", "missed_day", "from_trailer", "destination"]))
    for c in ("entered_box_at", "first_released", "last_released"):
        tbl[c] = tbl[c].map(lambda v: "" if pd.isna(v) else f"D{int((v + 360) // 1440) + 1} " + bm_clock(v))
    info["table"] = tbl.reset_index(drop=True)
    # HUB_140K_AG 2026-12-09: MORE THAN A DAY LATE = parcels that left the hub on a later trailer more than 24 h (1,440 min) after the planned departure P of their
    # FIRST trip (orig_P travels with the parcel through staging). Counted once per parcel: only the journey that finally loads it (staged, not missed again) counts.
    # Parcels never loaded are in "outstanding", not here. late1d_day = by plan day of that first P.
    jr_ = np.flatnonzero(is_stg)
    if len(jr_) and "orig_P" in P:
        ld = jr_[~mm[jr_]]
        lat = outs["depart_min"].to_numpy(dtype=float)[np.asarray(P["out_truck"], dtype=int)[ld]] - np.asarray(P["orig_P"], dtype=float)[ld]
        late1 = ld[lat > 1440.0 + 1e-9]
        info["late1d"] = int(len(late1))
        info["late1d_by_day"] = {int(k): int(v) for k, v in pd.Series((np.asarray(P["orig_P"], dtype=float)[late1] // 1440 + 1).astype(int)).value_counts().sort_index().items()}
        info["late_hours_mean"] = round(float(lat.mean()) / 60.0, 1) if len(lat) else 0.0
    else:
        info["late1d"] = 0; info["late1d_by_day"] = {}; info["late_hours_mean"] = 0.0
    by = dfm.assign(placed=pl, no_box=has & ~pl, no_trip=~has).groupby(["missed_day", "missed_shift"]).agg(
        parcels_missed=("t_in", "size"), placed_in_box=("placed", "sum"), overflow_above_box_capacity=("overflow", "sum"),
        box_full_not_placed=("no_box", "sum"), no_trip_with_room=("no_trip", "sum")).reset_index()
    for d in Config().types:                                                        # HUB_140K_SORT (was "ABCDEF"): every destination
        by["to_" + d] = dfm.assign(m=dfm["destination"] == d).groupby(["missed_day", "missed_shift"])["m"].sum().to_numpy()
    info["daily"] = by
    # when each missed parcel stops being outstanding: loaded on the trailer Dispatch gave it (or, if missed again, when it leaves the box and the new miss takes over); never for unplaced ones
    done = np.full(len(mi), np.nan)
    pl_ix = np.flatnonzero(pl); jr = np.flatnonzero(is_stg)
    if len(pl_ix) and len(jr) == len(pl_ix):
        order = np.lexsort((np.arange(len(pl_ix)), stg["t_rel"][pl_ix], stg["box"][pl_ix]))
        e = pl_ix[order]
        done[e] = np.where(mm[jr], stg["t_rel"][e], L["comp"][jr])
    info["done"] = done
    # HUB_140K_AG: when the passes do not settle, the staged journeys of the last pass belong to the previous assignment and `done` cannot be paired (all NaN).
    # Count instead: a staged journey RESOLVES one miss when it is loaded (L comp) or, if missed again, when it leaves the box (its release = emit).
    # pending(T) = misses with t_miss <= T  -  journeys resolved by T. With settled passes this equals the paired count above.
    info["resolved_t"] = np.where(mm[jr], np.asarray(P["emit"], dtype=float)[jr], np.asarray(L["comp"], dtype=float)[jr]) if len(jr) else np.zeros(0)
    info["done_paired"] = bool(len(pl_ix) and len(jr) == len(pl_ix))
    tm_all = np.asarray(stg["t_miss"], dtype=float)
    info["outstanding"] = max(0, int(len(tm_all) - (info["resolved_t"] <= np.inf).sum())) if not info["done_paired"] else int((~(done <= np.inf)).sum())
    info["stg"] = stg
    return info


def style(ws, df, first_row=1, freeze=True):
    for c in range(1, len(df.columns) + 1):
        cell = ws.cell(row=first_row, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        w = max([len(str(df.columns[c - 1]))] + [len(str(v)) for v in df.iloc[:150, c - 1]]) + 2
        ws.column_dimensions[get_column_letter(c)].width = min(max(w, 9), 60)
    if freeze:
        ws.freeze_panes = ws.cell(row=first_row + 1, column=1)


def write_excel(path, hc, bcfg, summ, outs, pieces, daily, floor_tbl, inbound_bay, checks, reroutes=None, sg=None):
    inputs = pd.DataFrame([
        ("Layout", "X-legs hub (given): inbound arms opposite each other (north-west, south-east); outbound arms opposite each other (north-east, south-west)"),
        ("Alternate routes", ("off (--no-alternates): every parcel stays on the trip the plan chose" if not hc.alt_routes else
                              f"on: a parcel that cannot make its primary trip (after the cut-off U - {hc.close_min:g}, or its trailer's loader cannot finish the work ahead of it by U, or the bay floor is full) is sent to the "
                              f"earliest alternate trip of its freight group that can still take it; it rides the loop (up to {hc.alt_max_laps} laps) until that bay is assigned (previous trailer left), "
                              f"then goes to the trailer if docked, else to the bay floor; at most {hc.alt_max_moves} re-routes per parcel")),
        ("Inbound bays", f"{bcfg.bays_per_arm} per inbound arm at {hc.inbound_bay_m} m from the loop, unloading at U = {bcfg.unload_rate_U:g} parcels/min"),
        ("Outbound bay closures", (outbound_closures_text(None, bcfg) if getattr(bcfg, "out_closures", None) else "none")),
        ("Inbound changeover", f"{bcfg.changeover_min:g} min: after a trailer has unloaded all its parcels and leaves, its bay is blocked for {bcfg.changeover_min:g} min before the next trailer can start (the bay is free again at unloading end + {bcfg.changeover_min:g})"),
        ("Outbound bays", f"{hc.bays_per_out_arm} per outbound arm at {hc.outbound_bay_m} m from the loop (bays 1-{hc.bays_per_out_arm} north-east, {hc.bays_per_out_arm + 1}-{hc.n_out} south-west); the bay floor lies beside its trailer, along the arm, so the bays are spaced out"),
        ("Missed-parcel staging", ("off (--no-staging): parcels left behind need a backup truck" if not hc.staging else
                                   f"two boxes beside the loop (west box next to the south-west arm, east box next to the north-east arm), {hc.stage_box_cap} parcels each. A parcel left behind at a trailer is put in the box beside "
                                   f"its arm when the trailer leaves. Dispatch gives it (1) the best trip in the same shift of the next plan day that stops at its destination and has room, "
                                   f"else (2) any possible trip: the earliest that stops there, has room and has its cut-off at least {dispatch.FALLBACK_MARGIN:g} min after the miss. "
                                   f"Room = {hc.stage_room} minus the parcels the trip really carries (not its planned load); parcels missed in shift 1 choose first, then shift 2, then shift 3. A box puts parcels on the loop at {hc.stage_rate:g} parcels/min each, shift 1 first, "
                                   f"once the trailer Dispatch gave them has docked. If the box beside its arm is full it goes to the other box; if both are full it OVERFLOWS: it goes into the box beside its arm anyway and the box holds more than {hc.stage_box_cap}" + ("" if hc.stage_overflow else " [overflow switched off (--no-stage-overflow): the parcel is not placed, backup truck]"))),
        ("Arm conveyor speed", f"{hc.arm_speed_mps} m/s (fixed)"),
        ("Loop", f"{hc.loop_length_m:g} m at {hc.loop_speed_mps} m/s (fixed), lap {hc.lap_min * 60:.0f} s, one parcel per {hc.parcel_pitch_m} m, capacity {hc.loop_capacity} parcels"),
        ("Outbound bay floor capacity", f"{hc.bay_floor_capacity} parcels waiting before the trailer docks, or for their stop's turn (fixed)"),
        ("Hard floor limit", ("none: the overflow floor has no limit" if not hc.floor_hard else f"{hc.floor_hard} parcels incl. the overflow floor: at the limit a parcel is re-routed to an alternate trip; if none can take it, it keeps riding the loop until there is room")),
        ("Full floor", f"parcel rides another lap; after {hc.max_recirc} extra laps it goes to the overflow floor"),
        ("Load order", "LIFO: the LAST stop of the route is loaded first and the FIRST stop last, so the first stop's parcels come out first. A stop's parcels wait on the bay floor until every parcel of the later stops is loaded; at the cut-off (U - close) whatever waits is loaded." if hc.lifo else "Off: parcels are loaded as they arrive (no load sequence)."),
        ("Conveyor to floor", ("instant" if hc.floor_rate <= 0 else f"one worker per outbound bay, {hc.floor_rate:g} parcels/min (fixed), first come first served")),
        ("Loader", ("instant" if hc.load_rate <= 0 else f"one loader per outbound bay, {hc.load_rate:g} parcels/min (fixed), stage after stage")),
        ("Trailer leaves", f"at max(P, last parcel at bay + {hc.close_min:g} min, loader finished), never after U; " + ("a full trailer leaves as soon as it is ready (--early-full); " if dispatch.FULL_LEAVES_EARLY else "a full trailer also waits for P; ") + f"parcels that miss the bay (after U - {hc.close_min:g}) or are not loaded by U are left behind"),
        ("Not modelled yet", "variable speed, loop blocking back into the inbound arms, backup trucks R2/R3, loader staffing"),
    ], columns=["item", "value"])
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame({"Sheet": ["Summary", "Inputs", "Outbound_Trucks", "Pieces", "Reroutes", "Daily_Summary", "Floor_By_Bay", "Inbound_Bays", "Checks", "Missed_Staging", "Staging_Daily"],
                      "What it shows": ["Headline numbers: sorting delay, loop, floors, held trailers, parcels left behind.",
                                        "Layout, speeds, capacities and rules used.",
                                        "One row per outbound trailer: load order, planned times, last parcel at the bay and loaded, when it leaves, hold and how much of it sorting caused.",
                                        "One row per piece (group part on one outbound trailer): last parcel at the bay against the needed-by time.",
                                        "Parcels Sorting sent to an alternate trip: from which trailer (primary) to which trailer, destination, how many, how many rode the loop until the bay was assigned.",
                                        "Per day: parcels, sorting delay, extra laps, trailers held.",
                                        "Per outbound bay: peak floor, parcels staged on the floor, extra laps, overflow.",
                                        "Inbound bays from bay_model.py: trailers, parcels, utilisation.",
                                        "Self-checks (all TRUE).",
                                        "Missed parcels: per missed shift, trailer and destination, which staging box, which trip Dispatch gave them, when they enter and leave the box.",
                                        "Missed parcels per day and shift: how many, placed, box full, no trip, by destination."]}).to_excel(xw, sheet_name="README", index=False)
        summ.to_excel(xw, sheet_name="Summary", index=False)
        inputs.to_excel(xw, sheet_name="Inputs", index=False)
        outs.drop(columns=["dock_min", "P_min", "needed_by_min", "U_min"]).to_excel(xw, sheet_name="Outbound_Trucks", index=False)
        pieces.drop(columns=["last_parcel_at_bay_min", "needed_by_min"]).to_excel(xw, sheet_name="Pieces", index=False)
        (reroutes if reroutes is not None else pd.DataFrame({"note": ["no parcel was re-routed (alternate routes off or none needed)"]})).to_excel(xw, sheet_name="Reroutes", index=False)
        daily.to_excel(xw, sheet_name="Daily_Summary", index=False)
        floor_tbl.to_excel(xw, sheet_name="Floor_By_Bay", index=False)
        inbound_bay.to_excel(xw, sheet_name="Inbound_Bays", index=False)
        checks.to_excel(xw, sheet_name="Checks", index=False)
        mt = sg["table"] if sg and "table" in sg else pd.DataFrame({"note": ["staging off or nothing was missed"]})
        sd = sg["daily"] if sg and "daily" in sg else pd.DataFrame({"note": ["staging off or nothing was missed"]})
        mt.to_excel(xw, sheet_name="Missed_Staging", index=False)
        sd.to_excel(xw, sheet_name="Staging_Daily", index=False)
        wb = xw.book
        for name, df in (("README", None), ("Summary", summ), ("Inputs", inputs), ("Outbound_Trucks", outs), ("Pieces", pieces), ("Reroutes", reroutes if reroutes is not None else pd.DataFrame({"note": [""]})), ("Daily_Summary", daily),
                         ("Floor_By_Bay", floor_tbl), ("Inbound_Bays", inbound_bay), ("Checks", checks), ("Missed_Staging", mt), ("Staging_Daily", sd)):
            if df is not None:
                style(wb[name], df, freeze=name not in ("Summary", "Inputs", "Checks"))
        wb["README"].column_dimensions["A"].width = 18; wb["README"].column_dimensions["B"].width = 120
        wb["Summary"].column_dimensions["A"].width = 76; wb["Inputs"].column_dimensions["A"].width = 30; wb["Inputs"].column_dimensions["B"].width = 140
        wb["Checks"].column_dimensions["A"].width = 76


# ----------------------------------------------------------------------------------------------
# THE RUN: inbound trailers -> sorting -> outbound trailers
# ----------------------------------------------------------------------------------------------
def find_input(name: str, arg=None):
    """A file of inputs/: the one given with an option, else inputs/ next to this file, else the current folder."""
    if arg:
        return Path(arg)
    for f in (DATA / name, HERE / "inputs" / name, Path.cwd() / name, Path.cwd() / "inputs" / name):
        if f.exists():
            return f
    return None



def concat_parcels(P0, A):
    """Base parcels plus the parcels that come out of the staging boxes (arrays in the same layout)."""
    if A is None:
        return {k: v for k, v in P0.items() if k != "k_plan"}
    return {k: np.concatenate([v, (A[k] if k in A else np.zeros(len(A["emit"]))).astype(v.dtype)]) for k, v in P0.items() if k != "k_plan"}


def stage_step(hc, Pc, S, L, outs, win, tab, n_in, base_load, pol=None):
    """The missed parcels of one run: Dispatch gives each one a trip, the staging box releases it when that trip's trailer has docked.
    SOCKET 10 (agentic, pol given): Load picks the trip and the pick order (L3) from the room Dispatch offers on same-day trips (D5, DLM8)."""
    mm = missed_mask(hc, Pc, S, win, L)
    mi = np.flatnonzero(mm)
    k0 = Pc["out_truck"][mi].astype(int); typ = Pc["type"][mi].astype(int)
    t_miss = outs["depart_min"].to_numpy(dtype=float)[k0]                      # the parcels are put into the box when their trailer has left
    # HUB_140K_AG: ROOM = what each trip REALLY carries in this run (its own parcels loaded, staged ones not counted), not its planned load
    first = np.asarray(Pc["trailer"]) < n_in
    real_load = np.bincount(np.asarray(Pc["out_truck"])[first & ~mm], minlength=len(win))
    phase = np.zeros(len(mi), dtype=int)
    if pol is not None and pol.get("assign_missed"):
        room_from = base_load if pol.get("d5_booked") else real_load          # LIVE_BUILD: D5 books from what is booked (the plan), not from the end of the run
        target, sh, dy, earliest_ag = pol["assign_missed"](typ, k0, t_miss, tab, win, room_from, hc.stage_room, Pc["grp"][mi] if "grp" in Pc else None)
        phase[target >= 0] = 3                                                 # D5 (agentic): same day allowed
    else:
        info = {}
        target, sh, dy = dispatch.assign_missed(typ, k0, t_miss, tab, win["P_min"].to_numpy(dtype=float), real_load, hc.stage_room,
                                                U_min=win["U_min"].to_numpy(dtype=float), close_min=hc.close_min, info=info)
        phase = info["phase"]
        earliest_ag = None
    box = 1 - (win["bay"].to_numpy()[k0] - 1) // hc.bays_per_out_arm           # HUB_140K_SORT (was // 3). West box (0) beside the south-west arm, east box (1) beside the north-east arm
    pref = box.copy()
    has = target >= 0
    dock = win["dock_min"].to_numpy(dtype=float)
    t_rel = np.full(len(mi), np.nan); placed = np.zeros(len(mi), dtype=bool); over = np.zeros(len(mi), dtype=bool)
    if has.any():
        prio = np.column_stack([sh, np.where(has, dock[np.where(has, target, 0)], 0.0), np.arange(len(mi))])
        tr, pl, bx, ov = staging_release(hc, box[has], t_miss[has], dock[target[has]], prio[has])
        t_rel[has] = tr; placed[has] = pl; box[has] = bx; over[has] = ov
    earliest = (dy + 1) * 1440 + np.array([dispatch.SHIFT_START[int(x)] for x in sh], dtype=float) if earliest_ag is None else earliest_ag
    stop_ok = np.where(has, np.asarray(tab)[k0 * 0 + np.where(has, target, 0), typ] >= 0, False)
    if pol is not None and pol.get("assign_missed") and pol.get("d5_booked"):
        real_load = np.asarray(base_load)                                       # LIVE_BUILD: the room D5 counted on (the bookings)
    return {"pref_box": pref, "mi": mi, "k0": k0, "typ": typ, "t_miss": t_miss, "target": target, "shift": sh, "day": dy, "box": box, "t_rel": t_rel, "placed": placed, "over": over,
            "earliest": earliest, "stop_ok": stop_ok, "phase": phase, "real_load": real_load}


def staging_passes(hc, P0, win, trk, tab, nst, alt, n_in, base_load, max_pass=12, inb=None, tab_open=None, pol=None):
    """Parcels that are missed go to the staging boxes and come back on another trip, which can make that trip miss parcels too. So the run is repeated
    with the staged parcels of the previous run until the same parcels are staged on the same trips (a few passes; each takes seconds)."""
    A = None; runs = None; sig_prev = None; stg = None; converged = not hc.staging
    for it in range(1, max_pass + 1):
        A_used, runs_used = A, runs                                              # HUB_140K_AG: the staged parcels THIS pass runs with (returned if the passes do not settle)
        Pc = concat_parcels(P0, A)
        Pc["k_plan"] = Pc["out_truck"].copy()
        stage = tab[Pc["out_truck"], Pc["type"]]
        if (stage < 0).any():
            raise ValueError("a parcel's destination is not a stop of the route of its outbound trailer")
        if pol is not None:
            pol["ev"] = []                                                       # the agents read the events of this pass only
            if pol.get("live"):                                                  # LIVE_BUILD: real parcels first, then the staged ones (with the time each went into the box)
                pol["n_real_parcels"] = len(P0["emit"]); pol["box_t"] = pol.get("box_t_next")
        S = simulate_sorting(hc, Pc, win, stage if hc.lifo else None, nst if hc.lifo else None, alt=alt if hc.alt_routes else None, inb=inb, pol=pol)
        Pc["emit"] = S["emit"]; Pc["in_arm"] = S["in_arm"]; Pc["d_in"] = S["d_in"]                  # when the bays released the parcels (they may have paused)
        Pc["out_truck"] = S["k"]
        L = load_times(hc, Pc, S, win, pol=pol)
        outs = truck_outcomes(hc, Pc, S, win, trk, L)
        if not hc.staging:
            return Pc, S, L, outs, None, None, None, 1, True
        stg = stage_step(hc, Pc, S, L, outs, win, tab if tab_open is None else tab_open, n_in, base_load, pol=pol)     # tab_open: a trailer whose stop is cut by a closed road is no target for it
        pl = stg["placed"]
        sig = (tuple(stg["box"][pl].tolist()), tuple(stg["mi"][pl].tolist()), tuple(stg["target"][pl].tolist()), tuple(np.round(stg["t_rel"][pl], 6).tolist()))
        print(f"    pass {it}: {int(len(stg['mi'])):,} parcels missed, {int(pl.sum()):,} placed in the staging boxes")
        if sig == sig_prev:
            converged = True
            break
        if pol is not None and pol.get("live"):                                  # LIVE_BUILD: the live decisions answer the box parcels, which answer the misses:
            seen_sig = pol.setdefault("_seen_sig", {})                           # a repeat of an older pass means a cycle, so further passes change nothing
            if sig in seen_sig:
                pol["stage_cycle"] = (seen_sig[sig], it, int(len(stg["mi"])))
                print(f"    the passes repeat (pass {it} = pass {seen_sig[sig]}): a cycle of {it - seen_sig[sig]} passes; the last pass is kept")
                break
            seen_sig[sig] = it
        sig_prev = sig
        if pl.any():
            A, runs, src = staged_parcels(hc, stg["t_rel"][pl], stg["box"][pl], stg["target"][pl], stg["typ"][pl], Pc["grp"][stg["mi"][pl]], n_in,
                                          orig=Pc["orig_P"][stg["mi"][pl]] if "orig_P" in Pc else None)
            if pol is not None and pol.get("live"):
                pol["box_t_next"] = stg["t_miss"][pl][src]
        else:
            A, runs = None, None
            if pol is not None and pol.get("live"):
                pol["box_t_next"] = None
    if not converged:                                                         # HUB_140K_AG: Pc ran with A_used / runs_used; the A / runs just made are for a next pass that never ran
        return Pc, S, L, outs, stg, runs_used, A_used, it, converged
    return Pc, S, L, outs, stg, runs, A, it, converged


def run_hub(cfg, bcfg, log, plan_path, out: Path, seed=1, hc=None, template=None, scenario=None, trucks=None, reassign=True, policy=None, same_rules=None, settings=None):
    """log = the inbound bay log from bay_model.simulate_bays. Writes hub_results.xlsx and the run's hub data (hub_data.js, shown in outputs/hub_dashboard.html) into `out`."""
    hc = hc or SortingConfig()
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    inst, asg, trips = load_planning.read_parcel_plan(Path(plan_path))          # LOAD PLANNING: which trailer takes which parcels
    win = dispatch.read_windows(Path(plan_path), inst)                         # DISPATCH: dock / P / L / U of every trailer
    trk = load_planning.trailer_routes(trips, win)
    keep = set(log["truck_id"])
    asg = asg[asg["group_id"].str[:-2].isin(keep)]
    ok_match, why = compare_inbound_plan(log, asg)
    arrival = None
    if not ok_match:
        # OPERATING PROCEDURE 4 - ASSIGN AT ARRIVAL: the parcels per inbound trailer and destination differ from the plan, so the plan's
        # execution rules place them (planned trip, alternate 1, 2, roll; room 1,200). The plan itself (trips, doors, P, L, U, due times) does not move.
        print("ASSIGN AT ARRIVAL: the parcels per inbound trailer and destination differ from the plan (" + why.split(";")[0] + ")")
        arrival = load_planning.assign_at_arrival(Path(plan_path), log, reassign=reassign)
        asg, inst = arrival["asg"], arrival["inst"]
        win = dispatch.read_windows(Path(plan_path), inst)
        trk = load_planning.trailer_routes(trips, win)
        ok_match, why = compare_inbound_plan(log, asg)
        arrival["every_parcel_placed"] = bool(ok_match)
        print("    " + "  ".join(f"{k} {v:,}" for k, v in arrival["groups"].groupby("used")["parcels"].sum().items()) +
              f"  |  on another trailer than the plan gave them: {arrival['moved_vs_plan']:,}  |  rules reproduce the plan on the planned counts: {arrival['same_as_plan']}")
    road = None
    rcl = getattr(bcfg, "road_closures", None) or []
    if rcl and ok_match:
        # OPERATING PROCEDURE 5 - ROAD CLOSED (known before the day): a trailer that would drive a closed road while it is closed cannot reach the stops after it.
        # Their parcels go to another trip of their freight group that avoids the road, arrives by the due time and has room; the rest stay with the trailer
        # and are left at its bay for the staging box (next day, same shift). The plan itself (trips, doors, P, L, U, due times) does not move.
        road = load_planning.road_closed(Path(plan_path), asg, rcl, g2fg_extra=(arrival or {}).get("g2fg"))
        asg, inst = road["asg"], road["inst"]
        win = dispatch.read_windows(Path(plan_path), inst)
        trk = load_planning.trailer_routes(trips, win)
        ok_match, why = compare_inbound_plan(log, asg)
        print(f"ROAD CLOSED: {len(road['hits'])} trailers would drive a closed road (stops cut); parcels for their cut stops: {road['on_cut']:,}, "
              f"to an alternate trip: {road['moved']:,}, left for the staging box: {road['boxed']:,}")
    if not ok_match:
        raise ValueError("these inbound trailers do not match the truck plan: " + why)
    tidx = {t: i for i, t in enumerate(win["truck_id"])}

    print("Building the parcels ...")
    P, seqs = build_parcels(cfg, bcfg, hc, log, asg, tidx, seed)
    used = np.unique(P["out_truck"])
    if len(used) != len(win):                           # a shorter run: keep only the outbound trucks that have parcels
        remap = -np.ones(len(win), dtype=int); remap[used] = np.arange(len(used))
        win = win.iloc[used].reset_index(drop=True); trk = trk.iloc[used].reset_index(drop=True)
        P["out_truck"] = remap[P["out_truck"]].astype(np.int32)
        win["planned_load"] = np.bincount(P["out_truck"], minlength=len(win))
    win = dispatch.apply_bay_closures(win, getattr(bcfg, "out_closures", []) or [], hc.close_min)         # outbound bay closed -> the trailer waits in the yard
    if (win["dock_wait_min"] > 1e-9).any():
        print(f"    OUTBOUND BAY CLOSED: {int((win['dock_wait_min'] > 1e-9).sum())} trailers waited in the yard for their bay, {int(win['no_dock'].sum())} could not dock in time")
    print(f"    {len(P['emit']):,} parcels, {len(win):,} outbound trailers")
    routes, nst, tab = stage_tables(cfg, trk)
    if (tab[P["out_truck"], P["type"]] < 0).any():
        raise ValueError("a parcel's destination is not a stop of the route of its outbound trailer")
    tab_open = None; cutk = None
    if road is not None:                                                             # stops a closed road cuts from a trailer: its parcels for them are never loaded,
        types = list(cfg.types)                                                      # and no re-routed or staged parcel is sent there
        cutk = np.zeros(tab.shape, dtype=bool)
        for i, t in enumerate(win["truck_id"]):
            for d in road["hits"].get(t, ((),))[0]:
                if d in types:
                    cutk[i, types.index(d)] = True
        P["cut"] = cutk[P["out_truck"], P["type"]]
        tab_open = np.where(cutk, -1, tab)
    print("Moving the parcels through arm, loop, arm and bay" + (" (LIFO load order, last stop first)" if hc.lifo else "") + (", missed parcels through the staging boxes ..." if hc.staging else " ..."))
    cand_fg, off_trip, g2fg = load_planning.read_alternates(Path(plan_path))
    if arrival is not None:
        g2fg.update(arrival["g2fg"])                                                   # a destination new on a trailer: its freight group (destination x ready hour)
    alt = alt_tables(hc, cfg, P, win, log, asg, tab if tab_open is None else tab_open, cand_fg, off_trip, g2fg)          # also sets P["grp"]
    P["mv0"] = np.zeros(len(P["emit"]), dtype=np.int8)
    P["orig_P"] = win["P_min"].to_numpy(dtype=float)[np.asarray(P["out_truck"], dtype=int)]      # HUB_140K_AG: planned departure of each parcel's first trip (for "more than a day late")
    n_in = len(log)
    inb = {"n": n_in, "arr": log["arrival_min"].to_numpy(dtype=float), "load": log["parcels_on_truck"].to_numpy(dtype=int), "bcfg": bcfg,
           "key": ([(np.floor(x / 5.0), y, z, w) for x, y, z, w in zip(log["prio_score_min"], log["load_stage"], log["arrival_min"], log["truck_id"])]   # PRIO_HOOK
                   if "prio_score_min" in log else None)}      # the inbound bays run inside the sorting loop (agentic: the Inbound agent's I1 keys replace this order)
    _late = log["late_min"].fillna(0.0).to_numpy(dtype=float) if "late_min" in log else np.zeros(n_in)                  # LIVE_BUILD: Inbound's timetable (what it knows before a truck arrives)
    inb["late"] = _late; inb["sched"] = inb["arr"] - _late
    base_load = np.bincount(P["out_truck"], minlength=len(win))                         # what the plan puts on every trailer: the room Dispatch counts on
    if policy is None and same_rules is not None:                                       # SAME_RULES_B: run B = conventional + Dispatch's rules (same_rules.py), no messages
        import same_rules as SR
        ctx = dict(hc=hc, cfg=cfg, bcfg=bcfg, P=P, win=win, trk=trk, tab=tab, nst=nst, asg=asg, log=log, cand_fg=cand_fg, off_trip=off_trip, g2fg=g2fg,
                   tab_open=tab_open, n_in=n_in, base_load=base_load, inb=inb, staging_passes=staging_passes, alt_tables=alt_tables)
        print("RUN B: conventional workflow + Dispatch rules " + ", ".join(str(r) for r in same_rules) + (" (none)" if not same_rules else "") + "; no messages between functions")
        P, S, L, outs, stg, runs, A, npass, conv, win, alt = SR.run(ctx, tuple(same_rules))
    elif policy is None:                                                                # CONVENTIONAL workflow: today's rules at every socket
        P, S, L, outs, stg, runs, A, npass, conv = staging_passes(hc, P, win, trk, tab, nst, alt, n_in, base_load, inb=inb, tab_open=tab_open)
    else:                                                                               # AGENTIC workflow: the agents (agents/) answer at the sockets
        ctx = dict(hc=hc, cfg=cfg, bcfg=bcfg, P=P, win=win, trk=trk, tab=tab, nst=nst, asg=asg, log=log, cand_fg=cand_fg, off_trip=off_trip, g2fg=g2fg,
                   tab_open=tab_open, n_in=n_in, base_load=base_load, inb=inb, staging_passes=staging_passes, alt_tables=alt_tables)
        P, S, L, outs, stg, runs, A, npass, conv, win, alt = policy.run_rounds(ctx)
    if not conv:
        print("    WARNING: the staging passes did not settle (the last pass is shown)")
    # the inbound bays ran inside the loop: if the loop stopped them (arm full) the pauses are part of the bay model from now on, and every output shows them
    inb_run = S["inb"]
    bcfg.pauses = {int(j): [tuple(w) for w in ws] for j, ws in inb_run["pauses"].items()}
    log_in = log
    if policy is not None:                                                              # agentic: the bays ran with Prio and crew moves inside the loop; the log is that run
        log = policy.inbound_log(log, inb_run, bcfg)
        same_bays = policy.prio_check(log)
    elif trucks is not None:
        log = inbound.simulate_bays(cfg, bcfg, trucks)
        same_bays = bool(np.allclose(log["start_min"].to_numpy(), inb_run["start"], atol=1e-6) and np.allclose(log["end_min"].to_numpy(), inb_run["end"], atol=1e-6)
                         and (log["bay_index"].to_numpy() == inb_run["bay"]).all())
    else:
        same_bays = True
    npz = sum(len(w) for w in bcfg.pauses.values())
    if npz:
        print(f"    LOOP FULL: the inbound arm backed up {npz} times ({sum(b - a for w in bcfg.pauses.values() for a, b in w):,.0f} min in total); unloading paused each time until the arm had room")
    is_stg = P["trailer"] >= n_in
    nrun = 0 if runs is None else len(runs)
    log_ext = log
    if nrun:
        pseudo = pd.DataFrame({"truck_id": [f"STG-{'W' if b == 0 else 'E'}-{i + 1:03d}" for i, b in enumerate(runs["box"])],
                               "arrival_min": runs["start_min"], "start_min": runs["start_min"], "end_min": runs["start_min"] + runs["parcels"] / hc.stage_rate,
                               "bay_index": bcfg.n_bays + runs["box"], "late_min": 0.0})
        cols = ["truck_id", "arrival_min", "start_min", "end_min", "bay_index"] + (["late_min"] if "late_min" in log else [])
        log_ext = pd.concat([log[cols], pseudo[cols]], ignore_index=True)
    ntr = len(win)
    sin_ = np.bincount(P["out_truck"][is_stg], minlength=ntr)
    pos = outs.columns.get_loc("rerouted_out") + 1 if "rerouted_out" in outs else outs.columns.get_loc("parcels_sorted_to_trailer") + 1
    outs.insert(pos, "staged_in", sin_)
    print("Trailer outcomes and tables ...")
    pieces = piece_table(hc, P, S, win, asg, log_ext, list(cfg.types))
    stginfo = staging_info(hc, P, S, L, win, outs, stg, alt, n_in, is_stg, npass, conv)
    summ = summarise(hc, P, S, outs, pieces, win, asg, L, stginfo, scenario=scenario, log=log, bcfg=bcfg, cfg=cfg, arrival=arrival, road=road, alt=alt, n_in=n_in)
    checks = run_checks(hc, P, S, outs, win, L, stginfo, agentic=policy is not None, rules=same_rules,
                        d5_same_day=(None if (policy is None or not getattr(policy, "live", False)) else bool(policy.settings["switches"]["D5_same_day"])))   # LIVE_BUILD: D5 off = the conventional rule and its check
    _oc = getattr(bcfg, "out_closures", []) or []
    _bay0 = win["bay"].to_numpy(dtype=int) - 1; _dk = win["dock_min"].to_numpy(dtype=float); _nd = win["no_dock"].to_numpy(dtype=bool)
    _in_closed = [k for k in range(len(win)) if not _nd[k] and any(b == _bay0[k] and a <= _dk[k] < e - 1e-9 for b, a, e in _oc)]
    checks.loc[len(checks)] = ["No outbound trailer docks at a bay while it is closed (a trailer already docked finishes)", len(_in_closed) == 0]
    if policy is None:
        _early = bool((win["dock_min"].to_numpy(dtype=float) >= win["dock_plan_min"].to_numpy(dtype=float) - 1e-9).all())
        checks.loc[len(checks)] = ["No outbound trailer docks before its planned dock time; plan values (P, L, U) are unchanged" + ("" if not same_rules or 2 not in same_rules else " (run B: U follows rule 2)"), _early]
        checks.loc[len(checks)] = ["The inbound bay model (with the unloading pauses) gives the same starts, ends and bays as the bays run inside the sorting loop", same_bays]
        if same_rules is not None:                                                     # SAME_RULES_B
            import same_rules as SR
            for c in SR.checks(tuple(same_rules), win, outs, P, S, L):
                checks.loc[len(checks)] = c
    else:
        for c in policy.agent_checks(win, outs, P, S, L):
            checks.loc[len(checks)] = c
        checks.loc[len(checks)] = ["Yard order = the baseline rule (Prio; FCFS with --inbound-rule fcfs): every trailer started had the lowest key of the trailers in the yard at that moment", same_bays]
    if arrival is not None:
        for c in arrival_checks(arrival, asg, trips, plan_path):
            checks.loc[len(checks)] = c
        bcfg.scenario["plan_load"] = {str(k): [int(v), int(arrival["plan_load"].get(k, 0))] for k, v in zip(arrival["inst"]["truck_id"], arrival["inst"]["planned_load"])
                                      if int(v) != int(arrival["plan_load"].get(k, 0))}           # the dashboards show the trailers whose load differs from the plan
    if road is not None:
        for c in road_checks(road, P, L, win, cutk, plan_path):
            checks.loc[len(checks)] = c
        ncut = dict(zip(outs["truck_id"], outs["left_behind_stop_cut_by_road"]))
        mv = road["trailers"].set_index("truck_id")["to_alternate"].to_dict()
        bcfg.scenario["road"] = {"closures": [[f"{a}-{b}", round(f, 1), round(e, 1)] for a, b, f, e in rcl],            # the dashboard shows the closures and the trailers they hit
                                 "cut": {t: [" ".join(v[0]), v[1], int(ncut.get(t, 0)), int(mv.get(t, 0))] for t, v in road["hits"].items() if t in ncut}}

    day_of = (S["t_bay"] // 1440 + 1).astype(int)
    dd = pd.DataFrame({"day": day_of, "delay": S["t_bay"] - S["t_free"], "lap": S["passes"] > 0})
    daily = dd.groupby("day").agg(parcels=("delay", "size"), mean_sorting_delay_min=("delay", "mean"), p95_sorting_delay_min=("delay", lambda x: np.percentile(x, 95)),
                                  parcels_on_extra_lap=("lap", "sum")).round(3).reset_index()
    oday = (outs["P_min"] // 1440 + 1).astype(int)
    daily["trailers_departing"] = daily["day"].map(outs.groupby(oday).size()).fillna(0).astype(int)
    daily["trailers_held"] = daily["day"].map((outs["held_min"] > 1e-6).groupby(oday).sum()).fillna(0).astype(int)
    daily["parcels_left_behind"] = daily["day"].map(outs["parcels_left_behind"].groupby(oday).sum()).fillna(0).astype(int)
    daily["missed_outstanding_end_of_day"] = kpi_page.pending_missed(stginfo, outs, (daily["day"].to_numpy() * 1440).tolist()) if len(daily) else []   # HUB_140K_AG: pending at the end of the day
    daily["parcels_more_than_a_day_late"] = daily["day"].map((stginfo or {}).get("late1d_by_day", {})).fillna(0).astype(int) if len(daily) else []   # HUB_140K_AG: by day of the first trip's P
    fb = pd.DataFrame({"bay": S["ob"] + 1, "lap": S["passes"] > 0, "over": S["floor_flag"] == 2, "staged": S["floor_flag"] >= 1})
    floor_tbl = fb.groupby("bay").agg(parcels=("lap", "size"), parcels_staged_on_floor=("staged", "sum"), parcels_on_extra_lap=("lap", "sum"),
                                      parcels_to_overflow=("over", "sum")).reset_index()
    floor_tbl.insert(1, "arm", (floor_tbl["bay"] - 1) // hc.bays_per_out_arm + 1)   # HUB_140K_SORT (was // 3)
    floor_tbl["peak_floor"] = S["floor_peak"]
    floor_tbl["floor_capacity"] = hc.bay_floor_capacity
    t = inbound.build_bay_tables(cfg, bcfg, log)
    xlsx = out / "hub_results.xlsx"
    mvd = S["moves"] > 0
    if mvd.any():
        ty = np.array(list(cfg.types))[P["type"][mvd]]
        rr = (pd.DataFrame({"from_trailer": win["truck_id"].to_numpy()[P["k_plan"][mvd]], "from_route": win["route"].to_numpy()[P["k_plan"][mvd]],
                            "to_trailer": win["truck_id"].to_numpy()[S["k"][mvd]], "to_route": win["route"].to_numpy()[S["k"][mvd]], "destination": ty,
                            "rode_loop_first": S["rot"][mvd] > 0})
              .groupby(["from_trailer", "from_route", "to_trailer", "to_route", "destination"]).agg(parcels=("rode_loop_first", "size"), rode_loop_until_bay_assigned=("rode_loop_first", "sum")).reset_index()
              .sort_values("parcels", ascending=False))
    else:
        rr = None
    write_excel(xlsx, hc, bcfg, summ, outs, pieces, daily, floor_tbl, t["bay"], checks, rr, stginfo)

    kpi = kpi_page.kpi_data((scenario or {}).get("case", "BASE"), (scenario or {}).get("text", ""), outs, log, S, stginfo, cfg.n_days, hc.loop_capacity, n_in)
    kpi["workflow"] = "agentic" if policy is not None else ("same-rules" if same_rules is not None else "conventional")   # SAME_RULES_B
    if same_rules is not None:
        kpi["rules"] = [int(r) for r in same_rules]
    kpi_page.write_kpi_json(out, kpi)                                              # the six KPIs of this run (the KPI page reads it)
    from dashboard import kpi_extra                                                # LIVE_BUILD: the three added measures (both workflows), kpi_extra.json
    kpi_extra.write(out, kpi_extra.compute(P, S, L, outs, win, alt, missed_mask(hc, P, S, win, L), S.get("live"), settings))
    from dashboard import run_files                                                # LIVE_BUILD: run_info.json, checks.csv, trailers.json for the dashboard
    run_files.write(out, (scenario or {}).get("case", "BASE"), settings or {}, (settings or {}).get("seeds"), (settings or {}).get("t_start", time.time()),
                    P, S, L, outs, win, checks, n_in)
    agents_payload = None
    if policy is not None:                                                              # what the agents said to each other and what they decided
        agents_payload = policy.write_outputs(out, dict(P=P, S=S, L=L, outs=outs, win=win, log=log, stg=stg, stginfo=stginfo, cfg=cfg, hc=hc, bcfg=bcfg, n_in=n_in, scenario=scenario, trk_routes=trk["route_stops"].tolist()))
        policy.add_excel(xlsx)                                                       # sheets Agent_Log, Agent_Requests, Agent_Decisions, Agent_Rounds

    if same_rules is not None:                                                          # SAME_RULES_B: run B writes no hub dashboard (the dashboards stay A and C);
        import same_rules as SR                                                         # its numbers are in hub_results.xlsx, kpi.json and the KPI page
        rows = [[r, SR.RULES[r], "on" if r in same_rules else "off"] for r in SR.RULES]
        with pd.ExcelWriter(xlsx, engine="openpyxl", mode="a", if_sheet_exists="replace") as w:
            pd.DataFrame(rows, columns=["rule", "Dispatch rule (run B = conventional + these rules, no messages)", "in this run"]).to_excel(w, sheet_name="Same_Rules", index=False)
        print("\n" + "=" * 78 + "\nSORTING AND OUTBOUND  |  headline numbers  (run B)\n" + "=" * 78)
        print(summ.to_string(index=False))
        print("\nChecks:", "all passed" if checks["passed"].all() else "SOME FAILED")
        print(checks.to_string(index=False))
        return {"log": log, "P": P, "S": S, "L": L, "outs": outs, "pieces": pieces, "summary": summ, "checks": checks, "xlsx": xlsx, "page": None,
                "payload": None, "win": win, "trk": trk}
    print("Writing the hub dashboard ...")
    payload = hub_page.dashboard_payload(cfg, bcfg, hc, log_ext, P, S, win, trk, asg, outs, L, stginfo=stginfo, n_real=len(log), agents=agents_payload)
    sc_ = getattr(bcfg, "scenario", None) or {}
    case_ = sc_.get("case", out.name)
    if sc_.get("links"):                                                                # LIVE_BUILD: ONE hub dashboard for every run, outputs/hub_dashboard.html;
        (out / "hub_dashboard.html").unlink(missing_ok=True)                            # each conventional or agentic run adds its data file to it
        if out.parent.name in ("conventional", "agentic"):
            hub_page.write_hub_data(out / "hub_data.js", payload, out.parent.name + "|" + case_)
            page = hub_page.write_hub_shell(out.parent.parent, template, last=case_ + ("/agentic" if out.parent.name == "agentic" else ""))
            page_hash = "#" + case_ + ("/agentic" if out.parent.name == "agentic" else "")
        else:                                                                           # one-off and check runs: numbers and run page only
            page = None; page_hash = ""
        ok = page is not None
    else:                                                                               # --out FOLDER: one self-contained page with the data inside
        page = out / "hub_dashboard.html"; page_hash = "#agentic" if policy is not None else ""
        ok = hub_page.write_hub_dashboard(page, payload, template, workflow="ag" if policy is not None else "conv")

    print("\n" + "=" * 78 + "\nSORTING AND OUTBOUND  |  headline numbers\n" + "=" * 78)
    print(summ.to_string(index=False))
    print("\nChecks:", "all passed" if checks["passed"].all() else "SOME FAILED")
    print(checks.to_string(index=False))
    return {"log": log, "P": P, "S": S, "L": L, "outs": outs, "pieces": pieces, "summary": summ, "checks": checks, "xlsx": xlsx, "page": page if ok else None,
            "page_hash": page_hash, "payload": payload, "win": win, "trk": trk}


def replan(a):
    """Re-make inputs/truck_plan.xlsx from the inbound file: due times -> trip plan (about 13 min) -> doors and dispatch windows."""
    inputs = DATA; inputs.mkdir(exist_ok=True)
    xin = find_input("inbound_assignment.xlsx", a.inbound_xlsx)
    if xin is None:
        raise SystemExit("--replan needs inputs/inbound_assignment.xlsx (or --inbound-xlsx).")
    due_dir = inputs / "due_output"
    print("=" * 78 + "\nSTEP 1 of 3  Load Planning: due times\n" + "=" * 78)
    load_planning.main_due_times(["--inbound-xlsx", str(xin), "--days", "7", "--out", str(due_dir)])
    shutil.copy(due_dir / "due_times.xlsx", inputs / "due_times.xlsx")
    plan = inputs / "truck_plan.xlsx"
    print("\n" + "=" * 78 + "\nSTEP 2 of 3  Load Planning: trip schedule (optimiser, about 13 minutes)\n" + "=" * 78)
    load_planning.main_load_plan(["--due-xlsx", str(inputs / "due_times.xlsx"), "--out", str(plan)])
    print("\n" + "=" * 78 + "\nSTEP 3 of 3  Dispatch: doors and windows\n" + "=" * 78)
    dispatch.main_dispatch(["--plan", str(plan), "--due-xlsx", str(inputs / "due_times.xlsx")])
    print(f"\nNew plan written: {plan}\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Hub: inbound bays, sorting loop and outbound bays with the team's truck plan.")
    ap.add_argument("--U", type=float, default=None, help="unloading speed, parcels/min per inbound bay")
    ap.add_argument("--days", type=int, default=None, help="only the first N inbound days (quick test)")
    ap.add_argument("--seed", type=int, default=None, help="seed (order of parcels inside a trailer; inbound model when no files are used)")
    ap.add_argument("--out", default=None, help="output folder (default: outputs/<case>/ next to hub.py)")
    ap.add_argument("--case", default=scenarios.DEFAULT_CASE, choices=list(scenarios.CASES), help="scenario case (default BASE = no scenario). Inbound delay: C1 normal delays, C2 routine delay. Bay closure: BC1 random inbound and outbound bay closures. Demand variation: D1 mild / D2 routine / D3 severe volume spike. Road closure: R1 one / R2 routine / R3 daily 2-hour road closures")
    ap.add_argument("--closure-seed", type=int, default=scenarios.DEFAULT_SEED, help="seed of the bay closure draw (default 583)")
    ap.add_argument("--delay-seed", type=int, default=scenarios.DEFAULT_SEED, help="seed of the delay draw (default 583; the same trailers are late in every case and every workflow)")
    ap.add_argument("--demand-seed", type=int, default=scenarios.DEMAND_SEED, help="seed of the demand-variation draw (default 583; the same spike days, destinations and factors in every D case and every workflow)")
    ap.add_argument("--inbound-rule", choices=["prio", "fcfs"], default="prio", help="PRIO_HOOK: inbound unload order. prio (BASELINE, Inbound's Prio rule) -> outputs/<case>/; fcfs (old first come, first served, for comparison) -> outputs_fcfs/<case>/")
    ap.add_argument("--road-seed", type=int, default=scenarios.ROAD_SEED, help="seed of the road-closure draw (default 583; the same closures in every workflow; R1's closure is also in R2 and R3)")
    ap.add_argument("--no-reassign", action="store_true", help="comparison run: when the parcels differ from the plan, keep the plan's trailers and proportions with no room check (instead of procedure 4, assign at arrival)")
    ap.add_argument("--no-open", action="store_true", help="do not open the dashboard in the browser at the end")
    ap.add_argument("--inbound-xlsx", default=None, help="inbound workbook (default: inputs/inbound_assignment.xlsx)")
    ap.add_argument("--plan", default=None, help="truck plan (default: inputs/truck_plan.xlsx)")
    ap.add_argument("--replan", action="store_true", help="re-make inputs/truck_plan.xlsx first (about 14 minutes; needs scipy and highspy)")
    ap.add_argument("--floor-hard", type=int, default=None, help="hard limit of a bay floor incl. overflow (e.g. 1200): at the limit a parcel is re-routed (default: no hard limit)")
    ap.add_argument("--floor-capacity", type=int, default=None, help="parcels one outbound bay floor can hold (default 600, a placeholder)")
    ap.add_argument("--no-alternates", action="store_true", help="Sorting never re-routes a parcel: every parcel stays on the trip the plan chose")
    ap.add_argument("--alt-laps", type=int, default=None, help="laps a parcel may ride while it waits for its alternate trip's bay to be assigned (default 3)")
    ap.add_argument("--stage-rate", type=float, default=None, help="parcels/min one staging box puts back on the loop (default: SortingConfig.stage_rate)")   # HUB_140K_AG
    ap.add_argument("--no-stage-overflow", action="store_true", help="staging boxes are hard-limited (200 each): when both are full the parcel is not placed (backup truck) instead of overflowing")
    ap.add_argument("--no-backpressure", action="store_true", help="the loop never pauses the unloading: parcels just queue at the arm junction without limit (comparison run)")
    ap.add_argument("--loop-capacity", type=int, default=None, help="what-if: loop capacity in parcels (default 200 = length / pitch)")
    ap.add_argument("--no-staging", action="store_true", help="no missed-parcel staging boxes: parcels left behind need a backup truck (comparison run)")
    ap.add_argument("--no-lifo", action="store_true", help="switch the LIFO load order off (parcels are loaded as they arrive at the outbound bay)")
    ap.add_argument("--early-full", action="store_true", help="comparison run (version-2 rule): a full trailer leaves as soon as it is loaded, even before P. Default: every trailer leaves at or after P")
    ap.add_argument("--floor-rate", type=float, default=None, help="conveyor-to-floor speed, parcels/min per outbound bay (0 = instant; default 10)")
    ap.add_argument("--load-rate", type=float, default=None, help="loader speed, parcels/min per outbound bay (0 = instant; default 12)")
    ap.add_argument("--inbound-only", action="store_true", help="inbound bays only: trailers from the inbound model, no sorting / outbound part")
    ap.add_argument("--workflow", default="conventional", choices=["conventional", "agentic", "same-rules"], help="conventional = today's rules (the final baseline); agentic = the four agents (agents/) decide at the model's sockets; same-rules = run B: conventional + Dispatch's rules of the agentic run, no messages (same_rules.py). Output: outputs/<case>/, outputs/agentic/<case>/ or outputs/same_rules/<case>/")
    ap.add_argument("--b-rules", default=None, help="run B only: which of Dispatch's rules 1, 2, 3, 6 it uses (default 1236 = all four; e.g. 126 = full trailers wait for P; none = test). See same_rules.py")   # SAME_RULES_B
    ap.add_argument("--rounds", type=int, default=None, help="earlier agentic version only (preset agentic-replay): replay rounds after the live round (default 3; 0 = live round only)")
    ap.add_argument("--preset", default=None, help="conventional | agentic | own-rules (settings.py); also agentic-replay and same-rules (earlier versions) and the one-off run names (agentic__no-hold ...)")   # LIVE_BUILD
    ap.add_argument("--switch", action="append", default=[], help="turn one part on or off, e.g. --switch D3_hold=off (repeatable; see settings.py)")   # LIVE_BUILD
    ap.add_argument("--settings", default=None, help="a settings file (JSON: preset, switches, weights, name)")   # LIVE_BUILD
    ap.add_argument("--test-late", default=None, help="test only (no look-ahead check): TRUCK_ID:MIN makes one inbound truck arrive MIN minutes later than in the case")   # LIVE_BUILD
    ap.add_argument("--name", default=None, help="output folder name under outputs/ (default: the preset, plus the switches changed)")   # LIVE_BUILD
    a, _ = ap.parse_known_args(argv)
    import settings as SET                                                          # LIVE_BUILD: presets and switches
    if a.preset is None and a.settings is None:                                     # the old --workflow flag is an alias
        a.preset = {"conventional": "conventional", "same-rules": "same-rules"}.get(a.workflow, "agentic-replay" if a.rounds is not None else "agentic")
    ST = SET.resolve(a.preset or "conventional", a.switch, a.settings, a.name)
    a.workflow = {"conventional": "conventional", "same-rules": "same-rules"}.get(ST["engine"], "agentic")
    LIVE = ST["engine"] == "live"
    if a.rounds is None:
        a.rounds = 3
    AG = a.workflow == "agentic"
    SAME = a.workflow == "same-rules"                                               # SAME_RULES_B: run B
    if SAME:
        import same_rules as SR
        b_rules = SR.parse(a.b_rules)
    else:
        b_rules = None
    dispatch.FULL_LEAVES_EARLY = bool(a.early_full) or (AG and (not LIVE or ST["switches"]["full_leaves_early"])) or bool(SAME and 3 in b_rules)   # SAME_RULES_B: run B rule 3    # default: every trailer leaves at or after P (professor); --early-full: version-2 rule; agentic D3: a FULL trailer leaves when loaded (owner's decision)

    if a.replan:
        replan(a)
    xin = xplan = None
    why = []              # the reasons, if the sorting/outbound part cannot run (shown in the console)
    if not a.inbound_only:
        try:
            xplan = find_input("truck_plan.xlsx", a.plan)
            if not (xplan and Path(xplan).exists()):
                why = ["Truck plan not found: put the team's truck_plan.xlsx in the inputs/ folder next to hub.py (or use --plan)."]
            else:
                xin, notes = inbound.find_inbound(Path(xplan), a.inbound_xlsx)       # the inbound file whose parcels match the plan
                if xin is None and notes:
                    why = [f"Truck plan: {Path(xplan).name}. No inbound file lines up with it:"] + ["    - " + n for n in notes] + \
                          ["The plan was built on the team's inbound file. Put that inbound_assignment.xlsx in the inputs/ folder (or use --inbound-xlsx) and run again."]
                elif xin is None:
                    why = ["No inbound_assignment.xlsx found (looked in inputs/ next to hub.py and in the current folder).",
                           "The truck plan was built on the team's inbound file. Put it in the inputs/ folder and run again."]
        except Exception as exc:
            xin, why = None, [f"The truck plan and the inbound file could not be read ({exc})."]
        if why:
            print("\n" + "!" * 78)
            for w in why:
                print(w)
            print("Running the inbound bays only, with trailers from the inbound model (inbound.py).")
            print("!" * 78 + "\n")
    hub_mode = (not a.inbound_only) and not why

    cfg, bcfg = Config(), BayConfig()
    if a.seed is not None: cfg.seed = a.seed
    if a.U: bcfg.unload_rate_U = a.U
    bcfg.rule = a.inbound_rule                                                     # PRIO_HOOK
    if xplan:
        bcfg.plan_path = str(Path(xplan).resolve())                                # PRIO_HOOK: the Prio rule reads the plan
    elif bcfg.rule == "prio":
        raise SystemExit("--inbound-rule prio needs the truck plan (inputs/truck_plan.xlsx)")
    base_out = ROOT / ("outputs_fcfs" if a.inbound_rule == "fcfs" else "outputs")      # LIVE_BUILD: outputs/ at the top of the repository
    out = Path(a.out).resolve() if a.out else ((base_out / SR.folder(b_rules) / a.case) if SAME else (base_out / ST["folder"] / a.case)).resolve()   # LIVE_BUILD: outputs/<preset>/<case>/   # HUB_140K_AG: agentic runs in <outputs>/agentic/<case>/; SAME_RULES_B: run B in <outputs>/same_rules/<case>/
    out.mkdir(parents=True, exist_ok=True)
    ST["seeds"] = {"parcel_order": a.seed if a.seed is not None else 1, "delay": a.delay_seed, "closure": a.closure_seed, "demand": a.demand_seed, "road": a.road_seed}
    ST["t_start"] = time.time()
    SET.write_used(ST, out)                                                         # LIVE_BUILD: the settings this run used
    print("SETTINGS  " + SET.describe(ST) + (("  (off because a switch they need is off: " + ", ".join(ST["forced_off"]) + ")") if ST["forced_off"] else ""))

    if hub_mode:
        print(f"Inbound file: {Path(xin).resolve()}\nTruck plan:   {Path(xplan).resolve()}")
        trucks = inbound.load_inbound(cfg, Path(xin), a.days)                  # same trailers the truck plan was built on
        source = f"inbound file {Path(xin).name} + plan {Path(xplan).name}"
    else:
        if a.days: cfg.n_days = a.days
        source = f"inbound.py, seed {cfg.seed}"
    print("=" * 78)
    print(f"HUB MODEL  |  {cfg.n_days} days  |  {source}  |  U = {bcfg.unload_rate_U:g} parcels/min  |  output: {out}")
    print("=" * 78)
    if not hub_mode:
        print("Running the inbound model ...")
        periods, trucks = inbound.run_model(cfg)
    seed = {"demand": a.demand_seed, "closure": a.closure_seed, "road": a.road_seed}.get(scenarios.kind(a.case), a.delay_seed)
    trucks, sc_table, _cl = scenarios.apply_case(a.case, cfg, bcfg, trucks, seed)
    if a.test_late:                                                                 # LIVE_BUILD: the no-look-ahead test moves one truck later
        tid, mn = a.test_late.split(":"); mn = float(mn); m_ = trucks["truck_id"].astype(str) == tid
        if not m_.any():
            raise SystemExit(f"--test-late: no inbound truck {tid}")
        if "late_min" not in trucks:
            trucks["late_min"] = 0.0
        trucks.loc[m_, "arrival_min_in_shift"] += mn; trucks.loc[m_, "late_min"] += mn
        if "arrival_min" in trucks:
            trucks.loc[m_, "arrival_min"] += mn
            trucks = trucks.sort_values(["arrival_min", "truck_id"], kind="stable").reset_index(drop=True)
        print(f"TEST  inbound truck {tid} arrives {mn:g} min later than in case {a.case}")
    bcfg.scenario = {"case": a.case, "groups": scenarios.catalog(), "text": scenarios.describe(a.case), "links": not a.out,      # the hub page of a case lives in outputs/<case>/ (both workflows)
                    "kpiPage": "../../kpi_dashboard.html" if not a.out else "kpi_dashboard.html",   # the dashboards show the scenario buttons and a link to the KPI page
                    "workflow": a.workflow, "commPage": "../../agent_communication.html" if not a.out else "agent_communication.html"}
    if scenarios.is_demand(a.case):                                       # the dashboards mark the inbound trailers whose mix differs from the plan
        bcfg.scenario["mix"] = scenarios._demand.mix_text(sc_table["changes"])
    scenarios.write_tables(a.case, sc_table, out)
    print("SCENARIO  " + scenarios.describe(a.case))
    print("    " + scenarios.summary_text(a.case, sc_table))
    log, tables = inbound.run_inbound_bays(cfg, bcfg, trucks, out)

    hub_page_path = None; kpi_page_path = None; hub_page_hash = ""
    if hub_mode:
        print("\n" + "=" * 78 + "\nSORTING LOOP AND OUTBOUND BAYS\n" + "=" * 78)
        try:
            hc = SortingConfig(lifo=not a.no_lifo, alt_routes=not a.no_alternates, staging=not a.no_staging, stage_overflow=not a.no_stage_overflow, backpressure=not a.no_backpressure)
            if a.stage_rate:
                hc.stage_rate = float(a.stage_rate)
            if a.loop_capacity:
                hc.loop_capacity_limit = a.loop_capacity
            if a.alt_laps is not None:
                hc.alt_max_laps = a.alt_laps
            if a.load_rate is not None:
                hc.load_rate = a.load_rate
            if a.floor_rate is not None:
                hc.floor_rate = a.floor_rate
            if a.floor_hard is not None:
                hc.floor_hard = a.floor_hard
            if a.floor_capacity is not None:
                hc.bay_floor_capacity = a.floor_capacity
            policy = None
            if AG:
                from agents.policy import AgenticPolicy
                policy = AgenticPolicy(case=a.case, rounds=a.rounds, settings=ST if LIVE else None)
            res = run_hub(cfg, bcfg, log, Path(xplan), out, hc=hc, seed=a.seed if a.seed is not None else 1,
                          scenario={"case": a.case, "text": scenarios.describe(a.case), "rows": scenarios.summary_rows(a.case, sc_table)}, trucks=trucks,
                          reassign=not a.no_reassign, policy=policy, same_rules=b_rules, settings=ST)
            log = res["log"]
            if AG:                                                      # agentic: the inbound outputs show the Prio order and the crew help of the run
                log, tables = inbound.run_inbound_bays(cfg, bcfg, trucks, out, log=log)
            elif bcfg.pauses:                                           # unloading was paused somewhere: the inbound outputs must show the final unloading
                log, tables = inbound.run_inbound_bays(cfg, bcfg, trucks, out)
            hub_page_path = res["page"]; hub_page_hash = res.get("page_hash", "")
            root = out.parent.parent if not a.out else out                     # LIVE_BUILD: every run lives in outputs/<preset>/<case>/
            kpi_page_path = kpi_page.write_kpi_page(root, scenarios.catalog(), links=not a.out)      # one KPI page for all the cases run so far (both workflows)
            try:
                from dashboard import agent_page
            except ImportError:
                agent_page = None
            if agent_page is not None:
                agent_page.write_comm_page(root, scenarios.catalog())                               # the agent communication page (agentic cases run so far)
            if not a.out:                                                                            # LIVE_BUILD: the results pages (outputs/index.html, run.html of every run)
                from dashboard import build_index
                build_index.build(root)
        except Exception as exc:
            traceback.print_exc()
            why = [f"The sorting/outbound part stopped with an error: {exc}"]
            print("\n" + "!" * 78 + f"\n{why[0]}\nThe inbound bays part above did run (bay_assignment.xlsx and the charts are written).\n" + "!" * 78)

    print("\n" + "=" * 78 + "\nDONE. Files written:")
    for f in sorted(out.iterdir()):
        print("   ", f)
    if why and not hub_page_path:
        print("\nNOTE: only the inbound bays ran (bay_assignment.xlsx and the charts); there is no dashboard. The sorting loop and the outbound bays were not run (the reason is printed above).")
    page = hub_page_path
    if page:
        print(f"\nDASHBOARD: {page}{hub_page_hash}" + ("   (one dashboard for every run: pick the case and the Agent network switch on the page)" if not a.out else ""))
        if kpi_page_path:
            print(f"KPI PAGE:  {kpi_page_path}")
        if not a.no_open:
            print("Opening it in your browser (if nothing opens, double-click that file).")
            try:
                import webbrowser
                webbrowser.open(page.as_uri() + hub_page_hash)
            except Exception as exc:
                print("   (could not open the browser automatically:", exc, ")")
    elif SAME and kpi_page_path:                                                    # SAME_RULES_B: run B writes no hub dashboard by design
        print(f"\nRUN B: no hub dashboard (by design). Numbers: {out / 'hub_results.xlsx'} and the KPI page:\nKPI PAGE:  {kpi_page_path}")
    else:
        print("\nNo dashboard was written (the sorting loop and the outbound bays did not run).")
    print("=" * 78)
    return log, tables


if __name__ == "__main__":
    main()
