"""PRIO_HOOK: FCFS vs Prio, every case -> outputs/prio_vs_fcfs.csv.   python planning_tools/compare_rules.py"""
import json
from pathlib import Path
import numpy as np, pandas as pd
HUB = Path(__file__).resolve().parent.parent
CASES = ["BASE", "C1", "C2", "BC1", "D1", "D2", "D3", "R1", "R2", "R3"]
def one(root, c):
    k = json.loads((root / c / "kpi.json").read_text(encoding="utf-8"))
    w = pd.read_excel(root / c / "bay_assignment.xlsx", sheet_name="Truck_Bay_Log")["wait_min"].to_numpy(float)
    return {"missed": int(sum(k["k5"]["missed"])), "outstanding": int(k["k5"]["outstanding"]), "late_dep": int(sum(k["k1"]["late"])),
            "wait_mean": round(w.mean(), 1), "wait_p95": round(float(np.percentile(w, 95)), 1), "wait_max": round(w.max(), 1)}
rows = []
for c in CASES:
    f, p = one(HUB / "outputs_fcfs", c), one(HUB / "outputs", c)
    r = {"case": c}
    for x in f: r[x + "_fcfs"], r[x + "_prio"] = f[x], p[x]
    rows.append(r)
df = pd.DataFrame(rows); df.to_csv(HUB / "outputs" / "prio_vs_fcfs.csv", index=False); print(df.to_string(index=False))
