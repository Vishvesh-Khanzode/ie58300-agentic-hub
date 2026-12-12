"""MASTER: Inbound yard at 140k, Prio (baseline, I1) vs FCFS (conventional comparison), on every case that only needs Inbound.
hub.py cannot run at 140k yet (sorting.py hardcodes 2 inbound bays per arm and 6 doors, recs S-12..S-15), so this runs the
inbound bays alone (inbound.simulate_bays with bcfg.rule = 'prio' or 'fcfs'): no arm pauses, no sorting, no outbound.
late_parcels = parcels on trailers whose unloading ends after the trailer's needed-by score (parcel-weighted U - 15 min of the
outbound trailers its parcels are planned on). It is an inbound-only proxy for the hub's missed parcels, not the same number.
Run from the hub folder:  python planning_tools/inbound_rules_140k.py   ->  outputs/HUB_140K/inbound_prio_vs_fcfs.csv
"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import pandas as pd
import inbound, scenarios, inbound_prio

PLAN = HERE / "inputs" / "truck_plan.xlsx"
CASES = [c for c in scenarios.CASES if scenarios.kind(c) in ("none", "delay", "closure", "demand")]   # road closures change nothing at the inbound bays
scores = inbound_prio.prio_table(PLAN)
rows = []
for case in CASES:
    for rule in ("prio", "fcfs"):
        cfg, bcfg = inbound.Config(), inbound.BayConfig()
        trucks = inbound.load_inbound(cfg, HERE / "inputs" / "inbound_assignment.xlsx", 7)
        seed = scenarios.DEMAND_SEED if scenarios.is_demand(case) else scenarios.DEFAULT_SEED
        t, tab, _ = scenarios.apply_case(case, cfg, bcfg, trucks, seed)
        bcfg.rule, bcfg.plan_path = rule, str(PLAN)
        log = inbound.simulate_bays(cfg, bcfg, t)
        if "prio_score_min" not in log:          # FCFS log: add the same scores so both rules are judged the same way
            s = inbound_prio.simulate_bays_prio(cfg, bcfg, t, str(PLAN), rule="fcfs", changeover_min=bcfg.changeover_min, closures=bcfg.closures)
            log = log.merge(s[["truck_id", "prio_score_min"]], on="truck_id", how="left")
        w = log["wait_min"]
        late = log["end_min"] > log["prio_score_min"]
        rows.append({"case": case, "rule": rule, "trailers": len(log), "parcels": int(log["parcels_on_truck"].sum()),
                     "wait_mean": round(float(w.mean()), 1), "wait_p95": round(float(w.quantile(.95)), 1), "wait_max": round(float(w.max()), 1),
                     "late_trailers": int(late.sum()), "late_parcels": int(log.loc[late, "parcels_on_truck"].sum())})
        r = rows[-1]
        print(f"{case:4} {rule:4}  trailers {r['trailers']:5}  wait mean {r['wait_mean']:7.1f}  p95 {r['wait_p95']:7.1f}  max {r['wait_max']:7.1f}  "
              f"unloaded after needed-by: {r['late_trailers']:4} trailers, {r['late_parcels']:8,} parcels", flush=True)
df = pd.DataFrame(rows)
out = HERE / "outputs" / "HUB_140K" / "inbound_prio_vs_fcfs.csv"
df.to_csv(out, index=False)
print(f"\ntable: {out}")
