"""
build_inbound_week.py - Cut the team's inbound workbook to the week used by truck_plan.xlsx (version 2).

Input   inbound_assignment_2.xlsx (30 days, seed 42), truck_plan.xlsx (v2), due_times.xlsx (v2)
Output  inbound_assignment_week1.xlsx: the SAME sheets, columns and formatting as the inbound workbook,
        holding days 1 to 7 only (the rows used by the plan), with the summary sheets recalculated for
        those 7 days, plus two added sheets at the end:
          Plan_Link       one row per inbound group: due time, freight group, planned trip(s), door,
                          last-parcel time and alternates (from truck_plan.xlsx)
          Truck_Priority  one row per inbound truck: slack to its cutoff (Inbound_Priority of truck_plan.xlsx)
Nothing is re-drawn at random: every truck, parcel and arrival time is copied from the 30-day workbook.

Run
  python build_inbound_week.py --inbound inbound_assignment_2.xlsx --plan truck_plan.xlsx --due due_times.xlsx
"""
import argparse
import math
from copy import copy

import numpy as np
import openpyxl
import pandas as pd

DAY = 1440


def dclock(m):
    tod = (360 + float(m)) % DAY
    return f"D{int(float(m) // DAY) + 1:02d} {int(tod // 60):02d}:{int(round(tod % 60)) % 60:02d}"


def clock_to_min(c):                      # 'hh:mm' -> minutes from 06:00
    h, m = map(int, c.split(":"))
    return (h * 60 + m - 360) % DAY


def cut_rows(ws, df, days):
    """Delete the rows of days > days (they form one block at the end of every row-wise sheet)."""
    keep = int((df.day <= days).sum())
    assert (df.day.values[:keep] <= days).all() and (df.day.values[keep:] > days).all(), ws.title
    if ws.max_row > keep + 1:
        ws.delete_rows(keep + 2, ws.max_row - keep - 1)


def header_style(ws_from, ws_to, ncol):
    for j in range(1, ncol + 1):
        src = ws_from.cell(row=1, column=1)
        c = ws_to.cell(row=1, column=j)
        c.font, c.fill, c.alignment, c.border = copy(src.font), copy(src.fill), copy(src.alignment), copy(src.border)


