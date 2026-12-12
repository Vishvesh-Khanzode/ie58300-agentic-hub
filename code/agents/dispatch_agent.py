"""
dispatch_agent.py  -  DISPATCH agent: dock times (D1), doors (D2), holds (D3), loader help (D4), missed parcels (D5), LIFO release (D6)
=====================================================================================================================================
D1  Pull dock time (answers SDR3). Sorting asks when 40% of a trailer's parcels are sorted. Dispatch docks it as soon as its door is free:
    the trailer before it has left (never before that trailer's P) + 10 min changeover; never inside an outbound bay closure; never later
    than the plan. U of the trailer before it becomes min(its hold limit, new dock - 10), so it can never block the door.
D2  Arm-bay assignment (answers IDR2). Inbound asks when >= 65% of a trailer's parcels come in on the inbound arm that feeds the OTHER outbound
    arm by the short way round the loop. Dispatch swaps the doors of two trailers on opposite arms when both gain and no hold limit (U) shrinks.
D3  Hold trailer (answers LDR7 "hold"). Hold limit U = min(L, next dock at the door - 10): the +30 min cap is variable (owner's decision).
    At the freeze (P - 15) Dispatch holds h minutes, h in 0, 5, 10 ... up to U - P, maximising G(h) - LAMBDA x h, where G(h) = parcels that
    are loaded by P + h and not before P (dispatch.py Hold_Rule, LAMBDA = 2). A trailer with room left waits at least until P; a FULL trailer
    (1,200 loaded) leaves as soon as it is loaded, even before P (owner's decision; the professor's rule says every trailer waits for P).
D4  Loading speed. A loader whose door is empty (previous trailer gone at its U, next not docked yet) walks 3 min to a door of the SAME arm
    whose trailer is at risk and helps: 1.8 x 12 parcels/min during that window. Loaders never leave their arm and are never added.
D5  When to take missed parcels (answers LDR7 "take n"). A missed parcel goes on the earliest trip that stops at its destination, docks after the
    parcel is in the staging box, and has room (planned load + staged <= 1,140 = DLM8 truck buffer). Same day if possible (was: same shift next day).
D6  Ignore LIFO and move ahead. When the loader has stood idle for 5 min because its stage waits for late parcels, Dispatch opens the next stage
    (the parcels on the floor are loaded) and asks Sorting (DSR4) to send the stragglers of the passed stage to an alternate trip.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import dispatch as dsp

SDR3_SHARE = 0.40       # D1: Sorting asks to dock once 40% of the trailer's parcels are sorted (owner's decision)
SDR3_MIN_GAIN = 5.0     # D1: dock earlier only if it gains at least 5 min
IDR2_SHARE = 0.65       # D2: Inbound asks when >= 65% of the parcels come in on the far side
CHANGEOVER = 10.0       # minutes between two trailers at a door (dispatch.windows: next dock - 10)
DPA = sum(1 for v in dsp.ARM.values() if v == 1)   # HUB_140K_AG: doors per outbound arm, from dispatch.ARM (11 at 140k; was 3 written into the code)
WALK = 3.0              # D4: loader walks to the other door (ASSUMED)
HELP_FACTOR = 1.8       # D4: two loaders load at 1.8 x 12 (ASSUMED)
HELP_MIN = 10.0         # D4: shorter help windows are not worth the walk
RELEASE_IDLE = 5.0      # D6: minutes the loader stands idle before the next stage is opened


def door_sequences(win: pd.DataFrame) -> dict:
    bay = win["bay"].to_numpy(dtype=int); dock = win["dock_min"].to_numpy(dtype=float)
    seq = {}
    for b in np.unique(bay):
        ix = np.flatnonzero(bay == b)
        seq[int(b)] = ix[np.argsort(dock[ix], kind="stable")].tolist()
    return seq


def u_limit(win: pd.DataFrame, cap: np.ndarray) -> np.ndarray:
    """U = min(cap, next dock at the same door - 10), never below P."""
    U = np.asarray(cap, dtype=float).copy()
    dock = win["dock_min"].to_numpy(dtype=float); Pm = win["P_min"].to_numpy(dtype=float)
    for b, ix in door_sequences(win).items():
        for a, n in zip(ix[:-1], ix[1:]):
            U[a] = min(U[a], dock[n] - CHANGEOVER)
    return np.maximum(U, Pm)


def u_variable(win: pd.DataFrame) -> np.ndarray:
    """D3 hold limit with the variable cap: min(L, next planned dock - 10), never below the plan's U."""
    L = win["L_min"].to_numpy(dtype=float)
    return np.maximum(u_limit(win, L), win["U_min"].to_numpy(dtype=float))


