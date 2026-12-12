"""
messages.py  -  what the agents said to each other in the final run, and what they decided
=========================================================================================
Built from the final run (parcels, trailers, bays, the events the sockets recorded) and the plan decisions in force.
  Messages  sent on a schedule (every 2-h period, shift or day) or when something happens (a late trailer, a full floor, a dock, a departure).
  Requests  sent when the sender needs a decision another agent owns; the answer (accepted / declined) is logged with the same number.
  Decisions taken by an agent on its own.
Times are minutes from 06:00 on day 1.
"""
from __future__ import annotations

import base64

import numpy as np
import pandas as pd

import dispatch as dsp
from agents import dispatch_agent as DA
from agents import inbound_agent as IA
from agents.bus import Bus
from agents.ids import AGENTS, DEC, MSG, REQ

PERIOD, SHIFT, DAY = 120.0, 480.0, 1440.0
ANSWERED_BY = {"SIR1": "I3", "IDR2": "D2", "SDR3": "D1", "DSR4": "S1", "DIR5": "I3", "LIR6": "I3", "LDR7h": "D3", "LDR7t": "D5", "SLR8": "L1"}


def clk(m: float) -> str:
    """'d2 14:35' (day of the 06:00-06:00 run day, clock time)."""
    mt = int(np.floor(float(m) + 1e-6))
    r = mt % 1440 + 360
    return "d%d %02d:%02d" % (mt // 1440 + 1, (r // 60) % 24, r % 60)


def hm(m: float) -> str:
    mt = int(np.floor(float(m) + 1e-6))
    r = mt % 1440 + 360
    return "%02d:%02d" % ((r // 60) % 24, r % 60)


def build(pol, d: dict):
    bus = Bus()
    P, S, L, outs, win, log, stg, cfg, hc, bcfg, n_in = (d[k] for k in ("P", "S", "L", "outs", "win", "log", "stg", "cfg", "hc", "bcfg", "n_in"))
    types = list(cfg.types)
    ntr = len(win)
    ids_o = win["truck_id"].astype(str).to_numpy(); ids_i = log["truck_id"].astype(str).to_numpy()
    dock = win["dock_min"].to_numpy(dtype=float); Pm = win["P_min"].to_numpy(dtype=float); U = win["U_min"].to_numpy(dtype=float)
    plan_dock = win["dock_plan_min"].to_numpy(dtype=float) if "dock_plan_min" in win else dock
    bay = win["bay"].to_numpy(dtype=int); dep = outs["depart_min"].to_numpy(dtype=float)
    H = float(max(dep.max(), log["end_min"].max()))
    nper = int(np.ceil(H / PERIOD))
    arr = log["arrival_min"].to_numpy(dtype=float); st_i = log["start_min"].to_numpy(dtype=float); en_i = log["end_min"].to_numpy(dtype=float)
    sel = log["released_from_yard_min"].to_numpy(dtype=float) if "released_from_yard_min" in log else st_i
    load_i = log["parcels_on_truck"].to_numpy(dtype=int)
    tcols = [f"type_{t}" for t in types]
    mix_i = log[tcols].to_numpy(dtype=float) if all(c in log for c in tcols) else np.zeros((len(log), len(types)))
    rec = pol.best["st"]["rec"]; ev = pol.best["pol"]["ev"]
    k_fin = np.asarray(S["k"]); kplan = np.asarray(P["k_plan"]) if "k_plan" in P else k_fin
    real = np.asarray(P["trailer"]) < n_in
    tr = np.asarray(P["trailer"])
    lim = U - hc.close_min
    cnt = {"msg": {}, "req": {}, "dec": {}}

    def M(t, code, ref, text):
        bus.msg(t, code, ref, text)

    # ------------------------------------------------------------- every period (2 h), shift (8 h), day
    occ_t = np.concatenate([S["entry"], S["t_exit"]]); occ_d = np.concatenate([np.ones(len(S["entry"])), -np.ones(len(S["t_exit"]))])
    o = np.lexsort((occ_d, occ_t)); occ_t = occ_t[o]; occ_c = np.cumsum(occ_d[o])
    cyc = S["t_bay"] - S["t_a"]; extra = np.asarray(S["passes"]) > 0; moved = np.asarray(S["moves"]) > 0
    tbay = np.asarray(S["t_bay"], dtype=float)
    pidx = np.clip((tbay // PERIOD).astype(int), 0, nper - 1)
    for p in range(nper):
        t0, t1 = p * PERIOD, (p + 1) * PERIOD
        m = (arr >= t0) & (arr < t1)
        if m.any():
            n = int(load_i[m].sum()); mix = mix_i[m].sum(0); sh = mix / max(mix.sum(), 1)
            mtxt = " · ".join(f"{t} {100 * x:.0f}%" for t, x in zip(types, sh))
            M(t0, "ISM1", "", f"{n:,} parcels on {int(m.sum())} trailers arrive {hm(t0)}–{hm(t1)}")
            M(t0, "ILM4", "", f"parcel mix {hm(t0)}–{hm(t1)}: {mtxt}")
            M(t0, "IDM7", "", f"parcel mix {hm(t0)}–{hm(t1)}: {mtxt}")
            M(t0, "LSM5", "", f"parcel mix by destination {hm(t0)}–{hm(t1)}: {mtxt}")
        busy = int(((st_i <= t0) & (en_i > t0)).sum()); yard = int(((arr <= t0) & (st_i > t0)).sum())
        M(t0, "IDM5", "", f"inbound bays at {hm(t0)}: {busy} busy, {bcfg.n_bays - busy} free; {yard} trailer{'s' if yard != 1 else ''} in the yard")
        indoor = int(((dock <= t0) & (dep > t0)).sum())
        nd = len(dsp.ARM)                                                            # HUB_140K_AG: 22 doors (was 6 written into the text)
        M(t0, "DIM2", "", f"outbound doors at {hm(t0)}: {indoor} in use, {nd - indoor} free")
        M(t0, "DLM7", "", f"outbound doors at {hm(t0)}: {indoor} in use, {nd - indoor} free")
        ms = (st_i >= t0) & (st_i < t1)
        if ms.any():
            w = st_i[ms] - arr[ms]
            M(t1, "IDM8", "", f"yard hold {hm(t0)}–{hm(t1)}: mean {w.mean():.1f} min, longest {w.max():.0f} min ({int(ms.sum())} trailers started)")
        mb = pidx == p
        if mb.any():
            M(t1, "SDM5", "", f"cycle time {hm(t0)}–{hm(t1)}: mean {cyc[mb].mean():.1f} min inbound arm → bay; {100 * extra[mb].mean():.0f}% rode extra laps")
            n_alt = int((moved & mb).sum()); n_rec = int((extra & ~moved & mb).sum())
            if n_alt:
                bus.decision(t1, "S1", "", f"{n_alt:,} parcels sent to an alternate trip {hm(t0)}–{hm(t1)}")
            if n_rec:
                bus.decision(t1, "S2", "", f"{n_rec:,} parcels recirculated (floor full or waiting for their stage) {hm(t0)}–{hm(t1)}")
        a = np.searchsorted(occ_t, t0); b = np.searchsorted(occ_t, t1)
        peak = int(occ_c[a:b].max()) if b > a else (int(occ_c[a - 1]) if a > 0 else 0)
        M(t1, "SIM1", "", f"loop peak {hm(t0)}–{hm(t1)}: {peak} of {hc.loop_capacity} parcels")
    for s in range(int(np.ceil(H / SHIFT))):
        t0 = s * SHIFT; m = (Pm >= t0) & (Pm < t0 + SHIFT)
        if m.any():
            M(t0, "DIM1", "", f"shift {s % 3 + 1} day {s // 3 + 1}: {int(m.sum())} departures, first {hm(Pm[m].min())}, last {hm(Pm[m].max())}")
    pday = (Pm // DAY).astype(int)
    for dd in range(int(pday.max()) + 1):
        m = pday == dd; t0 = dd * DAY
        if not m.any():
            continue
        M(t0, "LDM7", "", f"day {dd + 1}: {int(m.sum())} trailers, {int(win['planned_load'][m].sum()):,} parcels planned")
        M(t0, "LDM8", "", f"day {dd + 1}: {win['route'][m].nunique()} routes, {win['trip_id'][m].nunique()} trips")
        M(t0, "LDM9", "", f"day {dd + 1}: due times of the freight groups; last parcel by P − 45, latest departure L per trip")
        M(t0, "LSM3", "", f"day {dd + 1}: primary trip + up to 3 alternates for every freight group (S1 picks at the junction)")
        bus.decision(t0, "L4", "", f"day {dd + 1}: planning buffer kept: planned load + staged ≤ {hc.stage_room:,} of {dsp.TRAILER_CAPACITY:,} per trailer")

    # ------------------------------------------------------------- inbound trailers
    need_i = pol.keys_tbl["needed_by_avg_min"].to_numpy(dtype=float)
    late_i = log["late_min"].fillna(0.0).to_numpy(dtype=float) if "late_min" in log else np.zeros(len(log))
    ko = pd.DataFrame({"i": tr[real], "k": kplan[real]})
    feeds = ko.groupby("i")["k"].agg(lambda x: np.unique(x).tolist()).to_dict()
    nb_k = (U - hc.close_min)
    help_min = log["crew_help_min"].to_numpy(dtype=float) if "crew_help_min" in log else np.zeros(len(log))
    keys = pol.keys
    # parcels that missed their bay (arrived after U - 15): the outbound trailers at risk and the inbound trailers that fed them
    lim_p = lim[k_fin]
    miss_bay = real & (np.asarray(S["t_floor"]) > lim_p)
    risk_by_i = pd.Series(k_fin[miss_bay]).groupby(tr[miss_bay]).agg(lambda x: pd.Series(x).mode().iloc[0]).to_dict() if miss_bay.any() else {}
    nmiss_i = np.bincount(tr[miss_bay], minlength=n_in)
    for i in range(n_in):
        ks = feeds.get(i, [])
        tight = float(np.min(nb_k[ks])) if ks else np.inf
        slack = tight - (arr[i] + load_i[i] / bcfg.unload_rate_U)
        M(arr[i], "LIM1", ids_i[i], f"{ids_i[i]}: {load_i[i]} parcels for {len(ks)} outbound trailers; tightest needed by {hm(tight)} (slack {slack:.0f} min)")
        if late_i[i] > 1e-6:
            tn = max(0.0, arr[i] - late_i[i] - 60.0)
            txt = f"{ids_i[i]} late by {late_i[i]:.0f} min, ETA {clk(arr[i])}; its parcels feed {len(ks)} outbound trailers"
            M(tn, "ILM3", ids_i[i], txt); M(tn, "IDM6", ids_i[i], txt)
        M(st_i[i], "IDM9", ids_i[i], f"{ids_i[i]} unloads at bay B{int(log['bay_index'].iloc[i]) + 1} (arm {int(log['bay_index'].iloc[i]) // bcfg.bays_per_arm + 1}) after {st_i[i] - arr[i]:.0f} min in the yard")
        ahead = int(((arr < arr[i] - 1e-9) & (sel > sel[i] + 1e-9)).sum())
        if False and ahead:                                                           # HUB_140K_AG: Prio is the baseline rule (same order as conventional), not an agent decision
            bus.decision(sel[i], "I1", ids_i[i], f"{ids_i[i]} released ahead of {ahead} earlier arrival{'s' if ahead > 1 else ''} (baseline Prio: needed by {hm(need_i[i])})")
        waited = st_i[i] > arr[i] + 1e-6
        rank = sum(1 for j in range(n_in) if j != i and arr[j] <= arr[i] + 1e-9 and sel[j] > arr[i] + 1e-9 and keys[j] < keys[i])
        asks = []
        if slack < 30 and waited:                                                     # Load: the trip is near its cut-off
            asks.append(("LIR6", arr[i], f"its trip needs parcels by {hm(tight)} (slack {slack:.0f} min)"))
        if i in risk_by_i:                                                            # Dispatch: it feeds a trailer whose parcels miss the bay
            asks.append(("DIR5", arr[i] if waited else st_i[i], f"it feeds {ids_o[risk_by_i[i]]}; {int(nmiss_i[i])} of its parcels would miss that bay"))
        if getattr(pol, "live", False):                                               # LIVE_BUILD: DIR5 / LIR6 are dropped (the yard order is the fixed Prio rule)
            asks = []
        for code, t_ask, why in asks:
            rid = bus.request(t_ask, code, ids_i[i], f"start {ids_i[i]} sooner: {why}")
            arr_i = t_ask
            if help_min[i] > 0:
                bus.answer(arr_i, code, rid, True, ids_i[i], f"order stays Prio (baseline rule); a second crew helps it unload ({help_min[i]:.0f} min at 1.8 × U)")
            elif waited and rank == 0:
                bus.answer(arr_i, code, rid, True, ids_i[i], "already first in the Prio order: it starts on the next free bay")
            elif not waited:
                bus.answer(arr_i, code, rid, False, ids_i[i], "already unloading at U; no idle crew on its arm to help")
            else:
                bus.answer(arr_i, code, rid, False, ids_i[i], f"Prio (baseline rule): {rank} trailer{'s' if rank > 1 else ''} in the yard need their parcels earlier; no idle crew on its arm")
    for a, b, h, to in pol.crew_in:
        bus.decision(a, "I3", f"B{to + 1}", f"crew of bay B{h + 1} helps bay B{to + 1} {hm(a)}–{hm(b)} (unloading 1.8 × U)")
    for e in ev:
        if e[0] == "ISM2":
            _, t, b, rate, h, why = e
            M(t, "ISM2", f"B{b + 1}", f"bay B{b + 1} unloads at {rate:.0f} parcels/min ({why})")
        elif e[0] == "SIR1":
            _, t, occ, nh = e
            bus.decision(t, "S3", "", f"loop at its soft cap ({occ} of {hc.loop_capacity}): ask Inbound to slow down")
            rid = bus.request(t, "SIR1", "", f"loop at {occ} of {hc.loop_capacity}: slow or pause unloading")
            if nh:
                bus.answer(t, "SIR1", rid, True, "", f"{nh} helper crew{'s' if nh > 1 else ''} back to {'their' if nh > 1 else 'its'} own bay: unloading back to U")
            else:
                bus.answer(t, "SIR1", rid, False, "", f"no helper crew active, nothing to slow; the {hc.arm_buffer}-parcel arm-buffer pause (P2) still applies")
        elif e[0] == "SIM1":
            M(e[1], "SIM1", "", f"loop back to {e[2]} of {hc.loop_capacity}: crews may help again")
        elif e[0] == "SDM4":
            _, t, b, fl, kk = e
            M(t, "SDM4", f"door {b + 1}", f"floor of door {b + 1} at {fl} of {hc.bay_floor_capacity} parcels" + (f" ({ids_o[kk]})" if kk >= 0 else ""))
        elif e[0] == "DSM3":
            _, t, b, fl, kk = e
            M(t, "DSM3", f"door {b + 1}", f"floor of door {b + 1} full ({fl}): recirculate its parcels up to {hc.max_recirc} laps, then overflow floor")
    for arm, ws in ((S.get("inb") or {}).get("pauses", {}) or {}).items():
        for a, b in ws:
            M(a, "SIM2", f"arm {int(arm) + 1}", f"inbound arm {int(arm) + 1} buffer full ({hc.arm_buffer} parcels): unloading paused {b - a:.1f} min")

    # ------------------------------------------------------------- outbound trailers
    swapped = {int(r[1]): r for r in rec.get("IDR2", []) if r[2]}
    for r in rec.get("IDR2", []):
        swapped.setdefault(int(r[1]), None)
    early = {int(r[1]): r for r in rec.get("SDR3", []) if r[2]}
    route_txt = [" > ".join(reversed([s.strip() for s in str(x).split(">")])) for x in d.get("trk_routes", win["route"])]
    nsorted = np.bincount(k_fin, minlength=ntr)
    staged_in = outs["staged_in"].to_numpy(dtype=int) if "staged_in" in outs else np.zeros(ntr, dtype=int)
    for k in range(ntr):
        note = ""
        if k in early:
            note += f" · {plan_dock[k] - dock[k]:.0f} min early (SDR3)"
        if swapped.get(k):
            note += " · door moved (IDR2)"
        M(dock[k], "DSM4", ids_o[k], f"{ids_o[k]} docks at door {bay[k]} (arm {dsp.ARM.get(int(bay[k]), 0)}){note}")
        pl = int(win["planned_load"].iloc[k])
        M(dock[k], "DLM8", ids_o[k], f"{ids_o[k]}: spare room {max(0, hc.stage_room - pl - int(staged_in[k]))} (planned {pl:,} + staged {int(staged_in[k])} of {hc.stage_room:,})")
        M(dock[k], "LSM4", ids_o[k], f"{ids_o[k]}: sort for load order {route_txt[k] if k < len(route_txt) else ''} (last stop first)")
        nb = Pm[k] - 45.0
        got = int(((k_fin == k) & (tbay <= nb)).sum())
        M(nb, "SLM3", ids_o[k], f"{ids_o[k]}: {got:,} of {int(nsorted[k]):,} parcels sorted by {hm(nb)}; room {max(0, dsp.TRAILER_CAPACITY - int(nsorted[k]))}")
        M(Pm[k] - dsp.FREEZE, "DSM5", ids_o[k], f"{ids_o[k]}: departure P {hm(Pm[k])}, hold limit U {hm(U[k])}")
        ro = int(outs["rerouted_out"].iloc[k]) if "rerouted_out" in outs else 0
        mb = int(outs["left_behind_missed_the_bay"].iloc[k])
        if ro or mb:
            M(lim[k], "DSM9", ids_o[k], f"{ids_o[k]} closes for sorting at {hm(lim[k])} (U − 15): parcels still on the way go to their alternate")
        lb = int(outs["parcels_left_behind"].iloc[k])
        if lb:
            mtyp = np.bincount(np.asarray(P["type"])[(k_fin == k) & ((np.asarray(S["t_floor"]) > lim[k]) | (np.asarray(L["comp"]) > U[k] + 1e-9))], minlength=len(types))
            M(dep[k], "DLM6", ids_o[k], f"{ids_o[k]} left at {hm(dep[k])} without {lb} parcels (" + ", ".join(f"{types[j]} {int(x)}" for j, x in enumerate(mtyp) if x) + ")")
        if bool(outs["full_trailer"].iloc[k]) and dep[k] < Pm[k] - 1e-6 and not getattr(pol, "live", False):
            bus.decision(dep[k], "D3", ids_o[k], f"{ids_o[k]} is full ({dsp.TRAILER_CAPACITY:,}): leaves {Pm[k] - dep[k]:.0f} min before P")

    # ------------------------------------------------------------- plan requests in force (from the rounds)
    for t40, k, ok, new, why in rec.get("SDR3", []):
        rid = bus.request(t40, "SDR3", ids_o[k], f"{ids_o[k]}: 40% of its parcels sorted at {hm(t40)}, dock early (planned {hm(plan_dock[k])})")
        bus.answer(t40, "SDR3", rid, ok, ids_o[k], (f"docks at {hm(new)}, {plan_dock[k] - new:.0f} min early: {why}" if ok else f"keeps {hm(plan_dock[k])}: {why}"))
    for t, k, ok, nb, why, share in rec.get("IDR2", []):
        rid = bus.request(t, "IDR2", ids_o[k], f"{ids_o[k]}: {100 * share:.0f}% of its parcels come in on the far side; move it to the other arm")
        bus.answer(t, "IDR2", rid, ok, ids_o[k], why)
    for t, k, ok, h, g, v, n in rec.get("LDR7h", []):
        rid = bus.request(t, "LDR7", ids_o[k], f"hold {ids_o[k]}: {n} of its parcels are loaded after P")
        bus.answer(t, "LDR7", rid, ok, ids_o[k], (f"hold up to {h:.0f} min: {g} parcels for {dsp.LAMBDA * h:.0f} cost units" if ok else
                                                  f"leave at P: holding saves fewer than {dsp.LAMBDA:g} parcels per minute; the late parcels go to an alternate or the staging box"))
    for a, e, k, h, b in rec.get("D4", []):
        bus.decision(a, "D4", ids_o[k], f"loader of door {h} helps door {b} ({ids_o[k]}) {hm(a)}–{hm(e)}: 1.8 × 12 parcels/min")
    # missed parcels: Load asks, Dispatch gives a trip (D5), Load sets the pick order (L3 -> LSM6)
    rows = pol.best["st"].get("d5_rows", [])
    for t, k0, kk, n, ty in rows:
        rid = bus.request(t, "LDR7", ids_o[k0], f"take {n} missed {types[ty]} parcels of {ids_o[k0]}")
        bus.answer(t, "LDR7", rid, True, ids_o[kk], f"on {ids_o[kk]} (docks {clk(dock[kk])}, room left)")
        M(t, "LSM6", ids_o[kk], f"pick {n} {types[ty]} parcels from the box for {ids_o[kk]} when it docks ({hm(dock[kk])})")
    if stg is not None:
        nt = stg["target"] < 0
        if nt.any():
            g = pd.DataFrame({"t": stg["t_miss"][nt], "k": stg["k0"][nt], "ty": stg["typ"][nt]}).groupby(["t", "k", "ty"]).size()
            for (t, k, ty), n in g.items():
                rid = bus.request(t, "LDR7", ids_o[k], f"take {n} missed {types[ty]} parcels of {ids_o[k]}")
                bus.answer(t, "LDR7", rid, False, ids_o[k], "no trip with room stops there before the end of the run")
        pl = stg["placed"]
        if pl.any():
            g = pd.DataFrame({"t": stg["t_rel"][pl], "k": stg["target"][pl], "box": stg["box"][pl]}).groupby(["k", "box"])["t"].agg(["min", "size"])
            for (k, bx), r in g.iterrows():
                bus.decision(r["min"], "S4", ids_o[k], f"box {'W' if bx == 0 else 'E'} lets {int(r['size'])} parcels onto the loop for {ids_o[k]}")
    # stage releases (D6) and the stragglers (DSR4)
    if getattr(pol, "live", False):                                                   # LIVE_BUILD: they are in the live log (below)
        ev = [e for e in ev if e[0] not in ("D6", "STRAG")]
    strag = {}
    for e in ev:
        if e[0] == "STRAG":
            _, t, k, s, kk = e
            r = strag.setdefault((k, s), [0, 0]); r[0 if kk >= 0 else 1] += 1
    for e in ev:
        if e[0] == "D6":
            _, t, k, o_, n_s, m = e
            bus.decision(t, "D6", ids_o[k], f"{ids_o[k]}: loader idle {DA.RELEASE_IDLE:.0f} min, stage {o_ + 1} waits for {n_s} parcels: next stage opened ({m} parcels on the floor)")
            rid = bus.request(t, "DSR4", ids_o[k], f"{ids_o[k]}: send the {n_s} stragglers of stage {o_ + 1} to an alternate")
            na, nk = strag.get((k, o_), [0, 0])
            if na:
                bus.answer(t, "DSR4", rid, True, ids_o[k], f"{na} sent to an alternate" + (f", {nk} had none (loaded out of order)" if nk else ""))
            elif nk:
                bus.answer(t, "DSR4", rid, False, ids_o[k], f"no alternate could take them: {nk} loaded out of order")
            else:
                bus.answer(t, "DSR4", rid, True, ids_o[k], "no straggler reached the junction before U − 15")
    sl = {}
    for e in ev:
        if e[0] == "SLR8":
            _, t, k, ty, kk = e
            r = sl.setdefault((k, ty), {"t": t, "ok": {}, "no": 0})
            if kk >= 0:
                r["ok"][kk] = r["ok"].get(kk, 0) + 1
            else:
                r["no"] += 1
    for (k, ty), r in sl.items():
        rid = bus.request(r["t"], "SLR8", ids_o[k], f"{types[ty]} parcels of {ids_o[k]}: no feasible alternate in their freight group")
        if r["ok"]:
            n = sum(r["ok"].values())
            bus.answer(r["t"], "SLR8", rid, True, ids_o[k], f"{n} parcels to " + ", ".join(ids_o[x] for x in list(r["ok"])[:3]) + (" …" if len(r["ok"]) > 3 else "") + " (stops there, on time, room)")
        else:
            bus.answer(r["t"], "SLR8", rid, False, ids_o[k], "no other trip stops there on time with room")
    # road closures (route closure, R cases)
    for c in (getattr(bcfg, "road_closures", None) or []):
        try:
            M(max(0.0, float(c[1]) - 60.0), "LIM2", "", f"road {c[0]} closed {clk(c[1])}–{hm(c[2])}: trips cut, their parcels re-planned (procedure 5)")
        except Exception:
            pass

    if getattr(pol, "live", False):                                                   # LIVE_BUILD: requests, answers and decisions as the play wrote them
        lv = S["live"]
        for t, code, src, dst, subj, ask, ans, why, nums, *ta in lv["rlog"]:
            c = "LDR7" if code.startswith("LDR7") else code
            rid = bus.request(t, c, subj, ask)
            if ans:
                bus.answer(ta[0] if ta else t, c, rid, ans != "no", subj, (f"{ans}: " if ans == "partly" else "") + why + (f" ({nums})" if nums else ""))
        for t, agent, code, subj, choice, nums in lv["dlog"]:
            if code in DEC:
                bus.decision(t, code, subj, choice + (f" ({nums})" if nums else ""))
    summary = summarise(pol, bus, d)
    return bus, summary


def summarise(pol, bus: Bus, d: dict) -> dict:
    items = bus.items
    links = {}
    for t, code, kind, ref, text, rid in items:
        if kind == "D":
            continue
        src, dst = (MSG.get(code) or REQ.get(code))[:2]
        if kind in ("A", "X"):
            src, dst = dst, src
        k = src + dst
        r = links.setdefault(k, {"from": src, "to": dst, "messages": 0, "requests": 0, "answers": 0})
        r["messages" if kind == "M" else ("requests" if kind == "R" else "answers")] += 1
    req = []
    for code, (src, dst, txt) in REQ.items():
        sent = sum(1 for x in items if x[1] == code and x[2] == "R"); acc = sum(1 for x in items if x[1] == code and x[2] == "A"); dec = sum(1 for x in items if x[1] == code and x[2] == "X")
        req.append({"id": code, "from": AGENTS[src], "to": AGENTS[dst], "meaning": txt, "sent": sent, "accepted": acc, "declined": dec})
    msgc = {code: sum(1 for x in items if x[1] == code and x[2] == "M") for code in MSG}
    decc = {code: sum(1 for x in items if x[1] == code and x[2] == "D") for code in DEC}
    for code, by in (("SDR3", "D1"), ("IDR2", "D2"), ("DSR4", "S1"), ("SLR8", "L1")):
        decc[by] += sum(1 for x in items if x[1] == code and x[2] == "A")
    decc["D3"] += sum(1 for x in items if x[1] == "LDR7" and x[2] == "A" and x[4].startswith("hold"))
    decc["D5"] += sum(1 for x in items if x[1] == "LDR7" and x[2] == "A" and x[4].startswith("on "))
    decc["L3"] += msgc["LSM6"]
    P, S, L, outs, win, log, stg, hc = (d[k] for k in ("P", "S", "L", "outs", "win", "log", "stg", "hc"))
    dock = win["dock_min"].to_numpy(dtype=float); plan = win["dock_plan_min"].to_numpy(dtype=float) if "dock_plan_min" in win else dock
    early = plan - dock
    ag = S.get("ag", {})
    eff = {"I1": "not an agent decision: the yard order is the baseline's Prio (inbound_prio.py), the same as in the conventional run",
           "I2": "inactive: holding a bay for a trailer not yet arrived would break Prio (the baseline rule)",
           "I3": f"{len(pol.crew_in)} crew help periods, {sum(b - a for a, b, _, _ in pol.crew_in):,.0f} min at 1.8 × U",
           "S1": f"{int((np.asarray(S['moves']) > 0).sum()):,} parcels to alternates; {ag.get('dsr4_alt', 0)} were stragglers (DSR4)",
           "S2": "recirculate up to 2 laps when the floor is full (unchanged rule)",
           "S3": (f"soft cap {pol.best['pol']['crews']['soft']} of {hc.loop_capacity}: SIR1 sent {sum(1 for x in items if x[1] == 'SIR1' and x[2] == 'R')} times"
                  if pol.best["pol"].get("crews") else "off (no helper crews)"),
           "S4": f"{decc['S4']} box releases onto the loop for docked trailers",
           "L1": f"{ag.get('slr8', 0)} parcels given a trip outside their freight group (SLR8)",
           "L2": "inactive: routes and trips are fixed for the week (dispatch.py: out of scope)",
           "L3": f"{msgc['LSM6']} pick orders for missed parcels (earliest missed first)",
           "L4": f"room limit {hc.stage_room:,} of 1,200 per trailer kept for missed and re-routed parcels",
           "D1": f"{int((early > 1e-6).sum())} trailers docked early, mean {early[early > 1e-6].mean() if (early > 1e-6).any() else 0:.0f} min",
           "D2": f"{sum(1 for x in items if x[1] == 'IDR2' and x[2] == 'A')} door swaps",
           "D3": (f"{sum(1 for x in items if x[1] == 'LDR7' and x[2] == 'A' and x[4].startswith('hold'))} holds approved by the hold rule; "
                  f"{int(((outs['depart_min'] < outs['P_min'] - 1e-6) & outs['full_trailer']).sum())} full trailers left before P; "
                  f"{int((outs['depart_min'] > outs['P_min'] + dsp.HOLD_MAX + 1e-6).sum())} held past P + 30 (U = min(L, next dock − 10))"),
           "D4": f"{decc['D4']} loader help windows",
           "D5": f"{decc['D5']} batches of missed parcels on same-day trips",
           "D6": f"{ag.get('d6', 0)} stages released; {getattr(pol, 'n_out_of_order', 0):,} parcels loaded out of LIFO order"}
    dect = [{"id": c, "agent": AGENTS[a], "decision": txt, "taken": decc[c], "effect": eff.get(c, "")} for c, (a, txt) in DEC.items()]
    return {"links": list(links.values()), "requests_table": req, "messages": msgc, "decisions": decc, "decisions_table": dect,
            "n_items": len(items), "prio_violations": int(getattr(pol, "prio_bad", 0))}


def dashboard_layer(pol, d: dict, items: list, summary: dict) -> dict:
    """What the hub dashboard needs for its agent layer: the log (compact), crew moves, the exact replay times the agents changed."""
    codes = list(MSG) + list(REQ) + list(DEC)
    ci = {c: i for i, c in enumerate(codes)}
    S, L, win = d["S"], d["L"], d["win"]
    loader = [[round(a, 2), round(e, 2), int(h) - 1, int(b) - 1, int(k)] for a, e, k, h, b in pol.best["st"]["rec"].get("D4", [])]
    if getattr(pol, "live", False):                                                   # LIVE_BUILD: the helper windows of the play
        bay0 = win["bay"].to_numpy(dtype=int) - 1
        loader = [[round(a, 2), round(e, 2), int(h), int(bay0[k]), int(k)] for k, a, e, h in S["live"]["help"]]
    swaps = [str(win["truck_id"].iloc[int(r[1])]) for r in pol.best["st"]["rec"].get("IDR2", []) if r[2]]
    return {"codes": codes, "agents": AGENTS, "swaps": swaps,
            "meta": {c: list(v) for c, v in {**MSG, **REQ}.items()}, "dec": {c: list(v) for c, v in DEC.items()},
            "items": [[x[0], ci[x[1]], x[2], x[3], x[4], x[5]] for x in items],
            "crewIn": [[round(a, 2), round(b, 2), int(h), int(to)] for a, b, h, to in pol.crew_in], "crewOut": loader,
            "summary": {"links": summary["links"], "requests": summary["requests_table"]}}
