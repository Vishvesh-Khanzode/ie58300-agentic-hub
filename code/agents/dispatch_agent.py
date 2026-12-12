"""
dispatch_agent.py  -  DISPATCH: the values and calculations its rules share
===========================================================================
The live Dispatch decisions are taken inside the play (sorting.py, with the formulas in live_math.py):
  D1  dock early (answers SDR3)          D3  hold past the limit (answers LDR7 hold)     D4  loader help
  D5  trip for missed parcels (answers LDR7 take n)                                      D6  the loader moves on (sends DSR4)
This file keeps what those rules and the Conventional baseline's Dispatch rules (same_rules.py) have in common:
  u_limit            the limit U = min(cap, next dock at the same door - 10), never below P
  door_sequences     the trailers of each door in dock order
  make_assign_missed D5's booking rule for a missed parcel: the earliest same-day trip that stops at its station, has room, and that the
                     staging box can still feed in time (the parcel leaves the box at least REACH_MARGIN min before that trip's cut-off)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import dispatch as dsp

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
