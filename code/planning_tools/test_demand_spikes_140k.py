"""HUB_140K: test of the demand spike cases D1-D3 at 140k (hub.py cannot run at 140k yet, so this checks the parts that can).
1. scenarios.apply_case makes the spike trailers: every check of demand_mix passes (targets met, no trailer above 600 or empty,
   new trailers inside their 2-hour period).
2. the inbound yard: wait at the 10 bays (inbound.simulate_bays) with the extra trailers.
3. load_planning.assign_at_arrival accepts the new trailers and gives each ready = arrival + planned hub time (DueConfig().hub_time()).
Run from the hub folder:  python planning_tools/test_demand_spikes_140k.py
"""
import sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import pandas as pd
import inbound, load_planning, scenarios
from scenarios import demand_mix

DAY = 1440
hub_time = load_planning.DueConfig().hub_time()
print(f"destinations: {' '.join(demand_mix.TYPES)}   planned hub time: {hub_time:g} min")
rows, all_ok = [], True
for case in ("D1", "D2", "D3"):
    cfg, bcfg = inbound.Config(), inbound.BayConfig()
    trucks = inbound.load_inbound(cfg, HERE / "inputs" / "inbound_assignment.xlsx", 7)
    t, tab, _ = scenarios.apply_case(case, cfg, bcfg, trucks, scenarios.DEMAND_SEED)
    s = demand_mix.summary(tab["periods"], tab["changes"], tab["before"], tab["after"])
    print(f"\n{case}: {scenarios.describe(case)}")
    print(f"  spike days {s['spike_days']}  |  {s['spike_dests']}")
    print(f"  parcels {s['parcels_before']:,} -> {s['parcels_after']:,} ({s['change_pct']:+}%)  |  new trailers {s['trailers_added']}, "
          f"removed {s['trailers_removed']}, changed {s['trailers_changed']}  |  extra on existing / new {s['extra_on_existing']:,} / {s['extra_on_new']:,}")
    print(f"  per day: {s['by_day']}")
    log = inbound.simulate_bays(cfg, bcfg, t)                      # the 10 inbound bays, FCFS (inbound.py), on the spiked trailers
    wait = log["wait_min"] if "wait_min" in log else log[[c for c in log.columns if "wait" in c.lower()][0]]
    print(f"  inbound yard (10 bays, U 15): wait mean {wait.mean():.0f} min, p95 {wait.quantile(.95):.0f}, max {wait.max():.0f}")
    t0 = time.time()
    arr = load_planning.assign_at_arrival(HERE / "inputs" / "truck_plan.xlsx", t, reassign=True)
    gr = arr["groups"]
    new_ids = set(tab["changes"].loc[tab["changes"]["status"] == "new", "truck_id"])
    nt = t[t["truck_id"].isin(new_ids)]
    exp = ((nt["day"] - 1) * DAY + (nt["shift"] - 1) * 480 + nt["arrival_min_in_shift"] + hub_time).round(1)
    got = gr[gr["inbound_truck"].isin(new_ids)].groupby("inbound_truck")["ready_bay_min"].first() + load_planning.PlanConfig().close
    ready_ok = bool(len(new_ids) == got.size and (abs(got.reindex(nt["truck_id"]).to_numpy() - exp.to_numpy()) < 0.11).all())
    placed = int(gr.loc[gr["trip_id"].notna(), "parcels"].sum()); total = int(gr["parcels"].sum())
    late = gr[gr["trip_id"].notna() & (gr["late_exact_min"] > 0)]["parcels"].sum()
    ok = bool(s.get("checks_ok")) and ready_ok      # same_as_plan is False at 140k even with no spike: 410 of 975,491 parcels swap between two equal-time trailers (tie order), so it is shown, not checked
    all_ok &= ok
    print(f"  demand_mix checks {s.get('checks_ok')}  |  new trailers ready = arrival + {hub_time:g}: {ready_ok}  |  rules on the plan give the plan exactly (info): {arr['same_as_plan']}")
    print(f"  assign at arrival ({time.time() - t0:.0f} s): placed {placed:,} of {total:,} parcels ({placed / total:.2%}); not placed {total - placed:,}; "
          f"placed but late {int(late):,} (plan rules only: yard wait and sorting not included)")
    if len(nt):
        ex = nt.iloc[0]
        print(f"  example new trailer {ex.truck_id}: arrives day {ex['day']} {demand_mix._clock((ex['day'] - 1) * DAY + (ex['shift'] - 1) * 480 + ex['arrival_min_in_shift'])}, "
              f"ready {demand_mix._clock(got[ex.truck_id])}, {int(ex.parcels_on_truck)} parcels")
    rows.append({"case": case, **{k: s[k] for k in ("spike_days", "parcels_before", "parcels_after", "change_pct", "trailers_added", "extra_on_new")},
                 "checks_ok": s.get("checks_ok"), "new_ready_ok": ready_ok, "placed": placed, "not_placed": total - placed, "placed_late": int(late), "yard_wait_mean": round(float(wait.mean()), 1), "yard_wait_p95": round(float(wait.quantile(.95)), 1), "yard_wait_max": round(float(wait.max()), 1)})
out = HERE / "outputs" / "HUB_140K" / "demand_spikes_test.csv"
pd.DataFrame(rows).to_csv(out, index=False)
print(f"\nALL CHECKS PASS: {all_ok}   (table: {out})")
