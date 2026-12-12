"""
live_math.py  -  the formulas Dispatch uses inside the live play (final design, formulas 2 to 7)
==============================================================================================
Pure functions: they take numbers and return numbers, so each one can be checked on its own.
The live play (sorting.py, LIVE parts) calls them with what the agents can see at that minute.

  door_worker     formula 3: belt end -> door floor, one worker per door, 10 parcels/min, first come first served
  finish          formula 4: the loader projection (last station first, D6 move-on after 5 idle minutes, D4 helper window)
  d3_value        formula 7: V(tau) = G(tau) - Lambda(tau) - K(tau) for every candidate leave time tau, and the best tau
"""
from __future__ import annotations

import heapq

import numpy as np


def door_worker(b, start, r_f):
    """Formula 3. b = times the parcels reach the belt end (any order); start = when the door worker is free.
    Returns the floor times in the same order: a_(1) = max(start, b_(1)) + 1/r_f, a_(j) = max(a_(j-1), b_(j)) + 1/r_f."""
    b = np.asarray(b, dtype=float)
    if len(b) == 0 or r_f <= 0:
        return b.copy()
    o = np.argsort(b, kind="stable")
    bs = b[o]
    j = np.arange(len(bs))
    first = max(float(start), float(bs[0])) if len(bs) else float(start)
    bs = bs.copy(); bs[0] = first
    a = (j + 1) / r_f + np.maximum.accumulate(bs - j / r_f)
    out = np.empty_like(a); out[o] = a
    return out


def finish(t, avail, stage, r_load=12.0, help_from=None, help_factor=1.8, idle_release=5.0, passed0=None, help_to=np.inf):
    """Formula 4, the loader projection. The same rules as the loader in the play: among the parcels on the floor the lowest stage
    (last stop) goes first, in floor-arrival order; a stage still waiting for parcels blocks the later ones until the loader has stood
    idle idle_release minutes, then the waiting stages are passed (D6). help_from..help_to: a helper loads with it (D4), rate x help_factor.
    Returns the completion time of every parcel, in the input order (NaN = never loaded)."""
    avail = np.asarray(avail, float); stage = np.asarray(stage, int); n = len(avail); out = np.full(n, np.nan)
    if n == 0:
        return out
    o = np.argsort(avail, kind="stable"); ms = int(stage.max()) + 1
    rem = np.bincount(stage, minlength=ms); passed = np.zeros(ms, bool)
    if passed0 is not None:
        m = min(ms, len(passed0)); passed[:m] = np.asarray(passed0, bool)[:m]
    c = float(t); j = 0; heap = []; idle0 = c
    while j < n or heap:
        while j < n and avail[o[j]] <= c + 1e-12:
            i = o[j]; heapq.heappush(heap, (int(stage[i]), float(avail[i]), int(i))); j += 1
        blocked = bool(heap) and any(rem[s] > 0 and not passed[s] for s in range(heap[0][0]))
        if not heap or blocked:
            na = avail[o[j]] if j < n else np.inf
            if blocked and idle0 + idle_release <= na:
                c = max(c, idle0 + idle_release); passed[:heap[0][0]] = True; continue
            if not np.isfinite(na):
                break
            c = max(c, na); continue
        s, a, i = heapq.heappop(heap); rem[s] -= 1
        x = max(c, a)
        r = r_load * (help_factor if (help_from is not None and help_from <= x < help_to) else 1.0)
        c = x + 1.0 / r; out[i] = c; idle0 = c
    return out


def lost_after(Ufin, comp):
    """S_k: parcels a projection leaves unloaded at the limit U (NaN counts as unloaded)."""
    comp = np.asarray(comp, float)
    return int(np.sum(~(comp <= Ufin + 1e-9)))


