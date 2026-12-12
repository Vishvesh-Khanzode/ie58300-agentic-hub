"""
same_rules.py  -  RUN B: the conventional workflow with Dispatch's operating rules of the agentic workflow
=========================================================================================================
Why: the project brief (page 4) says not to give only the agentic workflow stronger local decision methods. Today the agentic run uses
four Dispatch rules that the conventional run does not. None of them needs a message between functions. Run B gives the conventional
workflow those four rules and nothing else, so that

    A (conventional) -> B (conventional, same Dispatch rules)   = what Dispatch's rules change
    B -> C (agentic)                                           = what the functions talking to each other changes

B changes nothing in A or C: it is an extra run, written to outputs/same_rules/<case>/.

    python hub.py --case C2 --workflow same-rules                  B with Dispatch rules 1, 2, 3 and 6  -> outputs/same_rules/C2/
    python hub.py --case C2 --workflow same-rules --b-rules 126    B without rule 3 (full trailers wait for P) -> outputs/same_rules_126/C2/

THE FOUR RULES (the same calculations the agentic run uses, in agents/dispatch_agent.py; nothing is re-written)
  1  A parcel misses its trailer: it goes on the earliest trip THE SAME DAY that stops at its station, has room, and that the staging
     box can still feed in time (the parcel leaves the box at least 10 min before that trip's cut-off).   Conventional: same shift next day.
  2  Holding limit U = min(L, next trailer's dock at the same door - 10 min), never below P: no 30-min cap.  Conventional: also <= P + 30.
  3  A trailer that is full before P leaves as soon as it is loaded.                                         Conventional: it waits for P.
  6  A loader that has stood idle 5 min because some parcels of its current station are late starts loading the next station's parcels;
     the late ones are loaded when they arrive (if before the cut-off).                                       Conventional: it keeps waiting.
     In the agentic run Dispatch ALSO asks Sorting to send those late parcels to another trip (DSR4). That is talking: off in B.

STAYS AS IN THE CONVENTIONAL RUN: the plan, trips, doors and dock times; the unloading order (Prio) and the inbound bays and crews
(Inbound's code, the conventional branch; no crew help); the sorter and the backup trips; the staging boxes. No messages between
functions: Sorting never asks Load for a trip (SLR8), Sorting never tells Inbound anything (SIR1), Dispatch never asks Sorting (DSR4).
Not in B (agentic only, and only in the agentic run's later passes): loader help (D4), early docks (D1), door swaps (D2), the hold rule (D3).
"""
from __future__ import annotations

import numpy as np

RULES = {
    1: "Missed parcel: earliest same-day trip with room that the staging box can still feed in time (conventional: same shift, next day)",
    2: "Holding limit: min(L, next dock at the door - 10 min), no 30-min cap (conventional: also at most P + 30)",
    3: "A full trailer leaves as soon as it is loaded, even before P (conventional: it waits for P)",
    6: "Loader idle 5 min waiting for late parcels of one station: it starts the next station; late parcels are loaded when they arrive (conventional: it waits)",
}
ALL = (1, 2, 3, 6)


def parse(text: str | None) -> tuple:
    """'1236' or '1,2,3,6' or 'none' -> sorted tuple of rule numbers."""
    if text is None:
        return ALL
    t = str(text).strip().lower()
    if t in ("", "none", "0"):
        return ()
    got = sorted({int(ch) for ch in t if ch.isdigit()})
    bad = [r for r in got if r not in RULES]
    if bad:
        raise SystemExit(f"--b-rules: rule(s) {bad} do not exist; Dispatch's rules in run B are 1, 2, 3 and 6")
    return tuple(got)


def folder(rules: tuple) -> str:
    """outputs/<folder>/<case>/: same_rules = all four rules; same_rules_126 = rules 1, 2 and 6; same_rules_none = none (test)."""
    if tuple(rules) == ALL:
        return "same_rules"
    return "same_rules_" + ("".join(str(r) for r in rules) if rules else "none")


def run(ctx: dict, rules: tuple):
    """One run of the week (no look-back passes), conventional workflow + Dispatch's rules. Returns what staging_passes returns, plus win and alt."""
    from agents import dispatch_agent as DA                       # the agentic run's own calculations (u_limit, make_assign_missed, constants)
    hc = ctx["hc"]
    win = ctx["win"].copy()
    win["U_plan_min"] = win["U_min"]
    if 2 in rules:                                                # rule 2: U = min(L, next dock at the door - 10), never below P
        win["U_min"] = DA.u_limit(win, win["L_min"].to_numpy(dtype=float))
    P = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in ctx["P"].items()}
    tab_eff = ctx["tab"] if ctx["tab_open"] is None else ctx["tab_open"]
    alt = ctx["alt_tables"](hc, ctx["cfg"], P, win, ctx["log"], ctx["asg"], tab_eff, ctx["cand_fg"], ctx["off_trip"], ctx["g2fg"])
    pol = {"prio": None,                   # unloading order: the conventional branch (Prio from the inbound log), Inbound's code untouched
           "crews": None,                  # no crew help (Inbound's rule, agentic only)
           "slr8": False,                  # Sorting never asks Load for a trip
           "dsr4": False,                  # Dispatch never asks Sorting to re-route late parcels
           "stage_release": 6 in rules,    # rule 6: the loader moves on after RELEASE_IDLE minutes
           "release_idle_min": DA.RELEASE_IDLE,
           "agentic_load": True,           # the loader that can move on (with rule 6 off it loads exactly like the conventional loader: checked)
           "help_factor": DA.HELP_FACTOR, "help_win": {}, "r_ld_k": None,   # no loader help (D4)
           "ev": []}
    if 1 in rules:
        pol["assign_missed"] = DA.make_assign_missed([], hc)    # rule 1: the agentic missed-parcel booking (D5 with the box check)
    res = ctx["staging_passes"](hc, P, win, ctx["trk"], ctx["tab"], ctx["nst"], alt, ctx["n_in"], ctx["base_load"],
                                inb=ctx["inb"], tab_open=ctx["tab_open"], pol=pol)
    return res + (win, alt)


def checks(rules: tuple, win, outs, P, S, L) -> list:
    """Checks of run B (added to the Checks sheet)."""
    from agents import dispatch_agent as DA
    from sorting import out_of_order
    out = []
    if 2 in rules:
        Uexp = DA.u_limit(win, win["L_min"].to_numpy(dtype=float))
        out.append(["Rule 2: every holding limit U = min(L, next dock at the door - 10 min), never below P (no 30-min cap)",
                    bool(np.allclose(win["U_min"].to_numpy(dtype=float), Uexp, atol=1e-6))])
    ag = S.get("ag", {})
    out.append(["Run B: no messages between functions (no trip asked from Load, no late parcels re-routed at Dispatch's request)",
                int(ag.get("slr8", 0)) == 0 and int(ag.get("dsr4_alt", 0)) == 0])
    if 6 in rules:
        bad = out_of_order(P, S, L)
        rel = ag.get("relsd")
        ok6 = True
        if len(bad):
            ok6 = rel is not None and bool(rel[P["out_truck"][bad], S["stage"][bad]].all())
        out.append(["Rule 6: last stop loaded first on every trailer, except where the loader moved on after 5 idle min (%d parcels)" % len(bad), ok6])
    return out
