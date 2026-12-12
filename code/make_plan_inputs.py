"""
make_plan_inputs.py  -  rebuild ONLY the plan inputs with the SLACK_NEW settings (no hub run, no scenarios).
HUB_140K: copied from Slack_new/plan_inputs_only unchanged except this docstring; at 140k it gives hub time 135 min
(unloading 600 / 15 = 40 min instead of 60), ready at the doors = arrival + 90 min, 155 trips/day on 22 doors.

    python make_plan_inputs.py              full rebuild: due times -> trip plan (optimiser, about 15 min) -> doors/windows -> inbound links
    python make_plan_inputs.py --links-only only refresh the Plan_Link and Truck_Priority sheets of inputs/inbound_assignment.xlsx
                                            from the truck_plan.xlsx already in inputs/ (seconds)

Writes, in inputs/:
    due_times.xlsx           due time of every inbound group (hub time 135 min at 140k, was 155; promise slack 180 min)
    truck_plan.xlsx          trip schedule, planned trip + alternates, doors, dock / P / L / U, Inbound_Priority
    inbound_assignment.xlsx  SAME trucks, parcels and arrival times (nothing re-drawn); only its two plan sheets,
                             Plan_Link and Truck_Priority, are rewritten from the new plan
Needs: numpy, pandas, openpyxl, matplotlib, and for the full rebuild scipy + highspy.
Settings: load_planning.py (DueConfig, PlanConfig) and dispatch.py; every changed line is marked SLACK_NEW.
"""
import argparse, math, shutil, sys
from pathlib import Path

import openpyxl
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import load_planning as lp
import dispatch

DAY = 1440
from paths import DATA
INP = DATA


def dclock(m):
    tod = (360 + float(m)) % DAY
    return f"D{int(float(m) // DAY) + 1:02d} {int(tod // 60):02d}:{int(round(tod % 60)) % 60:02d}"


def write_df(wb, name, df, style_ws):
    """Replace sheet `name` with df, header styled like `style_ws`."""
    from copy import copy
    pos = wb.sheetnames.index(name) if name in wb.sheetnames else len(wb.sheetnames)
    if name in wb.sheetnames:
        del wb[name]
    ws = wb.create_sheet(name, pos)
    ws.append(list(df.columns))
    for row in df.itertuples(index=False):
        ws.append([None if (isinstance(v, float) and math.isnan(v)) else v for v in row])
    src = style_ws.cell(row=1, column=1)
    for j in range(1, len(df.columns) + 1):
        c = ws.cell(row=1, column=j)
        c.font, c.fill, c.alignment, c.border = copy(src.font), copy(src.fill), copy(src.alignment), copy(src.border)
    ws.freeze_panes = "A2"


