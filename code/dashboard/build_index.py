"""
build_index.py  -  the results pages, rebuilt from the output folders in seconds
=================================================================================
    python code/dashboard/build_index.py              (or: python dashboard/build_index.py OUTPUTS_FOLDER)

Reads every run folder outputs/<preset>/<case>/ (kpi.json, kpi_extra.json, run_info.json, settings_used.json, checks.csv,
trailers.js, decisions_log.csv, requests_log.csv) and writes
    outputs/index.html               home: conventional vs agentic for every case, the effect of each part, trade-offs,
                                     every run, compare two runs, what each number means
    outputs/<preset>/<case>/run.html one run: headline numbers, the request network, decisions, one trailer from dock to
                                     departure, checks and settings
    outputs/tables/*.csv             the same numbers for the paper (one script feeds the pages and the tables)
Plain HTML with the data inside: no server, no internet. Earlier results (old run B, the replay with hindsight) are read from
outputs/earlier_runs/ and are always labelled as such.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

CASE_ORDER = ["BASE", "C1", "C2", "BC1", "D1", "D2", "D3", "R1", "R2", "R3"]
CASE_TEXT = {"BASE": "Base week, nothing goes wrong", "C1": "Inbound delay: normal delays", "C2": "Inbound delay: routine delays",
             "BC1": "Bay closures: random inbound and outbound bays closed", "D1": "Demand: mild volume spike", "D2": "Demand: routine volume spike",
             "D3": "Demand: severe volume spike", "R1": "Road closure: one", "R2": "Road closure: routine", "R3": "Road closure: daily two hours"}
LABELS = {"conventional": "Conventional", "agentic": "Agentic",
          "agentic__no-hold": "Agentic without holding past the limit (D3)", "agentic__no-help": "Agentic without loader help (D4)",
          "agentic__no-early-dock": "Agentic without early docking (D1)", "agentic__no-requests": "Agentic without the requests",
          "agentic__no-reports": "Agentic without shared reports", "own-rules": "Own rules, no talking (new engine)",
          "sanity": "Sanity check: agentic engine, every part off",
          "earlier__same-rules": "Own rules, no talking (old run B)", "earlier__agentic-replay": "Agentic with replay (hindsight)"}
PART_TEXT = {"agentic__no-hold": "Holding past the limit (D3)", "agentic__no-help": "Loader help (D4)", "agentic__no-early-dock": "Early docking (D1)",
             "agentic__no-requests": "Requests between agents", "agentic__no-reports": "Shared reports"}
EXPECTED = {"BASE": (0, 0), "C1": (0, 10), "C2": (100, 200), "BC1": (2300, 2400)}   # pre-build estimate of missed parcels, agentic (pre-build checks)

KPIS = [  # key, words, definition, which way is better
    ("missed", "Missed parcels", "Parcels left behind by their trailer: on the door floor after the cut-off, or not loaded before it left. All journeys of the week.", "lower"),
    ("late1d", "More than a day late", "Parcels that left the hub more than 24 hours after their trailer's planned departure.", "lower"),
    ("outstanding", "Still waiting at the end", "Missed parcels not yet on a later trailer when the week ends.", "lower"),
    ("late_parcel_min", "Late parcel-minutes at stations", "For every parcel delivered in the run: minutes past its due time at its station (missed parcels through their later trip).", "lower"),
    ("late_trailers", "Trailers leaving after P", "Outbound trailers that left after their planned departure P.", "lower"),
    ("late_min", "Minutes past P", "Minutes after P, summed over the trailers that left late.", "lower"),
    ("door_overflow", "Door-floor overflow", "Parcels that found their door floor full and went to the overflow area.", "lower"),
    ("yard_wait", "Yard wait per inbound truck (min)", "Mean minutes an inbound truck waited in the yard before unloading.", "lower"),
    ("paused", "Unloading paused (min)", "Minutes the inbound bays paused because the loop was full.", "lower"),
    ("rerouted", "Parcels on a backup trip", "Parcels Sorting sent to another trip of their group at the junction.", "none"),
    ("box_overflow", "Staging-box overflow", "Missed parcels that found the staging box full.", "lower"),
]


def _sum(v):
    return float(sum(v)) if isinstance(v, list) else float(v or 0)


def kpis_of(k: dict, x: dict | None) -> dict:
    arrived = max(1.0, _sum(k["k2"]["arrived"]))
    out = {"missed": _sum(k["k5"]["missed"]), "late1d": _sum(k["k5"].get("late1d", 0)), "outstanding": _sum(k["k5"].get("outstanding", 0)),
           "late_trailers": _sum(k["k1"]["late"]), "late_min": round(_sum(k["k1"]["late_min_sum"]), 1),
           "yard_wait": round(_sum(k["k2"]["wait_sum"]) / arrived, 2), "paused": round(_sum(k["k3"]["paused_min"]), 1),
           "rerouted": _sum(k["k4"]["rerouted"]), "box_overflow": _sum(k["k6"].get("overflow", 0))}
    if x:
        out["late_parcel_min"] = x.get("late_parcel_min"); out["door_overflow"] = x.get("door_floor_overflow")
    return out


def read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_csv(p: Path) -> list:
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def scan(root: Path) -> list:
    runs = []
    for kp in sorted(root.glob("*/*/kpi.json")) + sorted(root.glob("earlier_runs/*/*/kpi.json")):
        d = kp.parent
        earlier = d.parent.parent.name == "earlier_runs"
        folder = ("earlier__" + d.parent.name) if earlier else d.parent.name
        if folder in ("tables",) or (not earlier and d.parent.name == "earlier_runs"):
            continue
        k = read_json(kp)
        if not k:
            continue
        x = read_json(d / "kpi_extra.json"); info = read_json(d / "run_info.json") or {}; st = read_json(d / "settings_used.json") or {}
        rel = d.relative_to(root).as_posix()
        label = LABELS.get(folder) or (st.get("text") and (folder + ": " + st.get("text"))) or folder
        runs.append({"folder": folder, "case": k.get("case", d.name), "label": label, "path": rel, "earlier": earlier,
                     "kpi": kpis_of(k, x), "extra": x or {}, "info": info, "switches_off": info.get("switches_off", []),
                     "changed": info.get("changed", []), "weights": (st.get("weights") or {}),
                     "hub": (d / "hub_dashboard.html").exists() or (not earlier and folder in ("conventional", "agentic")),   # main runs: also in hub_replay_dashboards.zip
                     "run_page": (d / "trailers.js").exists() or (d / "trailers.json").exists()})
    return runs


def tables(root: Path, runs: list):
    tdir = root / "tables"; tdir.mkdir(parents=True, exist_ok=True)
    by = {(r["folder"], r["case"]): r for r in runs}
    cases = [c for c in CASE_ORDER if any(r["case"] == c for r in runs)]
    head = ["case", "what happens"]
    for key, words, _, _ in KPIS:
        head += [f"{words} | Conventional", f"{words} | Agentic", f"{words} | change"]
    with open(tdir / "headline_conventional_vs_agentic.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(head)
        for c in cases:
            a = by.get(("conventional", c)); g = by.get(("agentic", c)); row = [c, CASE_TEXT.get(c, "")]
            for key, *_ in KPIS:
                va = a["kpi"].get(key) if a else None; vg = g["kpi"].get(key) if g else None
                row += [va, vg, (None if va is None or vg is None else round(vg - va, 2))]
            w.writerow(row)
    with open(tdir / "effect_of_each_part.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["case", "part switched off", "run folder"] + [f"{words} (change vs full agentic)" for _, words, _, _ in KPIS])
        for c in cases:
            g = by.get(("agentic", c))
            for part, txt in PART_TEXT.items():
                r = by.get((part, c))
                if r and g:
                    w.writerow([c, txt, part] + [(None if r["kpi"].get(k) is None or g["kpi"].get(k) is None else round(r["kpi"][k] - g["kpi"][k], 2)) for k, *_ in KPIS])
    with open(tdir / "all_runs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["run folder", "case", "label", "switches off", "checks passed", "checks total", "run time (s)", "code version"] + [words for _, words, _, _ in KPIS])
        for r in runs:
            i = r["info"]
            w.writerow([r["path"], r["case"], r["label"], " ".join(r["switches_off"]), i.get("checks_passed"), i.get("checks_total"), i.get("seconds"), i.get("code_version")]
                       + [r["kpi"].get(k) for k, *_ in KPIS])
    with open(tdir / "earlier_results_old_run_B_and_replay.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["case", "Conventional", "Own rules, no talking (old run B)", "Agentic with replay (hindsight)", "Agentic (live, final)", "missed parcels"])
        for c in cases:
            vals = [by.get((fo, c), {}).get("kpi", {}).get("missed") if by.get((fo, c)) else None for fo in ("conventional", "earlier__same-rules", "earlier__agentic-replay", "agentic")]
            w.writerow([c] + vals + ["missed parcels"])
    dcases = [c for c in ("BASE", "D1", "D2", "D3") if c in cases]
    with open(tdir / "demand_variation_cases.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["case", "what happens", "workflow"] + [words for _, words, _, _ in KPIS])
        for c in dcases:
            for fo in ("conventional", "agentic"):
                r = by.get((fo, c))
                if r:
                    w.writerow([c, CASE_TEXT.get(c, ""), LABELS[fo]] + [r["kpi"].get(k) for k, *_ in KPIS])


def page(title: str, body_html: str, data: dict, script: str, pre: str = "") -> str:
    css = (HERE / "results_style.css").read_text(encoding="utf-8")
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{title}</title>\n<style>\n{css}\n</style></head>\n<body class=\"viz-root\">\n{body_html}\n"
            + pre + "<script>\nconst DATA = " + json.dumps(data, separators=(",", ":")).replace("</", "<\\/") + ";\n" + script + "\n</script>\n</body></html>\n")


def build(root: Path) -> Path | None:
    root = Path(root)
    runs = scan(root)
    if not runs:
        print("no runs found under", root)
        return None
    tables(root, runs)
    gen = time.strftime("%Y-%m-%d %H:%M")
    versions = sorted({r["info"].get("code_version") for r in runs if r["info"].get("code_version")})
    data = {"runs": runs, "kpis": KPIS, "cases": [c for c in CASE_ORDER if any(r["case"] == c for r in runs)], "caseText": CASE_TEXT,
            "parts": PART_TEXT, "expected": EXPECTED, "generated": gen, "versions": versions, "labels": LABELS}
    home = page("Parcel hub results: conventional vs agentic", (HERE / "results_home.html").read_text(encoding="utf-8"), data,
                (HERE / "results_home.js").read_text(encoding="utf-8"))
    (root / "index.html").write_text(home, encoding="utf-8")
    body = (HERE / "results_run.html").read_text(encoding="utf-8"); js = (HERE / "results_run.js").read_text(encoding="utf-8")
    for r in runs:
        if r["earlier"] or not r["run_page"]:
            continue
        d = root / r["path"]
        reqs = read_csv(d / "requests_log.csv"); counts = {}
        for row in reqs[1:]:
            c_ = counts.setdefault(row[2], {"sent": 0, "yes": 0, "partly": 0, "no": 0}); c_["sent"] += 1
            if row[7] in c_:
                c_[row[7]] += 1
        cap = 6000                                                                # very long logs: the page keeps the first rows, the counts use all of them
        rd = {"run": r, "kpis": KPIS, "caseText": CASE_TEXT.get(r["case"], ""), "trailers": [] if (d / "trailers.js").exists() else (read_json(d / "trailers.json") or []),
              "decisions": read_csv(d / "decisions_log.csv"), "requests": reqs[:cap + 1], "reqCounts": counts, "reqTotal": max(0, len(reqs) - 1), "checks": read_csv(d / "checks.csv"),
              "files": [f for f in ("kpi.json", "kpi_extra.json", "hub_results.xlsx", "decisions_log.csv", "requests_log.csv", "settings_used.json", "checks.csv", "bay_assignment.xlsx") if (d / f).exists()],
              "settings": read_json(d / "settings_used.json") or {}, "depth": len(Path(r["path"]).parts)}
        (d / "run.html").write_text(page(f"{r['case']} · {r['label']}", body, rd, js, pre='<script src="trailers.js"></script>\n'), encoding="utf-8")
    print("results pages:", root / "index.html", f"({len(runs)} runs)")
    return root / "index.html"


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / "outputs")