def closed(bay0: int, a: float, b: float, closures) -> bool:
    return any(int(c[0]) == bay0 and c[1] < b and c[2] > a for c in (closures or []))


# ---------------------------------------------------------------- D1 (answers SDR3)
def d1_docks(win: pd.DataFrame, P: dict, S: dict, outs: pd.DataFrame, closures) -> tuple[np.ndarray, list]:
    """New dock times. Returns (dock, records) with one record per SDR3: (t_ask, k, ok, new_dock, why)."""
    dock_plan = win["dock_plan_min"].to_numpy(dtype=float) if "dock_plan_min" in win else win["dock_min"].to_numpy(dtype=float)
    dock_now = win["dock_min"].to_numpy(dtype=float)
    nod = win["no_dock"].to_numpy(dtype=bool) if "no_dock" in win else np.zeros(len(win), dtype=bool)
    Pm = win["P_min"].to_numpy(dtype=float)
    dep = outs["depart_min"].to_numpy(dtype=float)
    k = np.asarray(S["k"]); tb = np.asarray(S["t_bay"], dtype=float)
    o = np.lexsort((tb, k)); ks = k[o]; tbs = tb[o]
    starts = np.searchsorted(ks, np.arange(len(win))); ends = np.searchsorted(ks, np.arange(len(win)), side="right")
    new = dock_now.copy(); recs = []
    base = dock_plan.copy()
    wait_closure = dock_now > dock_plan + 1e-9                                      # docks moved by a bay closure stay where the procedure put them
    for b, ix in door_sequences(win).items():
        prev = None
        for kk in ix:
            n = ends[kk] - starts[kk]
            if n == 0 or nod[kk] or wait_closure[kk]:
                prev = kk; continue
            t40 = float(tbs[starts[kk] + max(0, int(np.ceil(SDR3_SHARE * n)) - 1)])
            if t40 >= base[kk] - SDR3_MIN_GAIN:
                prev = kk; continue                                                  # 40% sorted only near the planned dock: nothing to ask
            free = -np.inf if prev is None else max(dep[prev], Pm[prev]) + CHANGEOVER
            if prev is not None and new[prev] > new[kk] - 1e-9:
                free = max(free, new[prev] + CHANGEOVER)
            cand = max(t40, free)
            if cand > base[kk] - SDR3_MIN_GAIN:
                recs.append((t40, kk, False, base[kk], "door busy until %s" % (_clk(free) if np.isfinite(free) else "-")))
            elif closed(b - 1, cand, base[kk], closures):
                recs.append((t40, kk, False, base[kk], "door closed before the planned dock"))
            else:
                new[kk] = cand
                recs.append((t40, kk, True, cand, "door free from %s" % (_clk(free) if np.isfinite(free) else "the start")))
            prev = kk
    return new, recs


