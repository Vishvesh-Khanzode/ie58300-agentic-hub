"""
test_no_lookahead.py  -  checks that no decision of the agentic run uses the future
==================================================================================
    python code/planning_tools/test_no_lookahead.py                 (C2, truck D04-S1-P1-T02 made 90 min late; about 3 min)
    python code/planning_tools/test_no_lookahead.py --repeat        also runs the same case twice and checks the two runs are identical

It runs the agentic workflow twice: once as the case is, once with one inbound truck arriving later than planned. Every decision
and every request logged before that truck's planned arrival must be the same in both runs: nothing before it can know about it.
The test writes into a temporary folder and prints PASSED or FAILED.
"""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def run(out, case, extra):
    cmd = [sys.executable, str(ROOT / "code" / "hub.py"), "--case", case, "--preset", "agentic", "--no-open", "--out", str(out)] + extra
    return subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="C2")
    ap.add_argument("--truck", default="D04-S1-P1-T02")
    ap.add_argument("--planned", type=float, default=3 * 1440 + 21, help="the truck's planned arrival, minutes from 06:00 on day 1")
    ap.add_argument("--late", type=float, default=90)
    ap.add_argument("--repeat", action="store_true")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp())
    jobs = [run(tmp / "as_is", a.case, []), run(tmp / "late", a.case, ["--test-late", f"{a.truck}:{a.late:g}"])]
    if a.repeat:
        jobs.append(run(tmp / "as_is_again", a.case, []))
    for j in jobs:
        j.wait()
    ok = True
    for f in ("decisions_log.csv", "requests_log.csv"):
        x = pd.read_csv(tmp / "as_is" / f); y = pd.read_csv(tmp / "late" / f)
        x0 = x[x["time_min"] < a.planned].reset_index(drop=True); y0 = y[y["time_min"] < a.planned].reset_index(drop=True)
        same = x0.equals(y0); ok &= same
        print(f"{f}: {len(x0)} lines before the truck's planned arrival; identical in both runs: {same}; lines after it differ: {not x[x['time_min'] >= a.planned].reset_index(drop=True).equals(y[y['time_min'] >= a.planned].reset_index(drop=True))}")
    if a.repeat:
        for f in ("kpi.json", "kpi_extra.json", "decisions_log.csv", "requests_log.csv"):
            h = [hashlib.md5((tmp / d / f).read_bytes()).hexdigest() for d in ("as_is", "as_is_again")]
            same = h[0] == h[1]; ok &= same
            print(f"same command twice, {f} identical: {same}")
    print("PASSED" if ok else "FAILED", f"(outputs in {tmp})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
