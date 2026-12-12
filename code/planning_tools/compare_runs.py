"""compare_runs.py A_DIR B_DIR [--ignore KEY ...]
==============================================
Are two run folders the same? Compares kpi.json, and every sheet of hub_results.xlsx (values) when both folders have one.

    python code/planning_tools/compare_runs.py OLD/outputs/earlier_runs/same-rules/C2 outputs/conventional/C2 --ignore workflow

checks that the Conventional baseline reproduces the former run B of the team's build ("ie58300-agentic-hub (1).zip"), which kept only
kpi.json. --ignore drops top-level keys of kpi.json before comparing (this build adds the key "workflow"); without it the files are
compared byte for byte."""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


def md5(p):
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def main(a, b, ignore=()):
    a, b = Path(a), Path(b)
    ok = True
    if ignore:
        ja, jb = (json.loads((d / "kpi.json").read_text()) for d in (a, b))
        for k in ignore:
            ja.pop(k, None); jb.pop(k, None)
        same = ja == jb
        print(f"kpi.json (without {', '.join(ignore)}): {'same' if same else 'DIFFERENT'}")
    else:
        same = md5(a / "kpi.json") == md5(b / "kpi.json")
        print(f"kpi.json: {'same' if same else 'DIFFERENT'}")
    ok &= same
    if (a / "hub_results.xlsx").exists() and (b / "hub_results.xlsx").exists():
        xa = pd.read_excel(a / "hub_results.xlsx", sheet_name=None)
        xb = pd.read_excel(b / "hub_results.xlsx", sheet_name=None)
        for s in sorted(set(xa) ^ set(xb)):
            print(f"sheet {s}: only in one folder")
        for s in sorted(set(xa) & set(xb)):
            try:
                pd.testing.assert_frame_equal(xa[s], xb[s], check_dtype=False)
            except AssertionError as e:
                ok = False
                print(f"sheet {s}: DIFFERENT ({str(e).splitlines()[0][:120]})")
    else:
        print("hub_results.xlsx: not in both folders, not compared")
    print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="compare two run folders")
    ap.add_argument("a"); ap.add_argument("b")
    ap.add_argument("--ignore", nargs="*", default=[], help="top-level keys of kpi.json to leave out")
    x = ap.parse_args()
    raise SystemExit(0 if main(x.a, x.b, x.ignore) else 1)
