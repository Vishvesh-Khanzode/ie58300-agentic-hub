"""Side by side Summary of several runs (used to see what a new case changes and to prove old cases did not change).
    python planning_tools/compare_cases.py outputs/BASE outputs/C1 outputs/C2 outputs/BC1 outputs/D1 [--only-different]"""
import sys
from pathlib import Path
import pandas as pd


def main(args):
    only_diff = "--only-different" in args; folders = [a for a in args if not a.startswith("--")]
    cols = {}
    for f in folders:
        s = pd.read_excel(Path(f) / "hub_results.xlsx", sheet_name="Summary").iloc[:, :2]; s.columns = ["item", "value"]
        s["item"] = s["item"].astype(str).str.strip()
        cols[Path(f).name] = s.drop_duplicates("item", keep="first").set_index("item")["value"]
    df = pd.DataFrame(cols).fillna("")
    for item, row in df.iterrows():
        if only_diff and len(set(map(str, row.values))) == 1:
            continue
        print(f"{item[:80]:80s} | " + " | ".join(f"{str(v)[:30]:>30s}" for v in row.values))


if __name__ == "__main__":
    main(sys.argv[1:])
