"""
build_index.py  -  the results pages, rebuilt from the output folders in seconds
=================================================================================
    python code/dashboard/build_index.py              (or: python dashboard/build_index.py OUTPUTS_FOLDER)

Reads every run folder outputs/<preset>/<case>/ (kpi.json, kpi_extra.json, run_info.json, settings_used.json, checks.csv,
trailers.js, decisions_log.csv, requests_log.csv) and writes
    outputs/index.html               home: Conventional baseline vs Agentic for every case, the effect of each part of the agentic
                                     workflow, which decision targets which KPI, every run and its checks
    outputs/<preset>/<case>/run.html one run: headline numbers, the requests between agents, the decisions, one trailer from dock to
                                     departure, checks and settings
    outputs/kpi_dashboard.html       the KPI page: the team's six KPIs per case and per day, for each model, the two compared, and the
                                     agentic run compared with the same run with one part switched off (kpi_page.write_kpi_page)
    outputs/tables/*.csv             the same numbers for the paper (one script feeds the pages and the tables)
Plain HTML with the data inside: no server, no internet.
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
LABELS = {"conventional": "Conventional baseline", "agentic": "Agentic",
          "agentic__no-hold": "Agentic without holding past the limit (D3)", "agentic__no-help": "Agentic without loader help (D4)",
          "agentic__no-early-dock": "Agentic without early docking (D1)", "agentic__no-requests": "Agentic without the requests",
          "agentic__no-reports": "Agentic without shared reports", "agentic__no-refusals": "Agentic without the refusal rules (DSR4, SLR8, SIR1)"}
PART_TEXT = {"agentic__no-hold": "Holding past the limit (D3)", "agentic__no-help": "Loader help (D4)", "agentic__no-early-dock": "Early docking (D1)",
             "agentic__no-requests": "Requests between agents", "agentic__no-reports": "Shared reports", "agentic__no-refusals": "Refusal rules (DSR4, SLR8, SIR1)"}

KPIS = [  # key, words, definition, which way is better, KPI letter (KPI_LETTERS: the team's six KPIs K1-K6 and the measures added with them)
    ("missed", "Missed parcels", "Parcels left behind by their trailer: on the door floor after the cut-off, or not loaded before it left. All journeys of the week.", "lower", "M"),
    ("outstanding", "Missed, still waiting at the end", "Missed parcels not yet on a later trailer when the week ends.", "lower", "M"),
    ("late1d", "More than a day late", "Parcels that left the hub more than 24 hours after their first trailer's planned departure.", "lower", "D"),
    ("late_trailers", "Trailers leaving after P", "Outbound trailers that left after their planned departure P.", "lower", "L"),
    ("late_min", "Minutes past P", "Minutes after P, summed over the trailers that left late.", "lower", "L"),
    ("late_parcel_min", "Late parcel-minutes at stations", "For every parcel: minutes past its due time at its station (missed parcels through their later trip).", "lower", "L"),
    ("yard_wait", "Yard hold per inbound truck (min)", "Mean minutes an inbound truck waited in the yard before unloading.", "lower", "H"),
    ("paused", "Unloading paused (min)", "Minutes unloading stood still because the inbound arm backed up (sorting loop full), summed over the bays.", "lower", "U"),
    ("rerouted", "Re-routed parcels", "Parcels Sorting sent to another trip (a backup trip) because their planned trailer could not take them.", "lower", "R"),
    ("door_overflow", "Door-floor overflow", "Parcels that found their door floor full and went to the overflow area (two extra laps).", "lower", "O"),
    ("box_overflow", "Staging-box overflow", "Missed parcels that found the staging box full.", "lower", "O"),
]
KPI_LETTERS = {"L": "Late departures (K1), and the added late parcel-minutes", "H": "Inbound hold time (K2)", "U": "Unloading time delay (K3)",
               "R": "Re-routed parcels (K4)", "M": "Missed parcels (K5)", "D": "More than a day late (K5)",
               "O": "Overflow: staging box (K6), and the added door-floor overflow"}

# which decision or request targets which KPI, and how each model takes it ("live" = decided during the run from what the agents
# know at that minute; "rule" = a fixed rule; "-" = not in that model)
DECISION_MAP = [  # code, owner, what, conventional baseline, agentic, KPI letters
    ("I1", "Inbound", "Yard release order (Prio)", "rule", "rule", "HM"),
    ("I3", "Inbound", "Crew help: an idle crew helps a busy bay of its arm", "-", "live", "HM"),
    ("SIR1", "Sorting → Inbound", "Request: slow the unloading when the loop is at its soft cap; Inbound may keep a helper (refusal)", "-", "live", "OMHU"),
    ("S1", "Sorting", "Backup trip for a parcel at the junction", "rule", "live", "MDR"),
    ("DSR4", "Dispatch → Sorting", "Request: send late parcels of a passed station to a backup trip; Sorting keeps those that make their own trailer at no cost (refusal)", "-", "live", "RML"),
    ("S2", "Sorting", "Extra laps when a door floor is full", "rule", "rule", "O"),
    ("S3", "Sorting", "Loop admission (sends SIR1 in the agentic run)", "rule", "live", "OHU"),
    ("S4", "Sorting", "Missed parcels let back onto the loop from the staging box", "rule", "rule", "MO"),
    ("SLR8", "Sorting → Load", "Request: another trip when a parcel has no backup; Load says no when the parcel's fallback trip is no worse (refusal)", "-", "live", "RMD"),
    ("L3", "Load", "Pick-up order of missed parcels", "rule", "rule", "MD"),
    ("SDR3", "Sorting → Dispatch", "Request: dock early, answered by D1", "-", "live", "OM"),
    ("D1", "Dispatch", "Dock early, or hand the door over from a complete trailer", "-", "live", "OM"),
    ("LDR7 hold", "Load → Dispatch", "Request: hold the trailer past its limit, answered by D3", "-", "live", "MLD"),
    ("D3", "Dispatch", "Hold past the limit when the parcels caught are worth more than the lateness caused", "-", "live", "MLD"),
    ("D4", "Dispatch", "Loader help from an empty door of the same arm", "-", "live", "ML"),
    ("LDR7 take", "Load → Dispatch", "Request: take missed parcels on a later trip, answered by D5", "-", "live", "MDO"),
    ("D5", "Dispatch", "Earliest same-day trip with room for a missed parcel", "rule", "live", "MDO"),
    ("D6", "Dispatch", "The loader moves on after 5 idle minutes (sends DSR4 in the agentic run)", "rule", "live", "MLR"),
    ("U", "Dispatch", "Limit U = min(L, next dock − 10), no P + 30 cap", "rule", "rule", "ML"),
    ("Full", "Dispatch", "A full trailer leaves when full", "rule", "rule", "L"),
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
    for kp in sorted(root.glob("*/*/kpi.json")):
        d = kp.parent
        folder = d.parent.name
        if folder in ("tables", "logs"):
            continue
        k = read_json(kp)
        if not k:
            continue
        x = read_json(d / "kpi_extra.json"); info = read_json(d / "run_info.json") or {}; st = read_json(d / "settings_used.json") or {}
        rel = d.relative_to(root).as_posix()
        label = LABELS.get(folder) or (st.get("text") and (folder + ": " + st.get("text"))) or folder
        runs.append({"folder": folder, "case": k.get("case", d.name), "label": label, "path": rel,
                     "kpi": kpis_of(k, x), "extra": x or {}, "info": info, "switches_off": info.get("switches_off", []),
                     "changed": info.get("changed", []), "weights": (st.get("weights") or {}),
                     "hub": (d / "hub_data.js").exists() and folder in ("conventional", "agentic"),   # main runs are in the hub playback page (outputs/hub_dashboard.html)
                     "run_page": (d / "trailers.js").exists() or (d / "trailers.json").exists()})
    return runs


def tables(root: Path, runs: list):
    tdir = root / "tables"; tdir.mkdir(parents=True, exist_ok=True)
    by = {(r["folder"], r["case"]): r for r in runs}
    cases = [c for c in CASE_ORDER if any(r["case"] == c for r in runs)]
    head = ["case", "what happens"]
    for key, words, *_ in KPIS:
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
        w = csv.writer(f); w.writerow(["case", "part switched off", "run folder"] + [f"{words} (change vs full agentic)" for _, words, *_ in KPIS])
        for c in cases:
            g = by.get(("agentic", c))
            for part, txt in PART_TEXT.items():
                r = by.get((part, c))
                if r and g:
                    w.writerow([c, txt, part] + [(None if r["kpi"].get(k) is None or g["kpi"].get(k) is None else round(r["kpi"][k] - g["kpi"][k], 2)) for k, *_ in KPIS])
    with open(tdir / "all_runs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["run folder", "case", "label", "switches off", "checks passed", "checks total", "run time (s)", "code version"] + [words for _, words, *_ in KPIS])
        for r in runs:
            i = r["info"]
            w.writerow([r["path"], r["case"], r["label"], " ".join(r["switches_off"]), i.get("checks_passed"), i.get("checks_total"), i.get("seconds"), i.get("code_version")]
                       + [r["kpi"].get(k) for k, *_ in KPIS])
    dcases = [c for c in ("BASE", "D1", "D2", "D3") if c in cases]
    with open(tdir / "demand_variation_cases.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["case", "what happens", "workflow"] + [words for _, words, *_ in KPIS])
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
            "parts": PART_TEXT, "generated": gen, "versions": versions, "labels": LABELS, "letters": KPI_LETTERS, "decmap": DECISION_MAP}
    home = page("Parcel hub: Conventional baseline vs Agentic", (HERE / "results_home.html").read_text(encoding="utf-8"), data,
                (HERE / "results_home.js").read_text(encoding="utf-8"))
    (root / "index.html").write_text(home, encoding="utf-8")
    body = (HERE / "results_run.html").read_text(encoding="utf-8"); js = (HERE / "results_run.js").read_text(encoding="utf-8")
    for r in runs:
        if not r["run_page"]:
            continue
        d = root / r["path"]
        reqs = read_csv(d / "requests_log.csv"); counts = {}
        for row in reqs[1:]:
            c_ = counts.setdefault(row[2], {"sent": 0, "yes": 0, "partly": 0, "no": 0}); c_["sent"] += 1
            if row[7] in c_:
                c_[row[7]] += 1
        cap = 6000                                                                # very long logs: the page keeps the first rows, the counts use all of them
        rd = {"run": r, "kpis": KPIS, "letters": KPI_LETTERS, "decmap": DECISION_MAP, "caseText": CASE_TEXT.get(r["case"], ""), "trailers": [] if (d / "trailers.js").exists() else (read_json(d / "trailers.json") or []),
              "decisions": read_csv(d / "decisions_log.csv"), "requests": reqs[:cap + 1], "reqCounts": counts, "reqTotal": max(0, len(reqs) - 1), "checks": read_csv(d / "checks.csv"),
              "files": [f for f in ("kpi.json", "kpi_extra.json", "hub_results.xlsx", "decisions_log.csv", "requests_log.csv", "settings_used.json", "checks.csv", "bay_assignment.xlsx") if (d / f).exists()],
              "settings": read_json(d / "settings_used.json") or {}, "depth": len(Path(r["path"]).parts)}
        (d / "run.html").write_text(page(f"{r['case']} · {r['label']}", body, rd, js, pre='<script src="trailers.js"></script>\n'), encoding="utf-8")
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    import scenarios
    from dashboard import kpi_page
    kp = kpi_page.write_kpi_page(root, scenarios.catalog(), PART_TEXT)          # the KPI page reads the same kpi.json files
    print("results pages:", root / "index.html", f"({len(runs)} runs)", "· KPI page:", kp)
    return root / "index.html"


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / "outputs")