# ---------------------------------------------------------------- D2 (answers IDR2)
def d2_swaps(win: pd.DataFrame, P: dict, S: dict, n_in: int, U_cap: np.ndarray, closures) -> tuple[np.ndarray, list]:
    """Door swaps. Short way round the loop: inbound arm 0 (NW) -> outbound arm 1 (doors 12-22), inbound arm 1 (SE) -> outbound arm 0 (doors 1-11).
    Returns (bay, records) with one record per IDR2: (t_ask, k, ok, new_bay, why, share)."""
    bay = win["bay"].to_numpy(dtype=int).copy(); ntr = len(win)
    real = np.asarray(P["trailer"]) < n_in
    k = np.asarray(S["k"])[real]; ia = np.asarray(S["in_arm"])[real].astype(int)
    pref = np.where(ia == 0, 1, 0)                                                  # outbound arm each parcel reaches the short way
    npref = np.zeros((ntr, 2)); np.add.at(npref, (k, pref), 1)
    tot = npref.sum(1); arm = (bay - 1) // DPA                                     # HUB_140K_AG (was // 3)
    far = npref[np.arange(ntr), 1 - arm]; share = np.where(tot > 0, far / np.maximum(tot, 1), 0)
    dock = win["dock_min"].to_numpy(dtype=float); Pm = win["P_min"].to_numpy(dtype=float)
    asks = np.flatnonzero(share >= IDR2_SHARE)
    gain = far - npref[np.arange(ntr), arm]                                         # parcels that save half a lap if the trailer moves
    used = set(); recs = []
    for kk in asks[np.argsort(-gain[asks], kind="stable")]:
        t_ask = dock[kk] - 60.0
        if kk in used:
            continue
        best = None
        for k2 in np.flatnonzero((arm == 1 - arm[kk]) & (np.abs(dock - dock[kk]) <= 60.0)):
            if k2 in used or gain[k2] <= 0:
                continue
            g = gain[kk] + gain[k2]
            if best is not None and g <= best[0]:
                continue
            nb = bay.copy(); nb[kk], nb[k2] = bay[k2], bay[kk]
            if closed(nb[kk] - 1, dock[kk], U_cap[kk], closures) or closed(nb[k2] - 1, dock[k2], U_cap[k2], closures):
                continue
            w2 = win.assign(bay=nb)
            Unew = u_limit(w2, U_cap); Uold = u_limit(win.assign(bay=bay), U_cap)
            if (Unew < Uold - 1e-6).any() or _overlap(w2, Unew):
                continue
            best = (g, k2, nb)
        if best is None:
            recs.append((t_ask, kk, False, bay[kk], "no trailer on the other arm can swap without shortening a hold limit", share[kk]))
            continue
        g, k2, nb = best
        recs.append((t_ask, kk, True, nb[kk], "swapped with %s (door %d -> %d), %d parcels save half a lap" % (win["truck_id"].iloc[k2], bay[kk], nb[kk], int(g)), share[kk]))
        bay = nb; used.update((kk, k2))
    return bay, recs


def _overlap(w, U) -> bool:
    dock = w["dock_min"].to_numpy(dtype=float)
    for b, ix in door_sequences(w).items():
        for a, n in zip(ix[:-1], ix[1:]):
            if U[a] > dock[n] - CHANGEOVER + 1e-6:
                return True
    return False


# ---------------------------------------------------------------- D3 (answers LDR7 "hold")
def d3_hold(win: pd.DataFrame, P: dict, S: dict, L: dict, U_max: np.ndarray, close_min: float) -> tuple[np.ndarray, list]:
    """Hold rule at the freeze (P - 15), on the forecast of the previous round. Returns (U_eff, records): (t_freeze, k, ok, h, gain, value)."""
    Pm = win["P_min"].to_numpy(dtype=float); ntr = len(win)
    k = np.asarray(S["k"]); ok = np.asarray(L["ok"]); c = np.asarray(L["comp"], dtype=float); tf = np.asarray(S["t_floor"], dtype=float)
    Ueff = U_max.copy(); recs = []
    m = ok & np.isfinite(c)
    late = m & (c > Pm[k] + 1e-9)
    for kk in np.unique(k[late]):
        sel = late & (k == kk)
        cc = np.sort(c[sel]); ff = tf[sel]
        H = float(U_max[kk] - Pm[kk])
        hs = np.arange(0.0, H + 1e-9, 5.0)
        if len(hs) == 0 or hs[-1] < H - 1e-9:
            hs = np.append(hs, H)
        G = np.array([int(((c[sel] <= Pm[kk] + h + 1e-9) & (ff <= Pm[kk] + h - close_min + 1e-9)).sum()) for h in hs])
        V = G - dsp.LAMBDA * hs
        i = int(np.argmax(V)); h = float(hs[i])
        if V[i] <= 0:
            h = 0.0
        Ueff[kk] = Pm[kk] + h
        recs.append((Pm[kk] - dsp.FREEZE, int(kk), h > 0, h, int(G[i] if h > 0 else 0), float(V[i] if h > 0 else 0.0), int(sel.sum())))
    return Ueff, recs