def refresh_links(inbound_xlsx: Path, plan: Path, due: Path):
    """Plan_Link + Truck_Priority of the inbound workbook, from the new plan. Same logic as
    planning_tools/build_inbound_week.py step 6, with the hard-coded 90 / 15 / 75 taken from the plan settings."""
    pc, dc = lp.PlanConfig(), lp.DueConfig()
    ready_off = dc.hub_time() - pc.close                    # arrival -> ready at the doors (was 90, now 110)
    TA = pd.read_excel(inbound_xlsx, sheet_name="Truck_Assignment")
    D = int(TA.day.max())
    G = pd.read_excel(due, sheet_name="Group_Due_Times")
    G = G[G.day <= D].copy()
    P = pd.read_excel(plan, sheet_name="Plan")
    SI = pd.read_excel(plan, sheet_name="Sort_Instructions")
    W = pd.read_excel(plan, sheet_name="Dispatch_Windows").set_index("trip_id")
    IP = pd.read_excel(plan, sheet_name="Inbound_Priority")
    G["ready_bay"] = G.arrival_min_from_start + ready_off
    G["w0"] = (G.ready_bay % DAY // pc.window * pc.window).astype(int)
    G["fg_id"] = G.destination + "-" + G.w0.map(lambda m: f"{(360 + m) % DAY // 60:02d}00")
    G["fg_day0"] = (G.ready_bay // DAY) * DAY
    plan_t = {k: list(zip(v.trip_id, v.t_from_fg_day, v.planned_parcels)) for k, v in P.sort_values("t_from_fg_day").groupby("fg_id")}
    si = SI.set_index("fg_id")
    rows = []
    for g in G.itertuples(index=False):
        row = {"group_id": g.group_id, "truck_id": g.truck_id, "day": g.day, "arrival_clock": g.scheduled_arrival,
               "type": g.destination, "station": g.city, "parcels": g.parcels,
               "ready_at_doors": dclock(g.ready_bay), "due": dclock(g.due_min_from_start), "freight_group": g.fg_id}
        pl = plan_t.get(g.fg_id, [])
        for i in range(2):
            if i < len(pl):
                tid, t, q = pl[i]
                dep = g.fg_day0 + t
                row.update({f"planned_trip_{i+1}": tid, f"door_{i+1}": int(W.loc[tid, "door"]), f"route_{i+1}": W.loc[tid, "route"],
                            f"last_parcel_by_{i+1}": dclock(dep - pc.close), f"departs_{i+1}": dclock(dep)})
            else:
                row.update({f"planned_trip_{i+1}": None, f"door_{i+1}": None, f"route_{i+1}": None,
                            f"last_parcel_by_{i+1}": None, f"departs_{i+1}": None})
        s = si.loc[g.fg_id] if g.fg_id in si.index else None
        for i in (1, 2):
            tid = s[f"alt{i}_trip"] if s is not None else None
            if isinstance(tid, str):
                sdep = int(W.loc[tid, "P_min"])
                earliest = g.w0 + pc.window + pc.close
                t = sdep if sdep >= earliest else sdep + DAY
                row.update({f"alt{i}_trip": tid, f"alt{i}_door": int(W.loc[tid, "door"]), f"alt{i}_departs": dclock(g.fg_day0 + t)})
            else:
                row.update({f"alt{i}_trip": None, f"alt{i}_door": None, f"alt{i}_departs": None})
        rows.append(row)
    link = pd.DataFrame(rows)
    missing = int(link.planned_trip_1.isna().sum())
    wb = openpyxl.load_workbook(inbound_xlsx)
    write_df(wb, "Plan_Link", link, wb["Truck_Assignment"])
    write_df(wb, "Truck_Priority", IP, wb["Truck_Assignment"])
    wb.save(inbound_xlsx)
    print(f"inbound links refreshed: {inbound_xlsx.name}  groups {len(link)}, without a planned trip {missing}, "
          f"ready at the doors = arrival + {ready_off:g} min, last parcel = departure - {pc.close} min")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--links-only", action="store_true", help="only refresh Plan_Link / Truck_Priority from the plan in inputs/")
    a = ap.parse_args(argv)
    xin, plan, due = INP / "inbound_assignment.xlsx", INP / "truck_plan.xlsx", INP / "due_times.xlsx"
    if not a.links_only:
        dd = INP / "due_output"
        print("STEP 1 of 4  due times"); lp.main_due_times(["--inbound-xlsx", str(xin), "--days", "7", "--out", str(dd)])
        shutil.copy(dd / "due_times.xlsx", due)
        print("STEP 2 of 4  trip plan (optimiser, about 15 min)"); lp.main_load_plan(["--due-xlsx", str(due), "--out", str(plan)])
        print("STEP 3 of 4  doors and dispatch windows"); dispatch.main_dispatch(["--plan", str(plan), "--due-xlsx", str(due)])
    print("STEP 4 of 4  inbound plan links"); refresh_links(xin, plan, due)
    print(f"hub time {lp.DueConfig().hub_time():g} min, promise slack {lp.DueConfig().slack_min:g} min; files in {INP}")


if __name__ == "__main__":
    main()