def d3_value(tau0, a, c, o, F, D, sig_board, close, kn=None, w_o=4.0, search=240.0, tie=1e-6):
    """Formula 7. One projection (c = completion times of the parcels reported for trailer k, a = their floor times, o = drive time to their stop,
    F = when each would reach its stop on its fallback trip, D = its due time there). sig_board = due time minus drive time of every parcel loaded (or loaded by tau0).
    kn = the next trailer at the door, or None: dict(d0 = its dock now, A0 = parcels on the door floor now, a = its parcels' floor times,
    floor_cap, U = its limit, c = its completion times from d0, o, F (its own fallbacks), r = loader rate).
    Returns dict(best tau, V, G, Lam, K, caught, n candidates, table of the first candidates)."""
    a = np.asarray(a, float); c = np.asarray(c, float); o = np.asarray(o, float); F = np.asarray(F, float); D = np.asarray(D, float)
    done = np.isfinite(c)
    inB = done & (c <= tau0 + 1e-9) & (a <= tau0 - close + 1e-9)
    ready = np.where(done, np.maximum(c, a + close), np.inf)                     # a trailer leaving at tau takes parcel i if it is loaded by tau and was on the floor by tau - 15
    cand = np.unique(ready[done & ~inB & (ready > tau0) & (ready <= tau0 + search)])
    res = {"tau": tau0, "V": 0.0, "G": 0.0, "Lam": 0.0, "K": 0.0, "caught": 0, "n_cand": int(len(cand)), "lost_next": 0, "over_next": 0}
    if len(cand) == 0:
        return res
    T = cand[:, None]
    m = (~inB)[None, :] & done[None, :] & (ready[None, :] <= T + 1e-9)
    G = (m * (F - o)[None, :]).sum(1) - cand * m.sum(1)
    sig = np.sort(np.concatenate([np.asarray(sig_board, float), (D - o)[inB]]))      # B = parcels on board + parcels loaded by tau0
    sig = sig[np.isfinite(sig)]
    # Lambda: on-board parcels, lateness past due counted from tau0: sum (tau - sig)^+ - (tau0 - sig)^+
    cs = np.concatenate([[0.0], np.cumsum(sig)])
    def late_sum(x):
        idx = np.searchsorted(sig, x, side="right")
        return idx * x - cs[idx]
    Lam = late_sum(cand) - late_sum(tau0)
    K = np.zeros(len(cand)); lostn = np.zeros(len(cand), int); overn = np.zeros(len(cand))
    if kn is not None:
        dnew = cand + 10.0
        an = np.asarray(kn["a"], float)
        def floor_at(x):                                                          # parcels on the door floor just before the next trailer docks at x
            return kn["A0"] + np.searchsorted(np.sort(an), x, side="right")
        over0 = max(0.0, floor_at(kn["d0"]) - kn["floor_cap"])
        ov = np.maximum(0.0, floor_at(dnew) - kn["floor_cap"]) - over0
        ov = np.where(dnew > kn["d0"], np.maximum(ov, 0.0), 0.0)
        cn = np.asarray(kn["c"], float); on = np.asarray(kn["o"], float); Fn = np.asarray(kn["F"], float)
        if len(cn):
            order = np.argsort(np.where(np.isfinite(cn), cn, np.inf), kind="stable")
            cs_ = cn[order]; j = np.arange(len(cs_))
            base_lost = ~(cs_ <= kn["U"] + 1e-9)
            shifted = np.maximum(np.where(np.isfinite(cs_), cs_, np.inf)[None, :], dnew[:, None] + (j[None, :] + 1) / kn["r"])
            lost = (~(shifted <= kn["U"] + 1e-9)) & ~base_lost[None, :] & (dnew[:, None] > kn["d0"])
            price = (Fn - (kn["U"] + on))[order]
            Mcost = (lost * np.maximum(price, 0.0)[None, :]).sum(1)
            lostn = lost.sum(1)
        else:
            Mcost = np.zeros(len(cand))
        K = w_o * ov + Mcost; overn = ov
    V = G - Lam - K
    i = int(np.argmax(V + 0.0))                                                    # argmax returns the first (earliest) of equal values
    if V[i] > tie:
        res.update(tau=float(cand[i]), V=float(V[i]), G=float(G[i]), Lam=float(Lam[i]), K=float(K[i]), caught=int(m[i].sum()),
                   lost_next=int(lostn[i]), over_next=float(overn[i]))
    else:
        res.update(V=float(V.max()))
    return res
