"""compare_runs.py A_DIR B_DIR : the same kpi.json bytes and the same hub_results.xlsx sheets (values) in two run folders.
Used to check that the conventional workflow reproduces the frozen version: python code/planning_tools/compare_runs.py FROZEN/outputs/C2 outputs/conventional/C2"""
import hashlib
import sys
from pathlib import Path

import pandas as pd


def md5(p):
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def main(a, b):
    a, b = Path(a), Path(b)
    ok = True
    for f in ("kpi.json",):
        same = md5(a / f) == md5(b / f)
        ok &= same
        print(f"{f}: {'same' if same else 'DIFFERENT'}")
    xa = pd.read_excel(a / "hub_results.xlsx", sheet_name=None)
    xb = pd.read_excel(b / "hub_results.xlsx", sheet_name=None)
    if set(xa) != set(xb):
        print("sheets differ:", set(xa) ^ set(xb)); ok = False
    for s in sorted(set(xa) & set(xb)):
        try:
            pd.testing.assert_frame_equal(xa[s], xb[s], check_dtype=False)
        except AssertionError as e:
            ok = False
            print(f"sheet {s}: DIFFERENT ({str(e).splitlines()[0][:120]})")
    print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1], sys.argv[2]) else 1)
