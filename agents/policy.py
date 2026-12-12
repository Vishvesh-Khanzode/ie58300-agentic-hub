"""
policy.py  -  the AGENTIC workflow: four agents (Inbound, Sorting, Load, Dispatch) wrapped around the unchanged hub model
=======================================================================================================================
The model (hub.py, sorting.py, dispatch.py, inbound.py) is not changed for the agents: it has SOCKETS, places where a rule can be asked
instead of applied (pol = None keeps today's rule, so the conventional workflow is exactly the final baseline). The agents answer at the sockets.

Two kinds of decisions:
  LIVE  (inside the run, at the moment they happen): yard order = the baseline's Prio (not an agent decision), I3 crew help + SIR1, S1 alternates + DSR4 + SLR8, D6 stage release,
        D5/L3 missed parcels on same-day trips.  Taken whenever they improve things (no margin).
  PLAN  (between rounds, from the forecast of the previous round): D1 early docks (SDR3), D2 door swaps (IDR2), D3 holds (LDR7, hold rule),
        D4 loader help.  A round of plan changes is kept only if it saves at least CHANGE_MARGIN = 60 cost units
        (cost = missed parcels + LAMBDA x late minutes + overflow parcels, LAMBDA = 2; dispatch.py).

Rounds: 0 live decisions only (U = min(L, next dock - 10), plan docks)  ->  1 + D2, D1, D4  ->  2 + D3 hold rule  ->  3 refresh D1, D4.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd

import dispatch as dsp
from agents import dispatch_agent as DA
from agents import inbound_agent as IA
from agents import messages as MS
from agents.bus import Bus


class AgenticPolicy:
    def __init__(self, case: str = "BASE", rounds: int = 3, quiet: bool = False):
        self.case = case
        self.max_rounds = rounds
        self.quiet = quiet
        self.rounds = []
        self.keys = None

    # ------------------------------------------------------------------ socket dictionary of one round
    def _pol(self, st: dict) -> dict:
        cap = int(self.ctx["hc"].loop_capacity)                                       # HUB_140K_AG: soft cap 90%, resume 80% of the loop (was 180 / 160 of 200)
        crews = dict(IA.CREW, soft=int(round(IA.SOFT_SHARE * cap)), resume=int(round(IA.RESUME_SHARE * cap)))
        return {"prio": self.keys, "crews": crews, "stage_release": True, "release_idle_min": DA.RELEASE_IDLE, "slr8": True,
                "agentic_load": True, "help_factor": DA.HELP_FACTOR, "help_win": st["help_win"], "r_ld_k": st["r_ld_k"],
                "assign_missed": DA.make_assign_missed(st.setdefault("d5_rows", []), self.ctx["hc"]), "ev": []}   # HUB_140K_AG: hc for fix 2 (box reach)

    def _run(self, ctx: dict, st: dict, label: str):
        hc = ctx["hc"]
        win = st["win"]
        P = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in ctx["P"].items()}
        tab_eff = ctx["tab"] if ctx["tab_open"] is None else ctx["tab_open"]
        alt = ctx["alt_tables"](hc, ctx["cfg"], P, win, ctx["log"], ctx["asg"], tab_eff, ctx["cand_fg"], ctx["off_trip"], ctx["g2fg"])
        pol = self._pol(st)
        if not self.quiet:
            print(f"  AGENTS round {len(self.rounds)}: {label}")
        Pc, S, L, outs, stg, runs, A, npass, conv = ctx["staging_passes"](hc, P, win, ctx["trk"], ctx["tab"], ctx["nst"], alt, ctx["n_in"],
                                                                          ctx["base_load"], inb=ctx["inb"], tab_open=ctx["tab_open"], pol=pol)
        missed = float(outs["parcels_left_behind"].sum())
        held = outs["held_min"].to_numpy(dtype=float)
        late_min = float(held[held > 1e-6].sum())
        over = float(stg["over"][stg["placed"]].sum()) if stg is not None else 0.0
        cost = missed + dsp.LAMBDA * late_min + over
        r = {"label": label, "res": (Pc, S, L, outs, stg, runs, A, npass, conv), "alt": alt, "pol": pol, "st": st, "cost": cost,
             "missed": int(missed), "late": int((held > 1e-6).sum()), "late_min": round(late_min, 1), "overflow": int(over)}
        self.rounds.append(r)
        if not self.quiet:
            print(f"    cost {cost:,.0f} = missed {int(missed):,} + {dsp.LAMBDA:g} x late {late_min:,.0f} min + overflow {int(over):,}")
        return r

    # ------------------------------------------------------------------ the rounds
    def run_rounds(self, ctx: dict):
        hc = ctx["hc"]; win0 = ctx["win"].copy()
        self.ctx = ctx
        self.closures = getattr(ctx["bcfg"], "out_closures", []) or []
        self.keys, self.keys_tbl = IA.baseline_keys(ctx["inb"], ctx["log"])         # HUB_140K_AG: the yard order is the BASELINE's (Prio, inbound_prio.py; FCFS with --inbound-rule fcfs),
                                                                                       # the same as the conventional run: Prio is a baseline rule, not an agent decision (was IA.prio_keys)
        win0["U_plan_min"] = win0["U_min"]
        cap = win0["L_min"].to_numpy(dtype=float)                                     # D3: the +30 cap is variable: U = min(L, next dock - 10)
        Umax = DA.u_limit(win0, cap)
        st0 = {"win": win0.assign(U_min=Umax), "cap": cap, "help_win": {}, "r_ld_k": None, "rec": {}}
        best = self._run(ctx, st0, "live decisions (Prio, crew help, alternates, stage release, same-day missed parcels)")
        best["accepted"] = True
        steps = [("d2d1d4", "plan: door swaps (IDR2 -> D2), early docks (SDR3 -> D1), loader help (D4)"),
                 ("d3", "plan: hold rule at the freeze (LDR7 -> D3)"),
                 ("d1d4", "plan: early docks and loader help refreshed")][: max(0, self.max_rounds)]
        for kind, label in steps:
            st = self._next_state(best, kind)
            if st is None:
                continue
            r = self._run(ctx, st, label)
            r["accepted"] = r["cost"] <= best["cost"] - dsp.CHANGE_MARGIN
            if not self.quiet:
                print("    " + ("kept" if r["accepted"] else f"not kept (saves {best['cost'] - r['cost']:,.0f} < {dsp.CHANGE_MARGIN:g} cost units)"))
            if r["accepted"]:
                best = r
        self.best = best
        Pc, S, L, outs, stg, runs, A, npass, conv = best["res"]
        return Pc, S, L, outs, stg, runs, A, npass, conv, best["st"]["win"], best["alt"]

    def _next_state(self, best: dict, kind: str):
        ctx = self.ctx; hc = ctx["hc"]
        Pc, S, L, outs, stg, runs, A, npass, conv = best["res"]
        st_b = best["st"]; win = st_b["win"].copy(); cap = st_b["cap"].copy()
        rec = {k: v for k, v in st_b["rec"].items()}
        if kind == "d2d1d4":
            bay, rec["IDR2"] = DA.d2_swaps(win, Pc, S, ctx["n_in"], cap, self.closures)
            win["bay"] = bay; win["door"] = bay
        if kind == "d3":
            Ueff, rec["LDR7h"] = DA.d3_hold(win, Pc, S, L, win["U_min"].to_numpy(dtype=float), hc.close_min)
            cap = np.minimum(cap, Ueff)
        if kind in ("d2d1d4", "d1d4"):
            dock, rec["SDR3"] = DA.d1_docks(win, Pc, S, outs, self.closures)
            win["dock_min"] = dock
        win["U_min"] = DA.u_limit(win, cap)
        hw, rk, rec["D4"] = DA.d4_helpers(win, outs, win["U_min"].to_numpy(dtype=float), keep=st_b["rec"].get("D4"))
        return {"win": win, "cap": cap, "help_win": hw, "r_ld_k": rk, "rec": rec}

    # ------------------------------------------------------------------ after the run (hub.run_hub)
    def inbound_log(self, log: pd.DataFrame, inb: dict, bcfg) -> pd.DataFrame:
        self.crew_in = IA.crew_moves_from_events(self.best["pol"]["ev"], bcfg)
        self.log_ag = IA.inbound_log(log, inb, bcfg, self.keys_tbl, self.crew_in)
        Pc, S = self.best["res"][0], self.best["res"][1]
        real = np.asarray(Pc["trailer"]) < len(log)
        self.log_ag.attrs["emit"] = np.asarray(S["emit"], dtype=float)[real]                # exact release times: the hourly table of bay_assignment.xlsx
        self.log_ag.attrs["emit_bay"] = np.asarray(inb["bay"], dtype=int)[np.asarray(Pc["trailer"])[real]]
        return self.log_ag

    def prio_check(self, log: pd.DataFrame) -> bool:
        ok, bad = IA.prio_order_ok(self.keys, log["arrival_min"].to_numpy(dtype=float), log["released_from_yard_min"].to_numpy(dtype=float))
        self.prio_bad = bad
        return ok

    def agent_checks(self, win, outs, P, S, L) -> list:
        from sorting import out_of_order
        out = []
        dock = win["dock_min"].to_numpy(dtype=float); dep = outs["depart_min"].to_numpy(dtype=float); Pm = win["P_min"].to_numpy(dtype=float)
        U = win["U_min"].to_numpy(dtype=float); Lm = win["L_min"].to_numpy(dtype=float)
        plan = win["dock_plan_min"].to_numpy(dtype=float) if "dock_plan_min" in win else dock
        seq = DA.door_sequences(win)
        ok1 = all(dock[n] >= max(dep[a], Pm[a]) + DA.CHANGEOVER - 1e-6 for ix in seq.values() for a, n in zip(ix[:-1], ix[1:]))
        ok1 = ok1 and bool((dock <= np.maximum(plan, win["dock_min"].to_numpy(dtype=float)) + 1e-9).all())
        out.append(["D1: a trailer docks only after the trailer before it at its door has left (never before that one's P) + 10 min", ok1])
        ok3 = all(U[a] <= dock[n] - DA.CHANGEOVER + 1e-6 for ix in seq.values() for a, n in zip(ix[:-1], ix[1:])) and bool((U <= np.maximum(Lm, win["U_plan_min"].to_numpy(dtype=float)) + 1e-6).all())
        out.append(["D3: every hold limit U <= min(L, next dock at the door - 10); a trailer that leaves before P is full (1,200)", ok3 and bool(((dep >= Pm - 1e-6) | outs["full_trailer"].to_numpy()).all())])
        bad = out_of_order(P, S, L)
        rel = S["ag"]["relsd"] if "ag" in S else None
        ok6 = True
        if len(bad):
            ok6 = rel is not None and bool(rel[P["out_truck"][bad], S["stage"][bad]].all())
        self.n_out_of_order = int(len(bad))
        out.append(["LIFO: on every trailer the last stop is loaded first; the only exceptions are stages Dispatch released (D6), %d parcels" % len(bad), ok6])
        hw = self.best["st"]["help_win"]; bay = win["bay"].to_numpy(dtype=int)
        okh = True
        for a, e, kk, h, b in self.best["st"]["rec"].get("D4", []):
            if (h - 1) // DA.DPA != (b - 1) // DA.DPA:                                  # HUB_140K_AG (was // 3)
                okh = False
            for ix in [seq.get(h, [])]:
                for k2 in ix:
                    if dock[k2] < e and dep[k2] > a and not (dep[k2] <= a + 1e-6):
                        okh = False
        bpa = int(self.ctx["bcfg"].bays_per_arm)
        ok_in = all(fb // bpa == tb_ // bpa for _, _, fb, tb_ in self.crew_in)                # HUB_140K_AG (was // 2)
        out.append(["I3 / D4: crews and loaders only help on their own arm, and a loader helps only while its own door is empty", okh and ok_in])
        return out

    def check_texts(self) -> dict:
        return {}

    def write_outputs(self, out: Path, d: dict) -> dict:
        """agents.json (for the agent communication page) + the payload for the hub dashboard's agent layer."""
        bus, summary = MS.build(self, d)
        self.bus = bus; self.summary = summary
        items = bus.sorted()
        data = {"case": self.case, "text": (d.get("scenario") or {}).get("text", ""), "summary": summary, "items": items,
                "rounds": [{"label": r["label"], "cost": round(r["cost"], 1), "missed": r["missed"], "late": r["late"], "late_min": r["late_min"],
                            "overflow": r["overflow"], "kept": bool(r.get("accepted"))} for r in self.rounds]}
        (Path(out) / "agents.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        (Path(out) / "agents.js").write_text("window.AGENTS=window.AGENTS||{};window.AGENTS[" + json.dumps(self.case) + "]=" + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
        return MS.dashboard_layer(self, d, items, summary)

    def add_excel(self, xlsx: Path):
        """Sheets Agent_Log, Agent_Requests, Agent_Rounds in hub_results.xlsx."""
        import openpyxl  # noqa: F401
        items = self.bus.sorted()
        df = pd.DataFrame(items, columns=["t_min", "code", "kind", "ref", "text", "request_no"])
        df.insert(1, "time", df["t_min"].map(DA._clk))
        kinds = {"M": "message", "R": "request", "A": "accepted", "X": "declined", "D": "decision"}
        df["kind"] = df["kind"].map(kinds)
        rr = pd.DataFrame([{"round": i, "what": r["label"], "cost": round(r["cost"], 1), "missed": r["missed"], "late trailers": r["late"],
                            "late min": r["late_min"], "overflow": r["overflow"], "kept": bool(r.get("accepted"))} for i, r in enumerate(self.rounds)])
        with pd.ExcelWriter(xlsx, engine="openpyxl", mode="a", if_sheet_exists="replace") as w:
            df.to_excel(w, sheet_name="Agent_Log", index=False)
            pd.DataFrame(self.summary["requests_table"]).to_excel(w, sheet_name="Agent_Requests", index=False)
            pd.DataFrame(self.summary["decisions_table"]).to_excel(w, sheet_name="Agent_Decisions", index=False)
            rr.to_excel(w, sheet_name="Agent_Rounds", index=False)
