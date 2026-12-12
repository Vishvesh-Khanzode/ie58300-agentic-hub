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
    def __init__(self, case: str = "BASE", rounds: int = 3, quiet: bool = False, settings: dict | None = None):
        self.settings = settings                                                     # LIVE_BUILD: settings.py (preset + switches); None = the earlier replay version
        self.live = settings is not None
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
        pol = self._pol_live(st, alt) if self.live else self._pol(st)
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

    # ------------------------------------------------------------------ LIVE_BUILD: one live play (no replay rounds)
    def _pol_live(self, st: dict, alt) -> dict:
        hc = self.ctx["hc"]; sw = self.settings["switches"]; w = self.settings["weights"]
        cap = int(hc.loop_capacity)
        crews = None
        if sw["I3_crews"]:                                                             # SIR1 off: the loop never asks the helper crews to go back
            crews = dict(IA.CREW, soft=int(round(IA.SOFT_SHARE * cap)) if sw["SIR1"] else 10 ** 9, resume=int(round(IA.RESUME_SHARE * cap)) if sw["SIR1"] else 0)
        win = st["win"]
        return {"prio": self.keys, "crews": crews, "stage_release": bool(sw["D6_move_on"]), "release_idle_min": float(w["move_on_idle_min"]),
                "slr8": bool(sw["SLR8"]), "dsr4": bool(sw["DSR4"]), "agentic_load": True, "help_factor": float(w["help_factor"]), "help_win": {}, "r_ld_k": None,
                "assign_missed": DA.make_assign_missed(st.setdefault("d5_rows", []), hc) if sw["D5_same_day"] else None, "d5_booked": bool(sw["D5_same_day"]),
                "ev": [], "live": True, "switches": sw, "weights": w, "out_closures": self.closures, "truck_ids": win["truck_id"].astype(str).tolist(), "altinfo": alt}

    def run_live(self, ctx: dict):
        self.ctx = ctx
        self.closures = getattr(ctx["bcfg"], "out_closures", []) or []
        self.keys, self.keys_tbl = IA.baseline_keys(ctx["inb"], ctx["log"])
        sw = self.settings["switches"]
        win0 = ctx["win"].copy()
        win0["U_plan_min"] = win0["U_min"]
        cap = win0["L_min"].to_numpy(dtype=float)
        if sw["U_no_cap"]:                                                             # U = min(L, next dock - 10): no P + 30 cap
            win0["U_min"] = DA.u_limit(win0, cap)
        st0 = {"win": win0, "cap": cap, "help_win": {}, "r_ld_k": None, "rec": {}}
        best = self._run(ctx, st0, "one live play: reports, requests and decisions as they happen (no replay)")
        best["accepted"] = True
        self.best = best
        Pc, S, L, outs, stg, runs, A, npass, conv = best["res"]
        lv = S["live"]
        winL = win0.copy()
        winL["dock_sched_min"] = lv["dock0"]                                            # the scheduled docks (the plan, after any bay closure): the box works to these
        winL["U_min"] = lv["U"]; winL["dock_min"] = lv["dock"]                        # the door table as the play left it
        return Pc, S, L, outs, stg, runs, A, npass, conv, winL, best["alt"]

    # ------------------------------------------------------------------ the rounds
    def run_rounds(self, ctx: dict):
        if self.live:
            return self.run_live(ctx)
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

    def live_checks(self, win, outs, P, S, L) -> list:
        """LIVE_BUILD: the checks of the final design (one trailer per door, late only with a reason, helpers from empty doors, loading order, every request answered)."""
        from sorting import out_of_order
        lv = S["live"]; out = []
        dock = lv["dock"]; dep = lv["dep"]; Pm = win["P_min"].to_numpy(dtype=float); U0 = lv["U0"]; Uf = lv["U"]
        seq = DA.door_sequences(win.assign(dock_min=lv["dock0"]))
        ok1 = all(dock[n] >= dep[a] + DA.CHANGEOVER - 1e-6 for ix in seq.values() for a, n in zip(ix[:-1], ix[1:]))
        out.append(["One trailer per door: every trailer docks at least 10 min after the trailer before it at its door has left", ok1])
        dl = pd.DataFrame(lv["dlog"], columns=["t", "agent", "code", "subject", "choice", "numbers"])
        ids = win["truck_id"].astype(str).to_numpy()
        held = set(dl.loc[(dl["code"] == "D3") & dl["choice"].str.startswith("hold"), "subject"])
        late = dep > U0 + 1e-6
        ok2 = all(ids[k] in held for k in np.flatnonzero(late))
        early = dep < Pm - 1e-6
        why = np.asarray(lv["why"])
        ok3 = all(why[k] in ("full", "released by D1 (hand-over)") for k in np.flatnonzero(early))
        out.append([f"Late only with a reason: {int(late.sum())} trailers left after their limit U, each with a D3 hold in the log", ok2])
        out.append([f"Early only if full or handed over by D1: {int(early.sum())} trailers left before P", ok3])
        ok4 = bool((dep <= Uf + 1e-6).all())
        out.append(["No trailer leaves after its limit in force (U, or the limit D3 set)", ok4])
        bay = win["bay"].to_numpy(dtype=int) - 1
        okh = True
        for k, a, e, h in lv["help"]:
            if h // DA.DPA != bay[k] // DA.DPA or h == bay[k]:
                okh = False
            for k2 in seq.get(h + 1, []):
                if dock[k2] < e + DA.WALK - 1e-6 and dep[k2] > a - DA.WALK + 1e-6:
                    okh = False
        out.append([f"Helpers only from an empty door of the same arm, back 3 min before its next dock ({len(lv['help'])} help windows)", okh])
        bad = out_of_order(P, S, L)
        rel = S["ag"]["relsd"] if "ag" in S else None
        ok6 = True
        if len(bad):
            ok6 = rel is not None and bool(rel[P["out_truck"][bad], S["stage"][bad]].all())
        self.n_out_of_order = int(len(bad))
        out.append(["Loading order: last stop first on every trailer; the only exceptions are stations D6 passed, %d parcels" % len(bad), ok6])
        rl = lv["rlog"]
        ok7 = all(len(r) >= 10 and r[6] in ("yes", "partly", "no") for r in rl)
        out.append([f"Every request answered once with yes, partly or no ({len(rl)} requests in the play)", ok7])
        bpa = int(self.ctx["bcfg"].bays_per_arm)
        ok_in = all(fb // bpa == tb_ // bpa for _, _, fb, tb_ in self.crew_in)
        out.append(["I3: crews help only on their own arm", ok_in])
        return out

    def agent_checks(self, win, outs, P, S, L) -> list:
        if self.live:
            return self.live_checks(win, outs, P, S, L)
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
        if self.live:                                                                 # LIVE_BUILD: the live log, as the play wrote it
            self.write_live_logs(out, d)
        items = bus.sorted()
        data = {"case": self.case, "text": (d.get("scenario") or {}).get("text", ""), "summary": summary, "items": items,
                "rounds": [{"label": r["label"], "cost": round(r["cost"], 1), "missed": r["missed"], "late": r["late"], "late_min": r["late_min"],
                            "overflow": r["overflow"], "kept": bool(r.get("accepted"))} for r in self.rounds]}
        (Path(out) / "agents.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        (Path(out) / "agents.js").write_text("window.AGENTS=window.AGENTS||{};window.AGENTS[" + json.dumps(self.case) + "]=" + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
        return MS.dashboard_layer(self, d, items, summary)

    def write_live_logs(self, out: Path, d: dict):
        lv = d["S"]["live"]; win = d["win"]
        dl = pd.DataFrame(lv["dlog"], columns=["time_min", "agent", "decision", "subject", "choice", "numbers"])
        dl.insert(1, "time", dl["time_min"].map(DA._clk))
        rows = [r[:9] + [r[9] if len(r) > 9 else np.nan] for r in lv["rlog"]]
        rq = pd.DataFrame(rows, columns=["time_min", "request", "from", "to", "subject", "asks", "answer", "reason", "numbers", "answered_min"])
        ids = win["truck_id"].astype(str).to_numpy()
        types = list(d["cfg"].types)
        extra = []                                                                    # D5 bookings of missed parcels (between the passes, at the time of the miss)
        for t, k0, kk, n, ty in self.best["st"].get("d5_rows", []):
            extra.append([t, "LDR7_take", "Load", "Dispatch", ids[k0], f"take {n} missed {types[ty]} parcels", "yes", f"on {ids[kk]}", f"{n} parcels", t])
        for e in self.best["pol"].get("ev", []):                                      # SIR1 (Sorting -> Inbound) and SLR8 (Sorting -> Load), as the play recorded them
            if e[0] == "SIR1":
                _, t, occ, nh = e
                extra.append([t, "SIR1", "Sorting", "Inbound", "loop", f"loop at {occ} parcels: slow or pause unloading", "yes" if nh else "no",
                              (f"{nh} helper crew{'s' if nh > 1 else ''} back to {'their' if nh > 1 else 'its'} own bay" if nh else "no helper crew active, nothing to slow; the arm-buffer pause still applies"), f"loop {occ}", t])
        sl = {}
        for e in self.best["pol"].get("ev", []):
            if e[0] == "SLR8":
                _, t, k, ty, kk = e
                r = sl.setdefault((k, ty, int(t)), {"t": t, "ok": {}, "no": 0})          # one row per trailer, destination and minute
                if kk >= 0:
                    r["ok"][kk] = r["ok"].get(kk, 0) + 1
                else:
                    r["no"] += 1
        for (k, ty, _m), r in sl.items():
            n = sum(r["ok"].values())
            ans = "yes" if n and not r["no"] else ("partly" if n else "no")
            extra.append([r["t"], "SLR8", "Sorting", "Load", ids[k], f"{types[ty]} parcels of {ids[k]}: no backup in their freight group", ans,
                          (f"{n} parcels to " + ", ".join(ids[x] for x in list(r["ok"])[:3]) if n else "no other trip stops there on time with room") + (f"; {r['no']} found none" if n and r["no"] else ""),
                          f"{n + r['no']} parcels", r["t"]])
        stg = d.get("stg")
        if stg is not None and (stg["target"] < 0).any():
            nt = stg["target"] < 0
            g = pd.DataFrame({"t": stg["t_miss"][nt], "k": stg["k0"][nt], "ty": stg["typ"][nt]}).groupby(["t", "k", "ty"]).size()
            for (t, k, ty), n in g.items():
                extra.append([t, "LDR7_take", "Load", "Dispatch", ids[k], f"take {n} missed {types[ty]} parcels", "no", "no trip with room stops there before the end of the run", f"{n} parcels", t])
        if extra:
            rq = pd.concat([rq, pd.DataFrame(extra, columns=rq.columns)], ignore_index=True).sort_values("time_min", kind="stable")
        rq.insert(1, "time", rq["time_min"].map(DA._clk))
        dl.to_csv(Path(out) / "decisions_log.csv", index=False)
        rq.to_csv(Path(out) / "requests_log.csv", index=False)
        self.live_tables = (dl, rq)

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
