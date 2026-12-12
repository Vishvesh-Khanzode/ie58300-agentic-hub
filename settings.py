"""
settings.py  -  presets, switches and weights of the hub model
==============================================================
A PRESET is a named set of switches. A SWITCH turns one part of the agentic workflow on or off; off always means
"use the conventional rule for that part". The conventional preset runs the unchanged conventional code path.

    python hub.py --case C2 --preset conventional
    python hub.py --case C2 --preset agentic
    python hub.py --case C2 --preset agentic --switch D3_hold=off          # one part off -> outputs/agentic__D3_hold-off/C2/
    python hub.py --case C2 --settings my_settings.json                      # a settings file (same keys as below)

Every run copies the settings it used into its output folder (settings_used.json).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

# ----------------------------------------------------------------------------------------------------------------------
# SWITCHES. Layer: R = reports (information), Q = request, D = decision. "Others' info" = the rule needs another agent's reports.
# ----------------------------------------------------------------------------------------------------------------------
SWITCHES = {
    # name               (layer, owner,      others' info, what OFF means)
    "reports":           ("R", "all",        False, "each agent sees only its own state (Dispatch: its floor, its loader, the plan)"),
    "SIR1":              ("Q", "Sorting",    True,  "Sorting never asks Inbound to slow down (helper crews stay when the loop is near full)"),
    "SDR3":              ("Q", "Sorting",    True,  "Sorting never asks Dispatch to dock early, so D1 never fires"),
    "DSR4":              ("Q", "Dispatch",   True,  "late parcels of a station the loader passed stay on their trailer (loaded out of order)"),
    "LDR7_hold":         ("Q", "Load",       True,  "Load never asks for a hold, so D3 never fires"),
    "LDR7_take":         ("Q", "Load",       True,  "missed parcels get the conventional trip (same shift, next day)"),
    "SLR8":              ("Q", "Sorting",    True,  "a parcel with no backup in its freight group gets no other trip"),
    "I3_crews":          ("D", "Inbound",    False, "each inbound bay keeps its own crew"),
    "D1_free_door":      ("D", "Dispatch",   False, "a trailer docks at its planned time even if its door is free earlier"),
    "D1_handover":       ("D", "Dispatch",   True,  "a complete trailer is never released early to free the door"),
    "D3_hold":           ("D", "Dispatch",   True,  "a trailer never waits past its limit U"),
    "D4_help":           ("D", "Dispatch",   False, "one loader per door, never a helper"),
    "D4_reports":        ("D", "Dispatch",   True,  "D4 judges the risk from the parcels already on the floor only"),
    "D5_same_day":       ("D", "Dispatch",   False, "missed parcels go on the same shift's trip the next day"),
    "D6_move_on":        ("D", "Dispatch",   False, "the loader waits for every station to be complete"),
    "U_no_cap":          ("D", "Dispatch",   False, "the limit U keeps the conventional P + 30 cap"),
    "full_leaves_early": ("D", "Dispatch",   False, "a full trailer waits for P"),
}
NEEDS = {"D1_handover": ["reports", "SDR3"], "D1_free_door": ["SDR3"], "D3_hold": ["reports", "LDR7_hold"], "D4_reports": ["reports", "D4_help"],
         "D5_same_day": ["LDR7_take"], "DSR4": ["D6_move_on"], "SIR1": ["I3_crews"]}

WEIGHTS = {
    "overflow_weight": 4.0,      # parcel-minutes per parcel sent to the door-floor overflow (2 extra laps x 2 min)
    "help_factor": 1.8,          # D4: two loaders load at 1.8 x one loader
    "walk_min": 3.0,             # D4: a helper walks 3 min each way
    "help_min": 10.0,            # D4: a help window shorter than this is not worth the walk
    "move_on_idle_min": 5.0,     # D6: minutes the loader stands idle before it moves to the next station
    "dock_trigger_share": 0.40,  # D1: Sorting asks to dock once 40% of a trailer's parcels are sorted
    "d4_check_min": 5.0,         # D4: minutes between two risk checks of a docked trailer (and at once on a dock)
    "d3_recompute_min": 1.0,     # D3: a hold is re-valued at most once a minute (and at once on a new parcel report)
    "d3_window_min": 60.0,       # D3: Load starts asking this many minutes before U
    "d3_search_min": 240.0,      # D3: candidate leave times are searched up to U + this (a search range, not a limit on the wait)
    "ride_min": 3.2,             # reports: belt end of an inbound bay -> outbound door, minutes
    "overdue_default_min": 30.0, # reports: expected lateness of an overdue truck before any late truck has been seen
}

PRESETS = {
    "conventional": {"engine": "conventional", "text": "Conventional: today's rules at every point, departures from the plan's ready times (unchanged code path)"},
    "agentic":      {"engine": "live", "text": "Agentic: one live play, every report, request and decision on", "switches": {}},
    "sanity":       {"engine": "live", "text": "Sanity run: the live engine with every decision and request off (reports on): only the departures differ from conventional",
                     "switches": {k: (k == "reports") for k in SWITCHES}},
    "own-rules":    {"engine": "live", "text": "Own rules, no talking: each agent uses only its own information (reports and requests off)",
                     "switches": {"reports": False, "SIR1": False, "SDR3": False, "DSR4": False, "LDR7_hold": False, "LDR7_take": False, "SLR8": False}},
    # earlier versions, kept so the numbers reported before can be re-made (not the final agentic workflow)
    "agentic-replay": {"engine": "replay", "text": "Earlier agentic version: live round + 3 replay rounds with hindsight (an upper bound, not live)"},
    "same-rules":     {"engine": "same-rules", "text": "Earlier run B: conventional engine + Dispatch's own rules, no messages"},
}

# one-off runs: the agentic preset with one part off (run_all.py runs them on C1, C2, BC1, D2)
ONE_OFF = {
    "agentic__no-hold":       {"D3_hold": False},
    "agentic__no-help":       {"D4_help": False},
    "agentic__no-early-dock": {"D1_free_door": False, "D1_handover": False},
    "agentic__no-requests":   {"SIR1": False, "SDR3": False, "DSR4": False, "LDR7_hold": False, "LDR7_take": False, "SLR8": False},
    "agentic__no-reports":    {"reports": False},
}


def resolve(preset: str = "conventional", switches: list[str] | None = None, settings_file: str | None = None, name: str | None = None) -> dict:
    """The settings of one run: engine, switches (all of them, True/False), weights, output folder name, and the switches that
    were turned off only because a switch they need is off."""
    fs = {}
    if settings_file:
        fs = json.loads(Path(settings_file).read_text(encoding="utf-8"))
        preset = fs.get("preset", preset)
    if preset in ONE_OFF:                                        # a one-off run name can be used as a preset
        base, extra = "agentic", dict(ONE_OFF[preset])
    else:
        base, extra = preset, {}
    if base not in PRESETS:
        raise SystemExit(f"unknown preset {preset!r}; choose from {', '.join(list(PRESETS) + list(ONE_OFF))}")
    pr = PRESETS[base]
    sw = {k: True for k in SWITCHES}
    sw.update(pr.get("switches", {}))
    sw.update(extra)
    sw.update({k: bool(v) for k, v in fs.get("switches", {}).items()})
    changed = []
    for s in switches or []:
        if "=" not in s:
            raise SystemExit(f"--switch needs name=on|off, got {s!r}")
        k, v = s.split("=", 1)
        if k == "ALL":                                                           # --switch ALL=off: every switch (then turn single ones back on)
            for kk in SWITCHES:
                sw[kk] = v.strip().lower() in ("on", "1", "true", "yes")
            changed.append(f"ALL-{v.strip().lower()}")
            continue
        if k not in SWITCHES:
            raise SystemExit(f"unknown switch {k!r}; choose from {', '.join(SWITCHES)}")
        sw[k] = v.strip().lower() in ("on", "1", "true", "yes")
        changed.append(f"{k}-{'on' if sw[k] else 'off'}")
    forced = []
    for _ in range(3):                                           # a switch whose prerequisite is off is off too
        for k, req in NEEDS.items():
            if sw[k] and not all(sw[r] for r in req):
                sw[k] = False; forced.append(k)
    w = copy.deepcopy(WEIGHTS); w.update(fs.get("weights", {}))
    folder = name or fs.get("name") or (preset + ("__" + "_".join(changed) if changed else ""))
    if any(abs(w[k] - WEIGHTS[k]) > 1e-12 for k in WEIGHTS) and not (name or fs.get("name")):
        folder += "__" + "_".join(f"{k}-{w[k]:g}" for k in WEIGHTS if abs(w[k] - WEIGHTS[k]) > 1e-12)
    return {"preset": preset, "engine": pr["engine"], "text": pr["text"], "switches": sw, "weights": w, "folder": folder,
            "forced_off": sorted(set(forced)), "changed": changed}


def describe(st: dict) -> str:
    off = [k for k, v in st["switches"].items() if not v]
    if st["engine"] != "live":
        return st["text"]
    return st["text"] + ("" if not off else "; OFF: " + ", ".join(off))


def write_used(st: dict, out: Path):
    d = dict(st)
    d["switch_meaning_when_off"] = {k: SWITCHES[k][3] for k in SWITCHES}
    (Path(out) / "settings_used.json").write_text(json.dumps(d, indent=2), encoding="utf-8")