# ---------------------------------------------------------------- D4 (loader help)
def d4_helpers(win: pd.DataFrame, outs: pd.DataFrame, U: np.ndarray, keep: list | None = None) -> tuple[dict, np.ndarray, list]:
    """Help windows for at-risk trailers. Returns (help_win {k: [(a, b)]}, loader speed per trailer, records: (a, b, k, from_door, to_door)).
    keep = the help windows of the round in force: they stay (trimmed to the doors' new idle times), so a trailer that help has fixed
    does not lose it in the next round; trailers still at risk get new windows."""
    ntr = len(win); r = 12.0
    dock = win["dock_min"].to_numpy(dtype=float); bay = win["bay"].to_numpy(dtype=int)
    nl = outs["left_behind_not_loaded_by_U"].to_numpy(dtype=float) if "left_behind_not_loaded_by_U" in outs else np.zeros(ntr)
    held = outs["held_min"].to_numpy(dtype=float)
    risk = np.flatnonzero((nl > 0) | (held > 1e-6))
    risk = risk[np.lexsort((-held[risk], -nl[risk]))]
    seq = door_sequences(win)
    idle = {}
    for b, ix in seq.items():                                                       # door b's loader is free between U of one trailer and the dock of the next
        gaps = [(-np.inf, dock[ix[0]] - WALK)] if ix else []
        for a, n in zip(ix[:-1], ix[1:]):
            gaps.append((U[a] + WALK, dock[n] - WALK))
        if ix:
            gaps.append((U[ix[-1]] + WALK, np.inf))
        idle[b] = [list(g) for g in gaps if g[1] - g[0] >= HELP_MIN]
    used = {b: [] for b in seq}
    hw = {}; recs = []

    def fit(h, lo, hi):
        best = None
        for g0, g1 in idle.get(h, []):
            a, e = max(lo, g0), min(hi, g1)
            for u0, u1 in used[h]:                                                  # one loader helps one trailer at a time
                if u0 < e and u1 > a:
                    if u0 <= a:
                        a = max(a, u1)
                    else:
                        e = min(e, u0)
            if e - a >= HELP_MIN and (best is None or e - a > best[1] - best[0]):
                best = (a, e)
        return best

    for a0, e0, kk, h, b in (keep or []):                                            # windows already granted stay, trimmed to the new idle times
        if bay[kk] != b:
            continue
        got = fit(h, max(a0, dock[kk]), min(e0, U[kk]))
        if got is None:
            continue
        a, e = got
        used[h].append((a, e)); hw.setdefault(int(kk), []).append((float(a), float(e)))
        recs.append((float(a), float(e), int(kk), int(h), int(b)))
    for kk in risk:
        if int(kk) in hw:
            continue
        b = bay[kk]; arm = (b - 1) // DPA                                           # HUB_140K_AG (was // 3)
        lo, hi = dock[kk], U[kk]
        best = None
        for h in range(arm * DPA + 1, arm * DPA + DPA + 1):                          # every door of its own arm (HUB_140K_AG, was 3 doors)
            if h == b or h not in idle:
                continue
            for g0, g1 in idle[h]:
                a, e = max(lo, g0), min(hi, g1)
                for u0, u1 in used[h]:                                              # one loader helps one trailer at a time
                    if u0 < e and u1 > a:
                        if u0 <= a:
                            a = max(a, u1)
                        else:
                            e = min(e, u0)
                if e - a >= HELP_MIN and (best is None or e - a > best[0]):
                    best = (e - a, h, a, e)
        if best is None:
            continue
        _, h, a, e = best
        a = max(a, e - 60.0)                                                         # the last hour before U is where the loader is behind
        used[h].append((a, e)); hw.setdefault(int(kk), []).append((float(a), float(e)))
        recs.append((float(a), float(e), int(kk), int(h), int(b)))
    rk = np.full(ntr, r)
    for kk, ws in hw.items():
        span = max(U[kk] - dock[kk], 1.0)
        rk[kk] = r * (1.0 + (HELP_FACTOR - 1.0) * sum(e - a for a, e in ws) / span)
    return hw, rk, recs


# ---------------------------------------------------------------- D5 + L3 (answers LDR7 "take n missed parcels")
REACH_MARGIN = 10.0     # HUB_140K_AG fix 2: a staged parcel must leave the box at least this long before its trip's cut-off (U - 15): loop ride, arm, floor


