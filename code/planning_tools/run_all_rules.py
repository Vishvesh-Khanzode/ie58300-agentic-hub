"""PRIO_HOOK: run every case under both inbound rules (Prio = baseline -> outputs/, FCFS -> outputs_fcfs/).
    python planning_tools/run_all_rules.py            (about 10 minutes)"""
import subprocess, sys, os
from pathlib import Path
HUB = Path(__file__).resolve().parent.parent
CASES = ["BASE", "C1", "C2", "BC1", "D1", "D2", "D3", "R1", "R2", "R3"]
for rule in ["prio", "fcfs"]:
    for c in CASES:
        print(f"--- {rule} {c}", flush=True)
        r = subprocess.run([sys.executable, "hub.py", "--case", c, "--inbound-rule", rule, "--no-open"] if "--no-open" in open(HUB / "hub.py", encoding="utf-8").read()
                           else [sys.executable, "hub.py", "--case", c, "--inbound-rule", rule], cwd=HUB, capture_output=True, text=True)
        bad = [l.strip() for l in r.stdout.splitlines() if l.rstrip().endswith("False")]
        print("exit", r.returncode, "| checks False:", bad if bad else "none", flush=True)
        if r.returncode: print(r.stderr[-2000:], flush=True)
