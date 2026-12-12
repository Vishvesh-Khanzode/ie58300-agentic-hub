"""
results.py  -  the six KPIs of every case, conventional and agentic side by side (outputs/agentic/results.csv)
================================================================================================================
    python agents/results.py            (reads outputs/<case>/kpi.json and outputs/agentic/<case>/kpi.json)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import scenarios  # noqa: E402


def brief(k: dict) -> dict:
    s = lambda a: float(sum(a))
    return {"K1 late trailers": int(s(k["k1"]["late"])), "K1 late min": round(s(k["k1"]["late_min_sum"]), 0),
            "K2 mean hold min": round(s(k["k2"]["wait_sum"]) / max(1.0, s(k["k2"]["arrived"])), 2), "K2 longest hold min": round(max(k["k2"]["wait_max"]), 0),
            "K3 paused min": round(s(k["k3"]["paused_min"]), 1), "loop peak": int(k["k3"]["loop_peak"]),
            "K4 rerouted": int(s(k["k4"]["rerouted"])), "K5 missed outstanding": int(k["k5"].get("outstanding", 0)), "K5 more than a day late": int(k["k5"].get("late1d", 0)),   # HUB_140K_AG 2026-12-09
            "misses (each counted)": int(s(k["k5"]["missed"])), "K6 overflow total": int(s(k["k6"]["overflow"])), "K6 overflow per shift": round(k["k6"]["avg_overflow"], 1)}


def table(root: Path) -> pd.DataFrame:
    rows = []
    for c in scenarios.CASES:
        a, b = root / c / "kpi.json", root / "agentic" / c / "kpi.json"
        if not (a.exists() and b.exists()):
            continue
        ka, kb = brief(json.loads(a.read_text())), brief(json.loads(b.read_text()))
        rows.append({"case": c, "workflow": "conventional", **ka})
        rows.append({"case": c, "workflow": "agentic", **kb})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    root = HERE / "outputs"
    df = table(root)
    (root / "agentic").mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "agentic" / "results.csv", index=False)
    pd.set_option("display.width", 250)
    print(df.to_string(index=False))
