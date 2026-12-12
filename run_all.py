"""
run_all.py  -  every run behind the results, then the results pages
===================================================================
    python run_all.py                     everything (about 1.5 to 2.5 hours on a laptop, two runs at a time)
    python run_all.py --only main         conventional and agentic for the ten cases
    python run_all.py --cases C2 BC1      only these cases
    python run_all.py --jobs 1            one run at a time (less memory)
    python run_all.py --skip-existing     keep runs whose output folder already has kpi.json
    python run_all.py --pages             only rebuild the results pages from the existing outputs (seconds)

Runs (each writes outputs/<folder>/<case>/):
    main         conventional and agentic, all ten cases
    oneoff       agentic with one part switched off, on C1, C2, BC1 and D2:
                 agentic__no-hold, agentic__no-help, agentic__no-early-dock, agentic__no-requests, agentic__no-reports
    sanity       the agentic engine with every decision and request off (reports on), on BASE and C2
    sensitivity  agentic on C2 with the overflow weight 10 instead of 4
Works on Windows, macOS and Linux (only the Python standard library is used here). The demand cases D2 and D3 need about
1 GB of memory each, so two of them never run at the same time.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HUB = ROOT / "code" / "hub.py"
CASES = ["BASE", "C1", "C2", "BC1", "D1", "D2", "D3", "R1", "R2", "R3"]
ONE_OFF_CASES = ["C1", "C2", "BC1", "D2"]
ONE_OFF = ["agentic__no-hold", "agentic__no-help", "agentic__no-early-dock", "agentic__no-requests", "agentic__no-reports"]
HEAVY = {"D2", "D3"}


def plan(only, cases):
    jobs = []                                                   # (folder, case, extra args)
    if only in ("all", "main"):
        for c in cases:
            jobs.append(("conventional", c, ["--preset", "conventional"]))
            jobs.append(("agentic", c, ["--preset", "agentic"]))
    if only in ("all", "oneoff"):
        for c in [c for c in ONE_OFF_CASES if c in cases]:
            for f in ONE_OFF:
                jobs.append((f, c, ["--preset", f, "--name", f]))
    if only in ("all", "sanity"):
        for c in [c for c in ("BASE", "C2") if c in cases]:
            jobs.append(("sanity", c, ["--preset", "sanity"]))
    if only in ("all", "sensitivity") and "C2" in cases:
        jobs.append(("agentic__overflow-weight-10", "C2", ["--settings", str(ROOT / "code" / "settings_overflow10.json")]))
    return jobs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="all", choices=["all", "main", "oneoff", "sanity", "sensitivity"])
    ap.add_argument("--cases", nargs="*", default=CASES)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--pages", action="store_true", help="only rebuild the results pages")
    ap.add_argument("--heavy-parallel", action="store_true", help="let D2 and D3 runs overlap (needs about 3 GB of free memory)")
    a = ap.parse_args(argv)
    out = ROOT / "outputs"; logs = out / "logs"; logs.mkdir(parents=True, exist_ok=True)
    if not a.pages:
        todo = [j for j in plan(a.only, a.cases) if not (a.skip_existing and (out / j[0] / j[1] / "kpi.json").exists())]
        todo.sort(key=lambda j: (j[1] in HEAVY, CASES.index(j[1])))          # light cases first; the two heavy ones never together
        print(f"{len(todo)} runs, {a.jobs} at a time. Logs in {logs}")
        running = []; t0 = time.time(); done = 0; failed = []
        while todo or running:
            for r in running[:]:
                if r[0].poll() is not None:
                    running.remove(r); done += 1
                    ok = r[0].returncode == 0 and (out / r[1] / r[2] / "kpi.json").exists()
                    if not ok:
                        failed.append(f"{r[1]}/{r[2]}")
                    print(f"  [{done}] {'done' if ok else 'FAILED'}: {r[1]}/{r[2]} ({(time.time() - r[3]) / 60:.1f} min; log {r[4].name})")
            while todo and len(running) < max(1, a.jobs):
                heavy_running = any(r[2] in HEAVY for r in running) and not a.heavy_parallel
                pick = next((j for j in todo if not (j[1] in HEAVY and heavy_running)), None)
                if pick is None:
                    break
                todo.remove(pick)
                folder, case, extra = pick
                log = logs / f"{folder}__{case}.log"
                cmd = [sys.executable, str(HUB), "--case", case, "--no-open"] + extra
                p = subprocess.Popen(cmd, cwd=str(ROOT), stdout=open(log, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
                running.append((p, folder, case, time.time(), log))
                print(f"  start: {folder}/{case}")
            time.sleep(2)
        print(f"all runs finished in {(time.time() - t0) / 60:.1f} min" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    sys.path.insert(0, str(ROOT / "code"))
    import scenarios
    from dashboard import build_index, kpi_page, agent_page, hub_page
    hub_page.write_hub_shell(out)                                       # the one hub replay dashboard: every run with a hub_data.js
    kpi_page.write_kpi_page(out, scenarios.catalog())
    agent_page.write_comm_page(out, scenarios.catalog())
    build_index.build(out)


if __name__ == "__main__":
    main()
