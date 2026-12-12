"""
prio_check.py  -  I1 Prio on its own: the conventional hub with ONLY the yard order changed from first come, first served to Prio
====================================================================================================================================
The binding rule asks for Prio to be checked on every case before results are final. This runs each case twice through the same model:
FCFS (the final baseline) and Prio (socket 1 only; every other rule as today), and writes outputs/agentic/prio_check.csv.
    python agents/prio_check.py            (all ten cases, about 15 s each)
    python agents/prio_check.py C2 BASE
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np
import pandas as pd

import dispatch
import hub
import inbound
import scenarios
from agents import inbound_agent as IA
from sorting import SortingConfig


class PrioOnly:
    """A policy that answers socket 1 (yard order) with Prio and nothing else."""
    def run_rounds(self, ctx):
        hc = ctx["hc"]
        self.keys, self.tbl = IA.prio_keys(ctx["P"], ctx["win"], ctx["tab"], ctx["log"], ctx["n_in"], hc.close_min)
        alt = ctx["alt_tables"](hc, ctx["cfg"], ctx["P"], ctx["win"], ctx["log"], ctx["asg"], ctx["tab"] if ctx["tab_open"] is None else ctx["tab_open"],
                                ctx["cand_fg"], ctx["off_trip"], ctx["g2fg"])
        self.pol = {"prio": self.keys, "ev": []}
        res = ctx["staging_passes"](hc, ctx["P"], ctx["win"], ctx["trk"], ctx["tab"], ctx["nst"], alt, ctx["n_in"], ctx["base_load"], inb=ctx["inb"], tab_open=ctx["tab_open"], pol=self.pol)
        return (*res, ctx["win"], alt)

    def inbound_log(self, log, inb, bcfg):
        return IA.inbound_log(log, inb, bcfg, self.tbl, [])

    def prio_check(self, log):
        ok, self.bad = IA.prio_order_ok(self.keys, log["arrival_min"].to_numpy(dtype=float), log["released_from_yard_min"].to_numpy(dtype=float))
        return ok

    def agent_checks(self, *a):
        return []

    def write_outputs(self, *a):
        return None

    def add_excel(self, *a):
        pass


def run(case: str, prio: bool) -> dict:
    cfg, bcfg = inbound.Config(), inbound.BayConfig()
    xplan = hub.find_input("truck_plan.xlsx", None)
    xin, _ = inbound.find_inbound(Path(xplan), None)
    trucks = inbound.load_inbound(cfg, Path(xin), None)
    seed = {"demand": scenarios.DEMAND_SEED, "closure": scenarios.DEFAULT_SEED, "road": scenarios.ROAD_SEED}.get(scenarios.kind(case), scenarios.DEFAULT_SEED)
    trucks, sc_table, _ = scenarios.apply_case(case, cfg, bcfg, trucks, seed)
    bcfg.scenario = {"case": case, "groups": scenarios.catalog(), "text": scenarios.describe(case), "links": False, "kpiPage": "kpi_dashboard.html"}
    log = inbound.simulate_bays(cfg, bcfg, trucks)
    dispatch.FULL_LEAVES_EARLY = False
    pol = PrioOnly() if prio else None
    out = HERE / "outputs" / "agentic" / "_prio_check" / (case + ("_prio" if prio else "_fcfs"))
    with contextlib.redirect_stdout(io.StringIO()):
        r = hub.run_hub(cfg, bcfg, log, Path(xplan), out, hc=SortingConfig(), seed=1, scenario={"case": case, "text": "", "rows": scenarios.summary_rows(case, sc_table)},
                        trucks=trucks, policy=pol)
    o, lg = r["outs"], r["log"]
    held = o["held_min"].to_numpy(dtype=float)
    return {"case": case, "rule": "Prio" if prio else "FCFS", "missed": int(o["parcels_left_behind"].sum()), "missed_the_bay": int(o["left_behind_missed_the_bay"].sum()),
            "late_trailers": int((held > 1e-6).sum()), "late_min": round(float(held[held > 1e-6].sum()), 1),
            "yard_wait_mean": round(float((lg["start_min"] - lg["arrival_min"]).mean()), 2), "yard_wait_max": round(float((lg["start_min"] - lg["arrival_min"]).max()), 1),
            "checks_passed": bool(r["checks"]["passed"].all()), "prio_order_ok": bool(r["checks"]["passed"].iloc[-1]) if prio else None}


if __name__ == "__main__":
    cases = sys.argv[1:] or list(scenarios.CASES)
    rows = []
    for c in cases:
        for p in (False, True):
            rows.append(run(c, p)); print(rows[-1], flush=True)
    df = pd.DataFrame(rows)
    path = HERE / "outputs" / "agentic" / "prio_check.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    import shutil
    shutil.rmtree(HERE / "outputs" / "agentic" / "_prio_check", ignore_errors=True)
    print(df.to_string(index=False))