def write_df(wb, name, df, style_from):
    ws = wb.create_sheet(name)
    ws.append(list(df.columns))
    for row in df.itertuples(index=False):
        ws.append([None if (isinstance(v, float) and math.isnan(v)) else v for v in row])
    header_style(style_from, ws, len(df.columns))
    ws.freeze_panes = "A2"
    for j, col in enumerate(df.columns, 1):
        w = max([len(str(col))] + [len(str(v)) for v in df[col].head(200)]) + 2
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = min(40, max(9, w))
    return ws


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inbound", default="inbound_assignment_2.xlsx")
    ap.add_argument("--plan", default="truck_plan.xlsx")
    ap.add_argument("--due", default="due_times.xlsx")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out", default="inbound_assignment_week1.xlsx")
    a = ap.parse_args()
    D = a.days
    R = lambda s: pd.read_excel(a.inbound, sheet_name=s)
    TA, PA, AS, PS, DS, TP = (R("Truck_Assignment"), R("Parcel_Assignment"), R("Arrival_Schedule"),
                              R("Period_Summary"), R("Daily_Summary"), R("Truck_Probabilities"))
    wb = openpyxl.load_workbook(a.inbound)

    # 1. cut the row-wise sheets (Truck_Probabilities follows Truck_Assignment row for row)
    assert (TP.truck_id.values == TA.truck_id.values).all()
    for name, df in (("Truck_Assignment", TA), ("Parcel_Assignment", PA), ("Arrival_Schedule", AS),
                     ("Period_Summary", PS), ("Daily_Summary", DS), ("Truck_Probabilities", TA)):
        cut_rows(wb[name], df, D)
    TA, PA, AS, PS, DS = (x[x.day <= D].copy() for x in (TA, PA, AS, PS, DS))
    TP = TP[TP.truck_id.isin(TA.truck_id)].copy()

    # 2. Inputs: number of days
    ws = wb["Inputs"]
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        if row[0].value == "Days":
            row[1].value = D
            row[2].value = f"days 1 to {D} of the 30-day run (seed 42), cut to match truck_plan.xlsx (version 2)"

    # 3. Average_by_Period for the kept days (same formulas as the 30-day sheet)
    ws = wb["Average_by_Period"]
    hdr = [c.value for c in ws[1]]
    g = PS.groupby(["shift", "period"])
    stats = {"demand_mean": g.demand_d.mean().round(1), "demand_min": g.demand_d.min(), "demand_max": g.demand_d.max(),
             "trucks_mean": g.trucks_T.mean().round(1), "trucks_min": g.trucks_T.min(), "trucks_max": g.trucks_T.max()}
    for X in "ABCDEF":
        stats[f"realised_share_{X}"] = (g[f"parcels_{X}"].sum() / g.demand_d.sum()).round(4)
    for r in range(2, ws.max_row + 1):
        key = (ws.cell(row=r, column=hdr.index("shift") + 1).value, ws.cell(row=r, column=hdr.index("period") + 1).value)
        for col, s in stats.items():
            v = s.loc[key]
            ws.cell(row=r, column=hdr.index(col) + 1).value = float(v) if isinstance(v, (float, np.floating)) else int(v)
    wb["README"]["B8"].value = (wb["README"]["B8"].value or "").replace("averaged over all days", f"averaged over days 1 to {D}")

    # 4. Zero_Probability for the kept days
    ws = wb["Zero_Probability"]
    T = TA.merge(TP, on="truck_id").merge(PS[["day", "shift", "period", "zero_types_in_period"]], on=["day", "shift", "period"])
    for r in range(2, 8):
        X = ws.cell(row=r, column=1).value
        act = T[~T.zero_types_in_period.str.split().apply(lambda z: X in z)]
        zero = int((act[f"P({X})"] == 0).sum())
        ws.cell(row=r, column=3).value = int(len(act))
        ws.cell(row=r, column=4).value = zero
        ws.cell(row=r, column=5).value = round(zero / len(act), 3)
        ws.cell(row=r, column=6).value = round(float(TA.loc[TA[f"type_{X}"] > 0, f"type_{X}"].mean()), 1)
    nt = TA.types_carried.str.split().str.len().value_counts()
    for r in range(1, ws.max_row + 1):
        v = ws.cell(row=r, column=1).value
        if isinstance(v, int) and ws.cell(row=r, column=2).value is not None and r > 8:
            ws.cell(row=r, column=2).value = int(nt.get(v, 0))
            ws.cell(row=r, column=3).value = round(int(nt.get(v, 0)) / len(TA), 3)

    # 5. Checks, recomputed on the kept rows
    Kcap = 600
    per = PA.groupby(["day", "shift", "period"]).parcels.sum()
    dem = PS.set_index(["day", "shift", "period"]).demand_d
    types_sum = PS[[f"parcels_{x}" for x in "ABCDEF"]].sum(axis=1).values
    trucks_per = TA.groupby(["day", "shift", "period"]).size()
    part = TA[TA.parcels_on_truck < Kcap].groupby(["day", "shift", "period"]).size()
    zero_ok = all(TA.loc[TP.set_index("truck_id").loc[TA.truck_id, f"P({x})"].values == 0, f"type_{x}"].eq(0).all() for x in "ABCDEF")
    prob_sum = TP[[f"P({x})" for x in "ABCDEF"]].sum(axis=1)
    pz = PS.set_index(["day", "shift", "period"]).zero_types_in_period
    per_type = PA.merge(PS[["day", "shift", "period", "zero_types_in_period"]], on=["day", "shift", "period"])
    zero_period_ok = not any(t in z.split() for t, z in zip(per_type.type, per_type.zero_types_in_period))
    inside = AS.arrival_min_in_period.between(0, 120)
    results = {
        "Parcels on trucks = demand, every period": bool((per.reindex(dem.index).values == dem.values).all()),
        "Parcel types add up to demand, every period": bool((types_sum == PS.demand_d.values).all()),
        "No truck above capacity K": bool(TA.parcels_on_truck.max() <= Kcap),
        "Trucks per period = ceil(d / K)": bool((trucks_per.reindex(dem.index).values == np.ceil(dem.values / Kcap)).all()),
        "All arrivals inside their 2-hour period": bool(inside.all()),
        "At most one part-full truck per period": bool(part.max() <= 1),
        "Trailers per period between 5 and 7": bool(trucks_per.between(5, 7).all()),
        "A type with probability zero on a truck has 0 parcels on that truck": bool(zero_ok),
        "Truck probabilities add up to 1": bool(np.allclose(prob_sum, 1, atol=1e-3)),
        "A type set to zero for a period has 0 parcels in that period": bool(zero_period_ok),
        "Every truck has at least 3 types with non-zero probability": bool(((TP[[f"P({x})" for x in "ABCDEF"]] > 0).sum(axis=1) >= 3).all()),
    }
    ws = wb["Checks"]
    for r in range(2, ws.max_row + 1):
        name = ws.cell(row=r, column=1).value
        if name in results:
            ws.cell(row=r, column=2).value = results[name]

    # 6. Plan_Link and Truck_Priority (from truck_plan.xlsx and due_times.xlsx)
    G = pd.read_excel(a.due, sheet_name="Group_Due_Times")
    G = G[G.day <= D].copy()
    P = pd.read_excel(a.plan, sheet_name="Plan")
    SI = pd.read_excel(a.plan, sheet_name="Sort_Instructions")
    W = pd.read_excel(a.plan, sheet_name="Dispatch_Windows").set_index("trip_id")
    IP = pd.read_excel(a.plan, sheet_name="Inbound_Priority")
    G["ready_bay"] = G.arrival_min_from_start + 90
    G["w0"] = (G.ready_bay % DAY // 60 * 60).astype(int)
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
                            f"last_parcel_by_{i+1}": dclock(dep - 15), f"departs_{i+1}": dclock(dep)})
            else:
                row.update({f"planned_trip_{i+1}": None, f"door_{i+1}": None, f"route_{i+1}": None,
                            f"last_parcel_by_{i+1}": None, f"departs_{i+1}": None})
        s = si.loc[g.fg_id] if g.fg_id in si.index else None
        for i in (1, 2):
            tid = s[f"alt{i}_trip"] if s is not None else None
            if isinstance(tid, str):
                sdep = int(W.loc[tid, "P_min"])
                earliest = g.w0 + 75
                t = sdep if sdep >= earliest else sdep + DAY
                dep = g.fg_day0 + t
                row.update({f"alt{i}_trip": tid, f"alt{i}_door": int(W.loc[tid, "door"]), f"alt{i}_departs": dclock(dep)})
            else:
                row.update({f"alt{i}_trip": None, f"alt{i}_door": None, f"alt{i}_departs": None})
        rows.append(row)
    link = pd.DataFrame(rows)
    write_df(wb, "Plan_Link", link, wb["Truck_Assignment"])
    write_df(wb, "Truck_Priority", IP, wb["Truck_Assignment"])

    # 7. README rows for the cut and the two added sheets
    ws = wb["README"]
    ws.append(["Plan_Link", "ADDED: one row per inbound group (truck x type): ready at the doors, due time, freight group, "
               "planned outbound trip(s) with door, last-parcel time and departure, and alternates 1 and 2 (from truck_plan.xlsx v2)."])
    ws.append(["Truck_Priority", "ADDED: one row per inbound truck: slack to the earliest cutoff of its parcels and rank within its hour "
               "(Inbound_Priority of truck_plan.xlsx v2)."])
    ws.append(["Note", f"This workbook holds days 1 to {D} of inbound_assignment_2.xlsx (seed 42). Rows are copied, not re-drawn. "
               f"Daily rows, Average_by_Period, Zero_Probability and Checks are recalculated for these {D} days."])
    for r in range(ws.max_row - 2, ws.max_row + 1):
        for c in (1, 2):
            src = ws.cell(row=2, column=c)
            ws.cell(row=r, column=c).font = copy(src.font); ws.cell(row=r, column=c).alignment = copy(src.alignment)
    wb.save(a.out)
    print(f"written {a.out}: trucks {len(TA)}, groups {len(PA)}, parcels {int(PA.parcels.sum())}, days {D}")
    print("checks:", results)


if __name__ == "__main__":
    main()
