"""
scenarios.py - Test cases for the three workflows (on time, delayed, severe).

Writes scenarios.xlsx with explicit events that every workflow must see in exactly the same way:
  S0  On time      no events
  S1  Delayed      one inbound truck 60 min late (day 3)
  S2  Severe       three inbound trucks 60 min late within two hours (day 5)
                   + one outbound door out of service for 3 hours, starting when their parcels were due at the doors
  SR  Random       every inbound truck late with probability p, delay ~ Normal(mu, sigma) cut at 0
                   (team sheet rows I1-I3; values are Inbound's to set, PLACEHOLDERS here)

How the trucks and the door are chosen (fixed rules, so anyone can repeat them)
  S1: among day-3 inbound trucks with at least 500 parcels, the one with the least slack to its plan cutoff
      (Inbound_Priority sheet of truck_plan.xlsx).
  S2: on day 5, the three trucks in a row (by arrival) with the least total slack whose arrivals span <= 120 min;
      the door out is the one with the most trips loading in the 3 hours after the first truck's planned ready time.

It also replays S0, S1 and the delays of S2 through the schedule with the conventional rules (no holds, no
re-plan), as a first look at how much each case hurts. The door outage is not in this preview: what happens to
a trip whose door is down is a workflow decision.

Run
  python scenarios.py --plan truck_plan.xlsx --due-xlsx due_times.xlsx
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import load_planning as lp

DAY = 1440
DELAY = 60
OUT_HOURS = 3
PLACEHOLDER = {"p": 0.10, "mu": 30.0, "sigma": 15.0, "seed": 583}


def pick_events(trk: pd.DataFrame, W: pd.DataFrame, cfg):
    trk = trk.copy()
    trk["arr_min"] = trk.arrival.map(lambda s: (int(s[1:3]) - 1) * DAY + ((int(s[4:6]) * 60 + int(s[7:9]) - 360) % DAY))
    d3 = trk[(trk.day == 3) & (trk.parcels >= 500)].sort_values("slack_to_plan_cutoff_min")
    s1 = d3.iloc[0]
    d5 = trk[trk.day == 5].sort_values("arr_min").reset_index(drop=True)
    best = None
    for i in range(len(d5) - 2):
        w = d5.iloc[i:i + 3]
        if w.arr_min.iloc[-1] - w.arr_min.iloc[0] <= 120:
            tot = w.slack_to_plan_cutoff_min.sum()
            if best is None or tot < best[0]:
                best = (tot, w)
    s2 = best[1]
    start = s2.arr_min.iloc[0] + 90
    tod0 = start % DAY
    load = {}
    for t in W.itertuples(index=False):
        a = (t.dock_min - tod0) % DAY
        if a < OUT_HOURS * 60 or (tod0 - t.dock_min) % DAY < 60:
            load[t.door] = load.get(t.door, 0) + 1
    door = max(load, key=load.get) if load else 1
    ev = [("S1", "inbound_delay", s1.truck_id, int(s1.day), lp.dclock(s1.arr_min), DELAY, None, None,
           f"least slack among day-3 trucks with >= 500 parcels ({s1.slack_to_plan_cutoff_min:.0f} min)")]
    for r in s2.itertuples(index=False):
        ev.append(("S2", "inbound_delay", r.truck_id, int(r.day), lp.dclock(r.arr_min), DELAY, None, None,
                   "three trucks in a row with the least total slack within 2 h"))
    ev.append(("S2", "door_out", f"door {door}", 5, None, None, lp.dclock(start), lp.dclock(start + OUT_HOURS * 60),
               f"door with the most trips loading in the 3 h after {lp.dclock(start)}"))
    E = pd.DataFrame(ev, columns=["scenario", "event", "what", "day", "planned_arrival", "delay_min", "out_from", "out_until", "why_chosen"])
    return E, s1, s2


def random_delays(trucks: pd.Series, p, mu, sigma, seed):
    rng = np.random.default_rng(seed)
    late = rng.random(len(trucks)) < p
    d = np.clip(rng.normal(mu, sigma, len(trucks)), 0, None)
    return pd.DataFrame({"truck_id": trucks.values, "late": late, "delay_min": np.where(late, d, 0).round(1)})


def preview(G, plan_path, due_path, delays_by_case, cfg, n_days):
    G2, tmin, tmi, mp, stop = lp.load_inputs(due_path)
    routes = lp.build_routes(tmin, tmi, mp, cfg, float(G.slack_min.max()))
    rid = {r["name"]: i for i, r in enumerate(routes)}
    T = pd.read_excel(plan_path, sheet_name="Trips"); T["ri"] = T.route.map(rid)
    P = pd.read_excel(plan_path, sheet_name="Plan")
    A = pd.read_excel(plan_path, sheet_name="Alternates")
    vol, gw = lp.week_volumes(G, cfg, n_days)
    fg = lp.freight_groups(vol, tmin, cfg, float(G.slack_min.max()), "mean").set_index("fg_id")
    s = T.set_index("trip_id").departure_min
    for i in (1, 2):
        A[f"alt{i}_tmin"] = [next((t for t in (s[tid], s[tid] + DAY) if t >= fg.loc[f].earliest_dep), np.nan)
                             if isinstance(tid, str) else np.nan for f, tid in zip(A.fg_id, A[f"alt{i}_trip"])]
    rows = []
    for case, dl in delays_by_case.items():
        R, loads = lp.replay_week(gw, fg.reset_index(), T, P, A, routes, cfg, n_days, delays=dl)
        late_trucks = [k for k, v in dl.items() if v > 0]
        hit = R[R.inbound_truck.isin(late_trucks)]
        rows.append({"scenario": case, "late_inbound_trucks": len(late_trucks), "parcels": int(R.parcels.sum()), "late_parcels": int(R.loc[~R.on_time, "parcels"].sum()),
                     "on_time_pct": round(100 * R.loc[R.on_time, "parcels"].sum() / R.parcels.sum(), 3),
                     "parcels_on_delayed_trucks": int(hit.parcels.sum()),
                     "of_which_late": int(hit.loc[~hit.on_time, "parcels"].sum()),
                     "moved_to_alternate": int(hit.loc[hit.used == "alternate", "parcels"].sum()),
                     "rolled": int(hit.loc[hit.used == "rolled", "parcels"].sum())})
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", default="truck_plan.xlsx")
    ap.add_argument("--due-xlsx", default="due_times.xlsx")
    ap.add_argument("--out", default="scenarios.xlsx")
    ap.add_argument("--days", type=int, default=7)
    a = ap.parse_args()
    cfg = lp.PlanConfig()
    G = lp.load_inputs(a.due_xlsx)[0]
    G = G[G.day <= a.days].copy()
    trk = pd.read_excel(a.plan, sheet_name="Inbound_Priority")
    W = pd.read_excel(a.plan, sheet_name="Dispatch_Windows")
    E, s1, s2 = pick_events(trk, W, cfg)
    RD = random_delays(trk.truck_id, **PLACEHOLDER)
    S = pd.DataFrame([
        ("S0", "On time", "No events. The baseline every workflow is compared against."),
        ("S1", "Delayed", f"One inbound truck {DELAY} min late on day 3 (Events)."),
        ("S2", "Severe", f"Three inbound trucks {DELAY} min late within 2 h on day 5, and one outbound door out of service for {OUT_HOURS} h (Events)."),
        ("SR", "Random delays", "Each inbound truck late with probability p, delay Normal(mu, sigma) cut at 0. Values are Inbound's (team sheet I1-I3); placeholders until then."),
    ], columns=["scenario", "name", "what happens"])
    Pm = pd.DataFrame([("p", PLACEHOLDER["p"], "probability a truck is late", "PLACEHOLDER, Inbound to set (I1)"),
                       ("mu", PLACEHOLDER["mu"], "mean delay of a late truck, min", "PLACEHOLDER, Inbound to set (I2)"),
                       ("sigma", PLACEHOLDER["sigma"], "spread of the delay, min", "PLACEHOLDER, Inbound to set (I3)"),
                       ("seed", PLACEHOLDER["seed"], "random seed", "same seed = same delays in every workflow")],
                      columns=["parameter", "value", "meaning", "status"])
    cases = {"S0 on time": {}, "S1 delayed": {s1.truck_id: DELAY}, "S2 delays only": {t: DELAY for t in s2.truck_id},
             "SR placeholder": dict(zip(RD.truck_id, RD.delay_min))}
    PV = preview(G, a.plan, a.due_xlsx, cases, cfg, a.days)
    readme = pd.DataFrame({"scenarios.xlsx": [
        "Test cases for the three workflows. Every workflow reads the same events, so results are comparable.",
        "Scenarios: the four cases. Events: exact trucks, delays and the door outage. Random_Parameters: p, mu, sigma (placeholders).",
        "Random_Delays: the delays drawn with the placeholder values and seed. Preview_Conventional: the week replayed with the conventional rules (no holds, no re-plan).",
        "The preview leaves out the door outage: what happens to a trip whose door is down is decided by each workflow."]})
    with pd.ExcelWriter(a.out, engine="openpyxl") as xw:
        for name, df in (("README", readme), ("Scenarios", S), ("Events", E), ("Random_Parameters", Pm),
                         ("Random_Delays", RD), ("Preview_Conventional", PV)):
            df.to_excel(xw, sheet_name=name, index=False)
        wb = xw.book
        for name, df in (("README", None), ("Scenarios", S), ("Events", E), ("Random_Parameters", Pm),
                         ("Random_Delays", RD), ("Preview_Conventional", PV)):
            lp.style_sheet(wb[name], df, (), {"A": 150} if name == "README" else None)
    print(E.to_string(index=False))
    print(PV.to_string(index=False))


if __name__ == "__main__":
    main()