def make_assign_missed(log_rows: list, hc=None):
    """Socket 10. Load (L3) orders the missed parcels (earliest missed first, then by destination), Dispatch (D5) offers the room on every trip
    (DLM8 = room_limit - the parcels the trip really carries - parcels already given). Each parcel goes on the earliest-docking trip that stops at its destination,
    docks after the parcel is in the box, has room AND (FIX 2, HUB_140K_AG 2026-12-09) that the box can reach in time: the parcel waits in the box beside
    the arm of the bay it was missed at; the box puts one parcel on the loop every 1 / stage_rate min, and only after the trip has docked. Dispatch keeps a
    running release clock per box and gives a trip only if the parcel's release + REACH_MARGIN <= U - 15; otherwise it tries the next trip.
    Without that check (before) Dispatch gave trips the box could never reach in a spike, and the parcel was missed again and again.
    log_rows collects (t_miss, k0, target, n) for the message log."""
    gap = 1.0 / float(getattr(hc, "stage_rate", 10.0)) if hc is not None else 0.1
    close = float(getattr(hc, "close_min", 15.0)) if hc is not None else 15.0
    reach = hc is not None

    def assign(typ, k0, t_miss, tab, win, base_load, room_limit, grp=None):
        room_limit = room_limit or int(dsp.TRAILER_CAPACITY * 0.95)
        typ = np.asarray(typ, dtype=int); k0 = np.asarray(k0, dtype=int); t_miss = np.asarray(t_miss, dtype=float)
        Pm = win["P_min"].to_numpy(dtype=float); dock = win["dock_min"].to_numpy(dtype=float); Um = win["U_min"].to_numpy(dtype=float)
        boxof = 1 - (win["bay"].to_numpy(dtype=int)[k0] - 1) // DPA if len(k0) else np.zeros(0, dtype=int)   # box beside the arm of the bay it was missed at
        free = [-1e18, -1e18]                                                           # fix 2: when each box can release its next parcel
        sh, dy = dsp.shift_of(Pm[k0]) if len(k0) else (np.zeros(0, dtype=int), np.zeros(0, dtype=int))
        room = np.maximum(0, room_limit - np.asarray(base_load, dtype=int)).astype(int)
        stops = np.asarray(tab) >= 0
        by_dock = np.argsort(dock, kind="stable"); dk_sorted = dock[by_dock]
        target = -np.ones(len(typ), dtype=int)
        order = np.lexsort((np.arange(len(typ)), typ, t_miss))
        i = 0
        log_rows.clear()
        while i < len(order):
            j = i
            key = (round(float(t_miss[order[i]]), 6), int(typ[order[i]]))
            while j < len(order) and (round(float(t_miss[order[j]]), 6), int(typ[order[j]])) == key:
                j += 1
            grp_ = order[i:j]; ty = key[1]
            pos = 0
            b_ = int(boxof[grp_[0]]) if len(boxof) else 0
            for kk in by_dock[np.searchsorted(dk_sorted, key[0] + 1e-6):]:
                if pos >= len(grp_):
                    break
                if not stops[kk, ty] or room[kk] <= 0:
                    continue
                take = min(room[kk], len(grp_) - pos)
                if reach:                                                               # fix 2: how many of them can the box put out before the cut-off?
                    r0 = max(key[0], dock[kk], free[b_])
                    n_fit = int(np.floor((Um[kk] - close - REACH_MARGIN - r0) / gap + 1e-9)) + 1
                    if n_fit <= 0:
                        continue
                    take = min(take, n_fit)
                    free[b_] = r0 + take * gap
                target[grp_[pos:pos + take]] = kk
                room[kk] -= take; pos += take
                log_rows.append((key[0], int(k0[grp_[0]]), int(kk), int(take), int(ty)))
            i = j
        earliest = t_miss.copy()                                                        # the check: the trip docks after the parcel is in the box
        return target, sh, dy, earliest
    return assign


def _clk(m):
    m = float(m)
    d = int(m // 1440) + 1; r = m - (d - 1) * 1440 + 360
    return "d%d %02d:%02d" % (d, int(r // 60) % 24, int(r % 60))
