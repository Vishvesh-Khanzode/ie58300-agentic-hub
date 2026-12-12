"""
sorting.py  -  SORTING function of the hub: arm -> loop -> outbound arm -> outbound bay floor -> trailer
===========================================================================================================
Everything about what happens to a parcel between the inbound bay and the outbound trailer is here, in this order:

  1. SETTINGS      SortingConfig: layout, speeds, loop and floor capacities, floor worker, loader, LIFO on/off.
  2. PARCELS       build_parcels(): one row per parcel, in the order it leaves its inbound trailer, with its outbound trailer.
  3. SIMULATION    simulate_sorting(): the loop, the extra laps, the overflow floor, the LIFO stage gating at the bay;
                   floor_times(): conveyor end -> bay floor worker;  load_times(): floor -> trailer loader.
  4. OUTCOMES      truck_outcomes(): when each outbound trailer is ready, and (through dispatch.py) when it leaves.

Fixed speed and fixed capacity everywhere for now. Time convention: minutes from 06:00 on day 1.
Needs: numpy, pandas.
"""
from __future__ import annotations

import bisect
import heapq
import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from inbound import Config, BayConfig, unload_times, ArmClock
import dispatch as dsp
import load_planning as lp



# ----------------------------------------------------------------------------------------------
# 1. SETTINGS
# ----------------------------------------------------------------------------------------------
@dataclass
class SortingConfig:
    # inbound bays (bay_model.py): distance from the loop, arm conveyor speed
    inbound_bay_m: list = field(default_factory=lambda: list(BayConfig().bay_distance_m))   # HUB_140K_SORT (was [20, 38]): the inbound bays of inbound.BayConfig, 5 per arm at 20-92 m
    arm_speed_mps: float = 1.0                                             # all arm conveyors
    # outbound bays: 11 on each outbound arm (dispatch: doors 1-11 on arm 1, 12-22 on arm 2), distance from the loop, door 1 / 12 nearest the loop
    outbound_bay_m: list = field(default_factory=lambda: [20.0 + 12.0 * i for i in range(11)])   # HUB_140K_SORT (was [25, 50, 75], 3 per arm): 20, 32, ... 140 m, 12 m apart (door + its floor)
    # loop (Sorting report values used in due_times.py)
    loop_length_m: float = 300.0              # HUB_140K_SORT (was 200): one bigger loop (Hub Expansion Options, one-loop option)
    loop_speed_mps: float = 2.5
    parcel_pitch_m: float = 0.6               # HUB_140K_AG 2026-12-09 (team: sorter capacity 500; was 0.5 -> 600): one parcel per 0.6 m -> loop capacity 300 / 0.6 = 500,
                                              # sorting rate 2.5 / 0.6 x 60 = 250 parcels/min (39k model: 1.0 m, 200 parcels, 150/min)
    # layout angle: each arm leaves the loop at this angle from the horizontal axis of the X
    arm_angle_deg: float = 35.0
    # fixed capacity of an outbound bay floor (parcels waiting there before the trailer docks)
    bay_floor_capacity: int = 600
    floor_hard: int = 0                       # hard limit of a bay floor incl. the overflow floor (0 = no hard limit): at this many a parcel is re-routed, and waits on the loop if it cannot be
    max_recirc: int = 2                       # extra laps a parcel may take before it goes to the overflow floor
    close_min: float = 15.0                   # EXECUTION cut-off: last parcel at the bay by U - 15, then the trailer is closed (the PLAN uses P - 45: load_planning.PlanConfig.close)
    # load sequence at the outbound bay: LIFO = the LAST stop of the route is loaded first, the FIRST stop last
    lifo: bool = True
    floor_rate: float = 10.0                  # parcels/min one outbound bay can take off the conveyor onto its floor (0 = instant); same as the inbound unloading speed U
    # alternate routes: when a parcel cannot make its primary trip, Sorting sends it to an alternate trip of its freight group
    alt_routes: bool = True
    alt_max_laps: int = 3                     # laps a parcel may ride while it waits for the alternate trip's bay to be assigned
    alt_max_moves: int = 2                    # a parcel is re-routed at most this many times
    # missed-parcel staging: two boxes beside the loop (west and east of the X), parcels missed at a trailer wait there for Dispatch to give them another trip
    staging: bool = True
    stage_box_cap: int = 1000                 # HUB_140K_SORT (was 200): parcels one staging box holds (boxes: west, east)
    stage_overflow: bool = True               # both boxes full: the parcel still goes into the box beside its arm and overflows its capacity (False = not placed, backup truck)
    stage_rate: float = 12.0                  # parcels/min one staging box puts onto the loop (HUB_140K_AG 2026-12-09, team: was 10)
    stage_room: int = 1140                    # Dispatch gives a missed parcel a trip only while the trip's planned load is below this (95% of 1,200)
    load_rate: float = 12.0                   # parcels/min one outbound bay can load (0 = instant). The plan was made at 10/min (dock window 120 min), not re-planned

    backpressure: bool = True                 # loop full -> parcels back up on the inbound arm -> when the arm is full the bays of that arm PAUSE unloading until there is room
    loop_capacity_limit: int = 0              # what-if: smaller loop capacity (0 = length / pitch)

    @property
    def bays_per_out_arm(self) -> int:        # HUB_140K_SORT: outbound bays on each outbound arm (was 3, written into the code)
        return len(self.outbound_bay_m)

    @property
    def n_out(self) -> int:                   # HUB_140K_SORT: outbound bays in total, 2 arms (was 6, written into the code)
        return 2 * len(self.outbound_bay_m)

    @property
    def loop_capacity(self) -> int:
        return self.loop_capacity_limit or int(self.loop_length_m / self.parcel_pitch_m)

    @property
    def arm_buffer(self) -> int:              # parcels an inbound arm can hold on its conveyor, from the far bay to the loop (one parcel per pitch)
        return max(1, int(max(self.inbound_bay_m) / self.parcel_pitch_m))

    @property
    def lap_min(self) -> float:
        return self.loop_length_m / self.loop_speed_mps / 60.0

    @property
    def headway_min(self) -> float:           # minimum time between two parcels entering the loop at one junction
        return self.parcel_pitch_m / self.loop_speed_mps / 60.0

    def loop_positions(self):
        """Metres along the loop (counter-clockwise on the drawing) from the north-west junction."""
        R = self.loop_length_m / (2 * math.pi)
        a = math.radians(self.arm_angle_deg)
        s_in = [0.0, math.pi * R]                                    # NW, SE
        s_out = [R * (math.pi + 2 * a), R * 2 * a]                   # NE, SW
        return s_in, s_out

    def box_positions(self):
        """Where the two staging boxes feed the loop: west box (between NW and SW), east box (between SE and NE).
        Box 0 = west, next to the south-west outbound arm (arm 1); box 1 = east, next to the north-east outbound arm (arm 0)."""
        R = self.loop_length_m / (2 * math.pi)
        a = math.radians(self.arm_angle_deg)
        return [R * a, R * (math.pi + a)]


# ----------------------------------------------------------------------------------------------
# 2. PARCELS
# ----------------------------------------------------------------------------------------------
def build_parcels(cfg: Config, bcfg: BayConfig, hc: SortingConfig, inb: pd.DataFrame, asg: pd.DataFrame, tidx: dict, seed: int):
    types = list(cfg.types)
    a = asg.copy()
    a["inb"] = a["group_id"].str[:-2]
    a = a.sort_values(["departure_min", "truck_id"], kind="stable")
    pieces = {}
    for r in a.itertuples(index=False):
        pieces.setdefault((r.inb, r.destination), []).append((tidx[r.truck_id], int(r.parcels)))

    rng = np.random.default_rng(seed)
    U = bcfg.unload_rate_U
    d_in_by_bay = []
    for b in range(bcfg.n_bays):
        d_in_by_bay.append(hc.inbound_bay_m[b % bcfg.bays_per_arm])
    cols = {k: [] for k in ("trailer", "type", "out_truck", "emit", "in_arm", "d_in")}
    seqs = []
    for i, r in enumerate(inb.itertuples(index=False)):
        cnt = [int(getattr(r, "type_" + t)) for t in types]
        L = int(sum(cnt))
        seq = np.repeat(np.arange(len(types), dtype=np.int8), cnt)
        rng.shuffle(seq)
        outk = np.empty(L, dtype=np.int32)
        for j, t in enumerate(types):
            if cnt[j] == 0:
                continue
            idx = np.flatnonzero(seq == j)
            pos = 0
            for k, n in pieces[(r.truck_id, t)]:
                outk[idx[pos:pos + n]] = k
                pos += n
            assert pos == cnt[j], (r.truck_id, t)
        cols["trailer"].append(np.full(L, i, dtype=np.int32))
        cols["type"].append(seq)
        cols["out_truck"].append(outk)
        cols["emit"].append(unload_times(bcfg, int(r.bay_index), float(r.start_min), L)[0])       # U parcels/min; unloading stands still while the arm is backed up
        cols["in_arm"].append(np.full(L, r.bay_index // bcfg.bays_per_arm, dtype=np.int8))
        cols["d_in"].append(np.full(L, d_in_by_bay[int(r.bay_index)]))
        seqs.append(seq)
    return {k: np.concatenate(v) for k, v in cols.items()}, seqs


def stage_tables(cfg: Config, trk: pd.DataFrame):
    """Load stage of every destination on every outbound trailer. The route lists the stops in driving order (E > D = E first,
    D last); the LAST stop is loaded first = stage 0, the first stop is loaded last."""
    types = list(cfg.types)
    routes = [[s.strip() for s in str(r).split(">")] for r in trk["route_stops"]]
    nst = np.array([len(r) for r in routes], dtype=np.int64)
    tab = -np.ones((len(routes), len(types)), dtype=np.int64)
    for k, r in enumerate(routes):
        for pos, d in enumerate(r):
            tab[k, types.index(d)] = len(r) - 1 - pos
    return routes, nst, tab


def alt_tables(hc: SortingConfig, cfg: Config, P: dict, win: pd.DataFrame, log: pd.DataFrame, asg: pd.DataFrame, tab, cand_fg: dict, off_trip: dict, g2fg: dict):
    """What Sorting needs to re-route a parcel (from the truck plan): the other trips of every parcel group, the open trailers of every trip,
    the minutes from departure to each stop, the due time of the group, and when each outbound bay is assigned to each trailer
    (once the previous trailer at that bay has left: its latest departure U). Adds P["grp"] = inbound trailer * NT + destination (NT = number of destinations; HUB_140K_SORT, was 6)."""
    types = list(cfg.types); ntr = len(win); NT = len(types)                 # HUB_140K_SORT: NT destinations (was 6)
    ids = log["truck_id"].to_numpy()
    grp = P["trailer"].astype(np.int64) * NT + P["type"].astype(np.int64)
    P["grp"] = grp
    dmap = asg.groupby("group_id")["due_min"].min().to_dict()
    cand = {}; due = {}
    for g in np.unique(grp):
        gid = f"{ids[int(g) // NT]}-{types[int(g) % NT]}"
        cand[int(g)] = tuple(cand_fg.get(g2fg.get(gid), ()))
        due[int(g)] = float(dmap.get(gid, np.inf))
    lim = win["U_min"].to_numpy(dtype=float) - hc.close_min
    trip_inst = {}
    for trip, idx in win.groupby("trip_id").indices.items():
        idx = idx[np.argsort(lim[idx], kind="stable")]
        trip_inst[trip] = (lim[idx].tolist(), idx.tolist())
    off = np.full((ntr, NT), np.nan)                                          # HUB_140K_SORT (was 6 columns)
    for k, trip in enumerate(win["trip_id"]):
        for j, t in enumerate(types):
            if t in off_trip.get(trip, {}):
                off[k, j] = off_trip[trip][t]
    assigned = np.full(ntr, -1e18)
    bay = win["bay"].to_numpy(); dock = win["dock_min"].to_numpy(dtype=float); Ua = win["U_min"].to_numpy(dtype=float)
    for b in np.unique(bay):
        ix = np.flatnonzero(bay == b); ix = ix[np.argsort(dock[ix], kind="stable")]
        for prev, nxt in zip(ix[:-1], ix[1:]):
            assigned[nxt] = Ua[prev]
    return {"tab": tab, "cand": cand, "trip_inst": trip_inst, "off": off, "assigned": assigned, "due": due, "capacity": dsp.TRAILER_CAPACITY}


# ----------------------------------------------------------------------------------------------
# 3. SIMULATION
# ----------------------------------------------------------------------------------------------
def simulate_sorting(hc: SortingConfig, P: dict, win: pd.DataFrame, stage=None, nst=None, alt=None, inb=None, pol=None):
    """Parcel by parcel: arm -> loop -> arm -> outbound bay floor.
    LIFO load sequence (stage given): a trailer is loaded stage by stage, last stop first. A parcel reaches the bay and is loaded at once
    only if its trailer is docked and its stage is the one being loaded; otherwise it waits on the bay floor (same floor, same capacity,
    same full-floor rule as before). A stage is complete when all its parcels are at the bay; then the next stage opens. At the cut-off
    (U - close) every stage still waiting is opened. Without `stage` there is one stage per trailer (parcels load as they arrive).

    ALTERNATE ROUTES (alt given, hc.alt_routes on). At the outbound junction a parcel checks its primary trip:
        it cannot make it if it would reach the bay after the cut-off (U - close), or if the trailer's loader could not finish the work ahead of it
        by U (work ahead = parcels committed to this and the earlier stages that are not loaded yet, at hc.load_rate), or if the bay floor is full
        and its extra laps are used up.
    Then Sorting looks at the other trips of the parcel's freight group (second planned trip, alternate 1, alternate 2), takes the first trailer of each trip
    that is still open, and keeps those that can still take it (cut-off, trailer capacity, due time, stage still open, loader can finish by U).
    The earliest-departing one wins. Its bay is "assigned" once the previous trailer at that bay has left (its latest departure U). A parcel that
    is early rides the loop (up to hc.alt_max_laps laps) until the bay is assigned, then goes to that bay's trailer if it is docked, else to the bay floor.

    INBOUND BAYS INSIDE THE RUN (inb given). The inbound bays run in the same event loop, because the loop can stop them: parcels waiting to merge back up on
    the inbound arm, and when the arm conveyor is full (hc.arm_buffer parcels waiting at its junction) the bays of that arm PAUSE unloading until the junction has room again
    (hc.backpressure). inb = {"n": real trailers, "arr": arrival minute, "load": parcels, "bcfg": BayConfig (rate, changeover, closures)}; the first n trailers of P are those.
    Without a pause this is the same first-come-first-served bay model as inbound.simulate_bays (same starts, ends, bays, parcel release times).

    SOCKETS (pol given = the agentic workflow, agents/policy.py; pol None = today's rules, unchanged):
      1 yard release order (Prio, I1)   2 unloading speed (crews, I3)   3 loop admission (soft cap -> SIR1)   4 alternate trip (+ DSR4 stragglers, SLR8)
      6 release the next load stage (D6)   7 loader speed per trailer (D4).  Events the agents read are appended to pol["ev"]."""
    N = len(P["emit"])
    s_in, s_out = hc.loop_positions()
    s_in = list(s_in) + list(hc.box_positions())            # junctions 0, 1 = inbound arms; 2, 3 = west / east staging box
    Lm = hc.loop_length_m
    v_loop = hc.loop_speed_mps * 60.0                       # metres per minute
    v_arm = hc.arm_speed_mps * 60.0
    stage_given = stage is not None

    bay = (win["bay"].to_numpy() - 1).astype(int)           # outbound bay 0..21 of each outbound truck (HUB_140K_SORT, was 0..5)
    NOB, BPO = hc.n_out, hc.bays_per_out_arm                 # HUB_140K_SORT: 22 outbound bays, 11 per arm (was 6 and 3 written into the code)
    assert int(bay.max()) < NOB, "an outbound trip uses door %d, but sorting has %d outbound bays" % (int(bay.max()) + 1, NOB)
    dock = win["dock_min"].to_numpy(dtype=float)
    Ua = win["U_min"].to_numpy(dtype=float)
    lim = Ua - hc.close_min                                  # last moment a parcel can still be loaded
    out_arm = bay // BPO                                     # HUB_140K_SORT (was // 3): bays 1-11 arm 0 (north-east), 12-22 arm 1 (south-west) = dispatch.ARM
    d_out_bay = np.array([hc.outbound_bay_m[b % BPO] for b in range(NOB)])
    ntr = len(win)
    if stage is None:
        stage = np.zeros(N, dtype=np.int64); nst = np.ones(ntr, dtype=np.int64)
    stage = np.asarray(stage, dtype=np.int64)
    MS = int(np.max(nst))

    k_arr = P["out_truck"]
    t_a = P["emit"] + P["d_in"] / v_arm                      # parcel reaches the loop junction
    in_arm = P["in_arm"]
    ob = bay[k_arr]                                          # outbound bay of each parcel
    oa = out_arm[k_arr]
    d_out = d_out_bay[ob]
    path = np.array([[(s_out[o] - s_in[j]) % Lm for o in range(2)] for j in range(4)])
    path_m = path[in_arm, oa]

    # python lists are faster than numpy scalars inside the event loop
    t_a_l = t_a.tolist(); in_l = in_arm.tolist(); path_l = path_m.tolist(); k_l = k_arr.tolist(); st_l = stage.tolist()
    oa_l = oa.tolist(); emit_l = P["emit"].tolist(); din_l = P["d_in"].tolist()
    ob_l = ob.tolist(); dout_l = d_out.tolist(); dock_l = dock.tolist(); lim_l = lim.tolist(); nst_l = nst.tolist(); U_l = Ua.tolist()
    bay_l = bay.tolist()
    dyn = inb is not None
    nR = int(inb["n"]) if dyn else 0
    stat = [i for i in range(N) if (not dyn) or P["trailer"][i] >= nR]               # parcels whose release time is fixed (all of them, or the staging boxes')
    arrq = [(t_a_l[i], i) for i in stat]; heapq.heapify(arrq)                         # parcels on their way to the loop junction: (time, parcel index) = the old stable sort by time
    entry = [0.0] * N; texit = [0.0] * N; tbay = [0.0] * N; passes = [0] * N; flag = [0] * N
    flr = [0] * N; rot = [0] * N; mv = (P["mv0"].tolist() if "mv0" in P else [0] * N)               # laps because the floor was full, laps waiting for an alternate bay, times re-routed
    cut_a = np.asarray(P["cut"], dtype=bool) if "cut" in P else np.zeros(N, dtype=bool)   # ROAD CLOSED (procedure 5): the parcel's stop is cut from its trailer
    cut_l = cut_a.tolist(); cutfl = [0] * ntr                # cut parcels wait on the floor of their trailer's bay and are never loaded
    tot = np.bincount((k_arr * MS + stage)[~cut_a], minlength=ntr * MS).tolist()      # parcels of every (trailer, stage) that will be loaded
    arr = [0] * (ntr * MS)                                   # of them at the bay
    stg = [0] * (ntr * MS)                                   # of them waiting on the floor
    osl = [-1] * ntr                                         # stage being loaded (-1 = trailer not docked yet)
    topen = [float("nan")] * (ntr * MS)                      # when each stage opened
    bay_dock = [[] for _ in range(NOB)]; bay_lim = [[] for _ in range(NOB)]          # HUB_140K_SORT (was range(6))
    for k in np.argsort(dock, kind="stable"):
        bay_dock[bay[k]].append(int(k))
    for k in np.argsort(lim, kind="stable"):
        bay_lim[bay[k]].append(int(k))
    dptr = [0] * NOB; lptr = [0] * NOB
    floor = [0] * NOB
    floor_peak = [0] * NOB
    C = hc.loop_capacity; F = hc.bay_floor_capacity; R = hc.max_recirc; H = int(hc.floor_hard); forced = [0]
    lap = hc.lap_min; hw = hc.headway_min
    occ = 0; occ_max = 0; last_entry = [-1e18] * 4
    waitq = deque(); mq_max = 0
    wqn = [0] * 4; pw_open = [None, None]; pauses = []; B = hc.arm_buffer; bp = bool(hc.backpressure); t_last = [0.0]      # parcels waiting to merge per junction; open / closed pause windows of the two inbound arms
    heap = []; cnt = 0
    INF = float("inf")
    r_ld = float(hc.load_rate); r_fl = float(hc.floor_rate)
    AG = pol is not None                                     # agentic workflow: the sockets below ask the agents instead of using today's rule
    rl = [float(x) for x in pol["r_ld_k"]] if AG and pol.get("r_ld_k") is not None else [r_ld] * ntr      # socket 7: loader speed per trailer (D4)
    ev = pol.setdefault("ev", []) if AG else None
    D6 = bool(AG and pol.get("stage_release")); REL_IDLE = float(pol.get("release_idle_min", 5.0)) if AG else 0.0
    DSR4 = bool(D6 and pol.get("dsr4", True))               # SAME_RULES_B: the loader moving on (D6) asks Sorting to send the late parcels to another trip (DSR4).
                                                            # Default True = as before. Run B (hub.py --workflow same-rules) sets False: the loader moves on, nobody is asked
    relsd = [False] * (ntr * MS)                             # stage passed by a stage release (D6): its late parcels are stragglers (DSR4)
    cur_k = [-1] * NOB                                       # trailer docked last at each outbound bay (HUB_140K_SORT, was 6)
    cnt_ag = {"dsr4_alt": 0, "dsr4_kept": 0, "slr8": 0, "d6": 0}
    st90 = [False] * NOB; stF = [False] * NOB

    # what Sorting can see of every trailer's loader and every bay's floor worker (a running queue, updated as parcels become loadable)
    avail = [0] * ntr; bq = [0.0] * ntr; bq_t = [0.0] * ntr
    fq = [0.0] * NOB; fq_t = [0.0] * NOB
    commit = np.bincount(k_arr[~cut_a], minlength=ntr).tolist()     # parcels now committed to every trailer (a cut parcel takes no room)

    use_alt = bool(alt is not None and hc.alt_routes)
    if use_alt:
        tab = np.asarray(alt["tab"]); cand = alt["cand"]; trip_inst = alt["trip_inst"]; off_tab = alt["off"]; assigned = alt["assigned"].tolist()
        due_g = alt["due"]; grp_l = P["grp"].tolist(); typ_l = P["type"].tolist(); Pm_l = win["P_min"].tolist()
        CAP = alt["capacity"]; ALAPS = int(hc.alt_max_laps); MAXMV = int(hc.alt_max_moves)
        alt_wait = ALAPS * lap

    def release(k, m, tt):
        """m parcels of trailer k become loadable at time tt."""
        if m <= 0:
            return
        if tt < bq_t[k]:
            tt = bq_t[k]
        if r_ld > 0:
            q = bq[k] - rl[k] * (tt - bq_t[k])
            bq[k] = (q if q > 0 else 0.0) + m
        bq_t[k] = tt; avail[k] += m

    def cascade(k, b, tt):
        """The stage being loaded is complete: open the next one (its waiting parcels are loaded), as long as the next one is complete too."""
        n = nst_l[k]; o = osl[k]
        while o < n and arr[k * MS + o] == tot[k * MS + o]:
            o += 1
            if o < n:
                m = stg[k * MS + o]
                floor[b] -= m; stg[k * MS + o] = 0
                release(k, m, tt)
                topen[k * MS + o] = tt
        osl[k] = o

    def advance(b, t):
        """Bay b up to time t: trailers that have docked open their first stage; trailers past the cut-off load whatever still waits."""
        lst = bay_dock[b]; q = dptr[b]
        while q < len(lst) and dock_l[lst[q]] <= t:
            kk = lst[q]
            cur_k[b] = kk
            osl[kk] = 0; topen[kk * MS] = dock_l[kk]
            m = stg[kk * MS]; floor[b] -= m; stg[kk * MS] = 0
            release(kk, m, dock_l[kk])
            cascade(kk, b, dock_l[kk])
            q += 1
        dptr[b] = q
        lst = bay_lim[b]; q = lptr[b]
        while q < len(lst) and lim_l[lst[q]] <= t:
            kk = lst[q]
            if cutfl[kk]:
                floor[b] -= cutfl[kk]; cutfl[kk] = 0                 # cut parcels: missed, they go to the staging box with the trailer's other leftovers
            for s2 in range(osl[kk] + 1, nst_l[kk]):
                m = stg[kk * MS + s2]
                floor[b] -= m; stg[kk * MS + s2] = 0
                release(kk, m, lim_l[kk])
                topen[kk * MS + s2] = lim_l[kk]
            osl[kk] = nst_l[kk]
            q += 1
        lptr[b] = q
        if D6:                                               # SOCKET 6 (D6, ignore LIFO and move ahead): the loader stands idle because its stage waits for late parcels
            kk = cur_k[b]
            if kk >= 0 and t < lim_l[kk]:
                o = osl[kk]
                if 0 <= o < nst_l[kk] - 1 and arr[kk * MS + o] < tot[kk * MS + o] and stg[kk * MS + o + 1] > 0 and rl[kk] > 0:
                    q2 = bq[kk] - rl[kk] * (t - bq_t[kk])
                    if q2 <= 1e-9 and t - (bq_t[kk] + bq[kk] / rl[kk]) >= REL_IDLE:
                        o2 = o + 1; m = stg[kk * MS + o2]
                        floor[b] -= m; stg[kk * MS + o2] = 0
                        relsd[kk * MS + o] = True
                        release(kk, m, t); topen[kk * MS + o2] = t; osl[kk] = o2
                        cnt_ag["d6"] += 1
                        ev.append(("D6", t, kk, o, tot[kk * MS + o] - arr[kk * MS + o], m))
                        cascade(kk, b, t)

    def proj_ok(k, s, tb, b):
        """Can a parcel of stage s reaching bay b at time tb still be loaded on trailer k by its latest departure U?"""
        if tb > lim_l[k] + 1e-9:
            return False
        if r_ld <= 0:
            return True
        if r_fl > 0:
            q = fq[b] - r_fl * (tb - fq_t[b])
            tf = tb + ((q if q > 0 else 0.0) + 1.0) / r_fl
        else:
            tf = tb
        o = osl[k]
        q = bq[k] - rl[k] * (tf - bq_t[k]); q = q if q > 0 else 0.0
        if o >= 0 and s <= o:
            ahead = q + 1.0; start = tf
        else:
            base = k * MS; low = 0
            for s2 in range(s):
                low += tot[base + s2]
            ahead = low - (avail[k] - q) + arr[base + s] + 1.0
            if ahead < 1.0:
                ahead = 1.0
            start = tf if tf > dock_l[k] else dock_l[k]
        return start + ahead / rl[k] <= U_l[k] + 1e-9

    def pick_alt(p, t, k):
        """Another trip of the parcel's freight group that can still take it. Returns (trailer, bay, stage, hop_m) now, 'wait' if one will be
        assigned within the laps the parcel may still ride, or None."""
        g = grp_l[p]; ty = typ_l[p]; due = due_g[g]
        a1 = bay_l[k] // BPO                                 # HUB_140K_SORT (was // 3)
        best = None; waits = False
        trips_g = cand.get(g, ())
        if AG and slr8_on and slr8_pass[0]:
            trips_g = [x for x in trips_ty[ty] if x not in cand.get(g, ())]      # SLR8: Load answers with any trip that stops there, on time, with room
        for trip in trips_g:
            inst = trip_inst.get(trip)
            if inst is None:
                continue
            lims, ks = inst
            i0 = bisect.bisect_left(lims, t)
            if i0 >= len(ks):
                continue
            kk = ks[i0]
            if kk == k:
                continue
            s2 = int(tab[kk, ty]) if stage_given else (0 if tab[kk, ty] >= 0 else -1)
            if s2 < 0:
                continue
            o = off_tab[kk, ty]
            if not (Pm_l[kk] + o <= due + 1e-9):
                continue
            if commit[kk] >= CAP:
                continue
            b2 = bay_l[kk]; a2 = b2 // BPO
            hop = 0.0 if a2 == a1 else (s_out[a2] - s_out[a1]) % Lm
            t2 = t + hop / v_loop
            tb2 = t2 + d_out_bay[b2] / v_arm
            if tb2 > lim_l[kk] + 1e-9:
                continue
            advance(b2, t)
            if osl[kk] > s2:
                continue
            if not proj_ok(kk, s2, tb2, b2):
                continue
            if assigned[kk] > t2 + 1e-9:
                if assigned[kk] - t2 <= alt_wait - rot[p] * lap + 1e-9:
                    waits = True
                continue
            if best is None or Pm_l[kk] < Pm_l[best[0]]:
                best = (kk, b2, s2, hop)
        if best is not None:
            return best
        if waits:
            return "wait"
        if AG and slr8_on and not slr8_pass[0]:
            slr8_pass[0] = True
            try:
                got2 = pick_alt(p, t, k)
            finally:
                slr8_pass[0] = False
            if got2 is not None and got2 != "wait":
                cnt_ag["slr8"] += 1
                ev.append(("SLR8", t, k, typ_l[p], got2[0]))
                return got2
            ev.append(("SLR8", t, k, typ_l[p], -1))
        return None

    slr8_on = bool(AG and use_alt and pol.get("slr8")); slr8_pass = [False]
    if slr8_on:
        trips_ty = [[trip for trip, (_, ks) in trip_inst.items() if ks and tab[ks[0], j] >= 0] for j in range(tab.shape[1])]

    def enter(p, t):
        nonlocal occ, occ_max, cnt
        j = in_l[p]
        te = t if t > last_entry[j] + hw else last_entry[j] + hw
        last_entry[j] = te
        entry[p] = te
        occ += 1
        if occ > occ_max:
            occ_max = occ
        if AG and crew_on and occ >= SOFT and not capblock[0]:
            capblock[0] = True; soft_cap(te)                 # SOCKET 3 (S3): loop at its soft cap -> SIR1 to Inbound
        cnt += 1
        heapq.heappush(heap, (te + path_l[p] / v_loop, cnt, p))


    # ---- the inbound bays (only when inb is given) ------------------------------------------------------------------------------------------------------
    bayheap = []; bcnt = [0]
    crew_on = False; SOFT = 10 ** 9; RESUME = 0; capblock = [False]
    def soft_cap(t):
        pass
    if dyn:
        bc = inb["bcfg"]; arrR = [float(x) for x in inb["arr"]]; loadR = [int(x) for x in inb["load"]]
        ioff = [0]
        for x in loadR:
            ioff.append(ioff[-1] + x)
        nb = bc.n_bays; bpa = bc.bays_per_arm; Uu = float(bc.unload_rate_U); CO = float(bc.changeover_min); narm = bc.n_arms
        shut = {b: sorted((a_, e_) for bb, a_, e_ in bc.closures if bb == b) for b in range(nb)}
        din_bay = [hc.inbound_bay_m[b % bpa] for b in range(nb)]
        wins = [[] for _ in range(narm)]; clocks = [ArmClock([]) for _ in range(narm)]
        paused = [False] * narm
        busy = [-1] * nb; k_em = [0] * nb; free_at = [0.0] * nb; assigned_b = [0] * nb; ver = [0] * nb; pend = [False] * nb
        st_i = [0.0] * nR; en_i = [0.0] * nR; bay_i = [-1] * nR
        hq = [0]; prev_start = [0.0]; wake_set = set()

        def open_at(b, x):
            for a_, e_ in shut[b]:
                if a_ <= x < e_:
                    x = e_
            return x

        def push_b(t, kind, b=0, v=0):
            bcnt[0] += 1
            heapq.heappush(bayheap, (t, kind, bcnt[0], b, v))

        def sched_emit(b):
            """Next release of the trailer at bay b, unless its arm is paused (then it is scheduled when the pause ends)."""
            arm = b // bpa
            if paused[arm]:
                pend[b] = True; return
            i = busy[b]; ck = clocks[arm]
            tt = float(ck.clk(float(ck.act(st_i[i])) + (k_em[b] + 1) / Uu))
            pend[b] = False
            push_b(tt, 0, b, ver[b])

        keyR = inb.get("key"); done_i = [False] * nR; nxt = [0]        # PRIO_HOOK (S-6): Inbound's queue order; None = FCFS below
        def try_start_key(t):
            """Inbound's order: at every event the trailer in the yard with the lowest key goes to the free bay with the fewest parcels."""
            while hq[0] < nR:
                while nxt[0] < nR and arrR[nxt[0]] <= t + 1e-9:
                    nxt[0] += 1
                if nxt[0] < nR:
                    x = arrR[nxt[0]]
                    if x not in wake_set:
                        wake_set.add(x); push_b(x, 1)
                yard = [i for i in range(nxt[0]) if not done_i[i]]
                if not yard:
                    return
                best = None; wk = INF
                for b in range(nb):
                    if busy[b] >= 0:
                        continue
                    sb = open_at(b, max(free_at[b], t))
                    if sb <= t + 1e-9:
                        if best is None or (assigned_b[b], b) < best:
                            best = (assigned_b[b], b)
                    elif sb < wk:
                        wk = sb
                if best is None:
                    if wk < INF and wk not in wake_set:
                        wake_set.add(wk); push_b(wk, 1)
                    return
                i = min(yard, key=lambda j: keyR[j]); b = best[1]
                done_i[i] = True
                busy[b] = i; k_em[b] = 0; st_i[i] = t; bay_i[i] = b; assigned_b[b] += loadR[i]; prev_start[0] = t; hq[0] += 1
                sched_emit(b)

        def try_start(t):
            if keyR is not None:                                             # PRIO_HOOK
                return try_start_key(t)
            """Head of the yard queue starts when a bay is free (changeover over, not closed) - same rule as inbound.simulate_bays."""
            while hq[0] < nR:
                i = hq[0]
                x = max(arrR[i], prev_start[0])
                if x > t:
                    if x not in wake_set:
                        wake_set.add(x); push_b(x, 1)
                    return
                best = None; wk = INF
                for b in range(nb):
                    if busy[b] >= 0:
                        continue
                    sb = open_at(b, max(x, free_at[b]))
                    if sb <= t:
                        if best is None or (assigned_b[b], b) < best:
                            best = (assigned_b[b], b)
                    elif sb < wk:
                        wk = sb
                if best is None:
                    if wk < INF and wk not in wake_set:
                        wake_set.add(wk); push_b(wk, 1)
                    return
                b = best[1]
                busy[b] = i; k_em[b] = 0; st_i[i] = t; bay_i[i] = b; assigned_b[b] += loadR[i]; prev_start[0] = t; hq[0] += 1
                sched_emit(b)

        def bay_step():
            t, kind, _, b, v = heapq.heappop(bayheap)
            if kind == 1:
                wake_set.discard(t); try_start(t); return
            if v != ver[b]:
                return
            i = busy[b]; k = k_em[b]; p = ioff[i] + k
            arm = b // bpa
            emit_l[p] = t; ta_ = t + din_bay[b] / v_arm
            t_a_l[p] = ta_; in_l[p] = arm; din_l[p] = din_bay[b]; path_l[p] = path[arm][oa_l[p]]
            heapq.heappush(arrq, (ta_, p))
            k_em[b] = k + 1
            if k + 1 >= loadR[i]:
                en_i[i] = t; busy[b] = -1; free_at[b] = t + CO
                try_start(t)
                if free_at[b] not in wake_set:
                    wake_set.add(free_at[b]); push_b(free_at[b], 1)
            else:
                sched_emit(b)

        if AG and pol.get("prio") is not None:
            # SOCKET 1 (I1, Prio - binding rule): every time a bay frees up, all trailers in the yard are re-ranked by
            # (5-min band of the parcel-weighted needed-by time U - 15, parcel-weighted load stage, actual arrival, trailer id); bay = free bay with the fewest parcels so far.
            # SOCKET 2 (I3, unloading speed): an idle crew (its bay empty, no trailer waiting) walks to the busy bay of its arm: that trailer unloads at factor x U.
            key = pol["prio"]; order_arr = sorted(range(nR), key=lambda i_: (arrR[i_], i_)); ap = [0]; yard = []
            cr = pol.get("crews") or None; crew_on = bool(cr)
            FAC = float(cr["factor"]) if cr else 1.0; WALK = float(cr["walk"]) if cr else 0.0; SOFT = int(cr["soft"]) if cr else 10 ** 9; RESUME = int(cr["resume"]) if cr else 0
            rate = [Uu] * nb; yscd = [0.0] * nb; actp = [0.0] * nb
            helping = [-1] * nb; helped_by = [-1] * nb; home_at = [0.0] * nb; tok = [0]; sel_i = [0.0] * nR
            partner = [(b // bpa) * bpa + (bpa - 1 - b % bpa) if bpa == 2 else -1 for b in range(nb)]   # 2 bays per arm: the other bay of the arm

            def admit(t):
                while ap[0] < nR and arrR[order_arr[ap[0]]] <= t + 1e-9:          # HUB_140K_AG: same tolerance as the Prio check (was 1e-12: a trailer arriving as a bay frees could miss the ranking)
                    i_ = order_arr[ap[0]]; heapq.heappush(yard, (key[i_], i_)); ap[0] += 1
                if ap[0] < nR:
                    x = arrR[order_arr[ap[0]]]
                    if x not in wake_set:
                        wake_set.add(x); push_b(x, 1)

            def sched_emit(b):
                arm = b // bpa
                if paused[arm]:
                    pend[b] = True; return
                y = actp[b] + 1.0 / rate[b]
                yscd[b] = y; pend[b] = False
                push_b(float(clocks[arm].clk(y)), 0, b, ver[b])

            def set_rate(b, r, t):
                if abs(rate[b] - r) < 1e-12:
                    return
                arm = b // bpa
                if busy[b] >= 0 and not paused[arm] and not pend[b]:
                    a_now = float(clocks[arm].act(t))
                    done = (a_now - actp[b]) * rate[b]
                    done = 0.0 if done < 0 else (1.0 if done > 1 else done)
                    rate[b] = r; ver[b] += 1
                    actp[b] = a_now - done / r                       # virtual start of the parcel in progress: next release = now + (1 - done) / r
                    sched_emit(b)
                else:
                    rate[b] = r

            def release_helper(h, t, why=""):
                p_ = helping[h]
                if p_ < 0:
                    return
                helping[h] = -1
                if helped_by[p_] == h:
                    helped_by[p_] = -1
                    if busy[p_] >= 0 and rate[p_] > Uu:
                        set_rate(p_, Uu, t); ev.append(("ISM2", t, p_, Uu, h, why))
                home_at[h] = t + WALK

            def soft_cap(t):
                ev.append(("SIR1", t, occ, sum(1 for h in range(nb) if helping[h] >= 0)))
                for h in range(nb):
                    if helping[h] >= 0:
                        release_helper(h, t, "SIR1")

            def crew_check(t):
                if not crew_on or capblock[0] or yard:
                    return
                for h in range(nb):
                    if busy[h] >= 0 or helping[h] >= 0 or free_at[h] > t + 1e-9 or home_at[h] > t + 1e-9:
                        continue
                    p_ = partner[h]
                    if bpa > 2:                                  # HUB_140K_AG: 5 bays per arm -> the idle crew goes to the busy, unhelped bay of its own arm
                        a0 = (h // bpa) * bpa                    # with the most parcels left (ties: the nearest bay); was the one other bay of the arm
                        cands = [b2 for b2 in range(a0, a0 + bpa) if b2 != h and busy[b2] >= 0 and helped_by[b2] < 0 and loadR[busy[b2]] - k_em[b2] > 30]
                        p_ = max(cands, key=lambda b2: (loadR[busy[b2]] - k_em[b2], -abs(b2 - h), -b2)) if cands else -1
                    if p_ < 0:
                        continue
                    if busy[p_] >= 0 and helped_by[p_] < 0 and loadR[busy[p_]] - k_em[p_] > 30:
                        helping[h] = p_; helped_by[p_] = h; tok[0] += 1
                        bcnt[0] += 1; heapq.heappush(bayheap, (t + WALK, 2, bcnt[0], p_, h))

            def try_start(t):
                admit(t)
                while yard:
                    best = None; wk = INF
                    for b in range(nb):
                        if busy[b] >= 0:
                            continue
                        sb = open_at(b, max(t, free_at[b]))
                        if sb <= t + 1e-12:
                            if best is None or (assigned_b[b], b) < best:
                                best = (assigned_b[b], b)
                        elif sb < wk:
                            wk = sb
                    if best is None:
                        if wk < INF and wk not in wake_set:
                            wake_set.add(wk); push_b(wk, 1)
                        break
                    b = best[1]
                    _, i = heapq.heappop(yard)
                    s0 = t
                    if helping[b] >= 0:
                        release_helper(b, t, "own bay")          # its crew walks back from the other bay
                        s0 = t + WALK
                    elif home_at[b] > t:
                        s0 = home_at[b]
                    busy[b] = i; k_em[b] = 0; st_i[i] = s0; sel_i[i] = t; bay_i[i] = b; assigned_b[b] += loadR[i]; hq[0] += 1
                    rate[b] = Uu; actp[b] = float(clocks[b // bpa].act(s0))
                    sched_emit(b)
                crew_check(t)

            def bay_step():
                t, kind, _, b, v = heapq.heappop(bayheap)
                if kind == 1:
                    wake_set.discard(t); try_start(t); return
                if kind == 2:                                   # a helper crew v reaches bay b
                    if helping[v] == b and helped_by[b] == v and busy[b] >= 0 and not capblock[0]:
                        set_rate(b, Uu * FAC, t); ev.append(("ISM2", t, b, Uu * FAC, v, "crew joins"))
                    elif helping[v] == b:
                        helping[v] = -1; helped_by[b] = -1 if helped_by[b] == v else helped_by[b]; home_at[v] = t + WALK
                    return
                if v != ver[b]:
                    return
                i = busy[b]; k = k_em[b]; p = ioff[i] + k
                arm = b // bpa
                actp[b] = yscd[b]
                emit_l[p] = t; ta_ = t + din_bay[b] / v_arm
                t_a_l[p] = ta_; in_l[p] = arm; din_l[p] = din_bay[b]; path_l[p] = path[arm][oa_l[p]]
                heapq.heappush(arrq, (ta_, p))
                k_em[b] = k + 1
                if k + 1 >= loadR[i]:
                    en_i[i] = t; busy[b] = -1; free_at[b] = t + CO
                    h = helped_by[b]
                    if h >= 0:
                        helped_by[b] = -1; helping[h] = -1; home_at[h] = t + WALK
                        ev.append(("ISM2", t, b, Uu, h, "trailer done"))
                    rate[b] = Uu
                    try_start(t)
                    if free_at[b] not in wake_set:
                        wake_set.add(free_at[b]); push_b(free_at[b], 1)
                else:
                    sched_emit(b)
        try_start(0.0)
    while arrq or heap or bayheap or (dyn and hq[0] < nR):
        ta = arrq[0][0] if arrq else INF
        tb_ = bayheap[0][0] if bayheap else INF
        if tb_ <= ta and (not heap or tb_ <= heap[0][0]):
            bay_step()
        elif heap and heap[0][0] <= ta:
            t, _, p = heapq.heappop(heap); t_last[0] = t
            k = k_l[p]; b = ob_l[p]; s = st_l[p]
            advance(b, t)
            if use_alt and mv[p] < MAXMV and not cut_l[p]:
                direct = t >= dock_l[k] and s <= osl[k]
                refused = (not direct) and ((floor[b] >= F and flr[p] >= R) or (H > 0 and floor[b] >= H))        # would go to the overflow floor, or the floor is at its hard limit
                strag = DSR4 and 0 <= s < osl[k] and relsd[k * MS + s]                                            # DSR4: its stage was passed by a stage release (SAME_RULES_B: was D6)
                if refused or strag or not proj_ok(k, s, t + dout_l[p] / v_arm, b):
                    got = pick_alt(p, t, k)
                    if strag:
                        cnt_ag["dsr4_alt" if (got is not None and got != "wait") else "dsr4_kept"] += 1
                        if got == "wait":
                            got = None
                        ev.append(("STRAG", t, k, s, got[0] if got is not None else -1))
                    if got == "wait" and rot[p] < ALAPS:
                        rot[p] += 1; passes[p] += 1                             # ride the loop until the alternate bay is assigned
                        cnt += 1
                        heapq.heappush(heap, (t + lap, cnt, p))
                        continue
                    if got is not None and got != "wait":
                        kk, b2, s2, hop = got
                        tot[k * MS + s] -= 1; commit[k] -= 1
                        if osl[k] >= 0 and osl[k] < nst_l[k] and arr[k * MS + osl[k]] == tot[k * MS + osl[k]]:
                            cascade(k, b, t)                                   # the primary's stage is complete without this parcel
                        tot[kk * MS + s2] += 1; commit[kk] += 1
                        a2 = b2 // BPO
                        if path_l[p] + hop >= Lm - 1e-9:
                            passes[p] += 1                                      # it passes its entry point once more on the way to the other arm
                        path_l[p] = float(path[in_l[p], a2])
                        k_l[p] = kk; ob_l[p] = b2; st_l[p] = s2; dout_l[p] = float(d_out_bay[b2]); mv[p] += 1; flr[p] = 0
                        cnt += 1
                        heapq.heappush(heap, (t + hop / v_loop, cnt, p))
                        continue
            if cut_l[p]:                                     # ROAD CLOSED: its stop is cut from this trailer: it waits on the floor until the cut-off and is never loaded
                if t >= lim_l[k]:
                    accept = True; fl = 0                        # after the cut-off: missed the bay, like any late parcel
                elif floor[b] < F:
                    accept = True; fl = 1; floor[b] += 1; cutfl[k] += 1
                elif flr[p] >= R and (H <= 0 or floor[b] < H or flr[p] >= 150):
                    accept = True; fl = 2; floor[b] += 1; cutfl[k] += 1
                    if H > 0 and floor[b] >= H:
                        forced[0] += 1
                else:
                    accept = False
            elif t >= dock_l[k] and s <= osl[k]:               # docked and this stage is being loaded
                accept = True; fl = 0
            elif floor[b] < F:                               # not docked yet, or waiting for its stage: wait on the floor
                accept = True; fl = 1
                stg[k * MS + s] += 1; floor[b] += 1
            elif flr[p] >= R and (H <= 0 or floor[b] < H or flr[p] >= 150):      # overflow floor (at the hard limit the parcel keeps riding the loop; after 150 laps it is forced on)
                accept = True; fl = 2
                if H > 0 and floor[b] >= H:
                    forced[0] += 1
                stg[k * MS + s] += 1; floor[b] += 1
            else:
                accept = False
            if accept:
                if floor[b] > floor_peak[b]:
                    floor_peak[b] = floor[b]
                if AG:                                       # what Sorting tells Dispatch about the bay floors (SDM4 at 90%, DSM3 when full)
                    if not st90[b] and floor[b] >= 0.9 * F:
                        st90[b] = True; ev.append(("SDM4", t, b, floor[b], cur_k[b]))
                    elif st90[b] and floor[b] < 0.8 * F:
                        st90[b] = False
                    if not stF[b] and floor[b] >= F:
                        stF[b] = True; ev.append(("DSM3", t, b, floor[b], cur_k[b]))
                    elif stF[b] and floor[b] < 0.9 * F:
                        stF[b] = False
                flag[p] = fl
                texit[p] = t
                tbay[p] = t + dout_l[p] / v_arm
                occ -= 1
                if capblock[0] and occ < RESUME:
                    capblock[0] = False; ev.append(("SIM1", t, occ))
                if not cut_l[p]:
                    arr[k * MS + s] += 1
                if r_fl > 0:
                    q = fq[b] - r_fl * (tbay[p] - fq_t[b]); fq[b] = (q if q > 0 else 0.0) + 1.0; fq_t[b] = tbay[p]
                if fl == 0 and not cut_l[p]:
                    release(k, 1, tbay[p])
                if not cut_l[p] and t >= dock_l[k] and s == osl[k] and arr[k * MS + s] == tot[k * MS + s]:
                    cascade(k, b, tbay[p])
                while waitq and occ < C:
                    p2 = waitq.popleft(); j2 = in_l[p2]; wqn[j2] -= 1
                    if j2 < 2 and pw_open[j2] is not None and wqn[j2] < B:
                        pauses.append((j2, pw_open[j2], t)); pw_open[j2] = None             # the arm has room again: unloading resumes
                        if dyn:
                            wins[j2].append((round(pauses[-1][1], 6), round(t, 6))); clocks[j2] = ArmClock(wins[j2]); paused[j2] = False
                            for b_ in range(j2 * bpa, (j2 + 1) * bpa):
                                if busy[b_] >= 0 and pend[b_]:
                                    sched_emit(b_)
                    enter(p2, t)
            else:
                passes[p] += 1; flr[p] += 1
                cnt += 1
                heapq.heappush(heap, (t + lap, cnt, p))
        else:
            if not arrq:
                raise RuntimeError("inbound bays: no event left but trailers are still waiting (closed bays that never reopen?)")
            _, p = heapq.heappop(arrq)
            if occ < C and not waitq:
                enter(p, ta)
            else:
                waitq.append(p)
                j2 = in_l[p]; wqn[j2] += 1
                if j2 < 2 and bp and pw_open[j2] is None and wqn[j2] >= B:
                    pw_open[j2] = ta                                                         # the arm conveyor is full: unloading at its bays pauses
                    if dyn:
                        paused[j2] = True
                        for b_ in range(j2 * bpa, (j2 + 1) * bpa):
                            ver[b_] += 1                                                    # the release that was due is cancelled; it is rescheduled when the pause ends
                            if busy[b_] >= 0:
                                pend[b_] = True
                if len(waitq) > mq_max:
                    mq_max = len(waitq)
    for j2 in (0, 1):
        if pw_open[j2] is not None:
            pauses.append((j2, pw_open[j2], max(t_last[0], pw_open[j2])))
    if dyn:
        t_a = np.array(t_a_l, dtype=float); in_arm = np.array(in_l, dtype=np.int8)
    to = np.array(topen).reshape(ntr, MS)
    seen = ~np.isnan(to[:, 0])                               # the dock was handled while the run was going
    to = np.where(np.isnan(to), np.where(seen[:, None], lim[:, None], dock[:, None]), to)
    to[~seen, 0] = dock[~seen]                               # a trailer none of whose parcels came after the dock: everything opened at the dock
    k_fin = np.array(k_l, dtype=np.int32); ob_fin = np.array(ob_l, dtype=int); st_fin = np.array(st_l, dtype=np.int64)
    path_fin = path[in_arm, out_arm[k_fin]]
    t_free = t_a + path_fin / v_loop + d_out_bay[ob_fin] / v_arm       # delay-free arrival at the bay of the trailer the parcel finally went to
    res = {"t_a": t_a, "t_free": t_free, "entry": np.array(entry), "t_exit": np.array(texit), "t_bay": np.array(tbay),
           "forced_hard": forced[0], "passes": np.array(passes, dtype=np.int16), "floor_flag": np.array(flag, dtype=np.int8), "ob": ob_fin,
           "loop_occ_max": occ_max, "merge_queue_max": mq_max, "floor_peak": floor_peak, "pauses": pauses,
           "emit": np.array(emit_l, dtype=float), "in_arm": np.array(in_l, dtype=np.int8), "d_in": np.array(din_l, dtype=float),
           "inb": ({"start": np.array(st_i), "end": np.array(en_i), "bay": np.array(bay_i, dtype=int), "pauses": {j: list(w) for j, w in enumerate(wins) if w}} if dyn else None),
           "stage": st_fin, "MS": MS, "t_open": to, "k": k_fin, "moves": np.array(mv, dtype=np.int8), "rot": np.array(rot, dtype=np.int16)}
    if AG:
        res["ag"] = dict(cnt_ag, relsd=np.array(relsd).reshape(ntr, MS))
        if dyn and pol.get("prio") is not None:
            res["inb"]["selected"] = np.array(sel_i)
    res["t_floor"] = floor_times(hc, res["t_bay"], res["ob"])
    return res


def floor_times(hc: SortingConfig, tbay, ob):
    """Conveyor end -> bay floor. One worker per outbound bay takes parcels off the arm at hc.floor_rate parcels/min, first come first served.
    Returns the time each parcel is on the floor (= t_bay when floor_rate is 0)."""
    out = np.array(tbay, dtype=float)
    r = hc.floor_rate
    if r <= 0:
        return out
    ob = np.asarray(ob)
    for b in np.unique(ob):
        idx = np.flatnonzero(ob == b)
        o = idx[np.argsort(np.round(out[idx], 7), kind="stable")]          # ties (to 1e-7 min) keep the parcel order, so the dashboard replay sorts the same way
        j = np.arange(len(o))
        out[o] = (j + 1) / r + np.maximum.accumulate(tbay[o] - j / r)
    return out


def load_times(hc: SortingConfig, P: dict, S: dict, win: pd.DataFrame, pol=None):
    """When every parcel is loaded. One loader per outbound bay loads stage after stage at hc.load_rate parcels/min (0 = instant);
    a stage starts when it is open and the previous stage is fully loaded. Parcels after the cut-off (U - close) are never loaded.
    pol given (agentic workflow): sockets 6 and 7, see load_times_agentic."""
    if pol is not None and pol.get("agentic_load"):
        return load_times_agentic(hc, P, S, win, pol)
    k = P["out_truck"]; tb = S["t_floor"]; st = S["stage"]; MS = S["MS"]; ntr = len(win)
    lim = win["U_min"].to_numpy(dtype=float) - hc.close_min
    dock = win["dock_min"].to_numpy(dtype=float)
    ok = tb <= lim[k]
    if "cut" in P:
        ok = ok & ~np.asarray(P["cut"], dtype=bool)          # ROAD CLOSED: a parcel whose stop is cut from its trailer is never loaded
    comp = np.full(len(k), np.nan)
    start = np.full((ntr, MS), np.nan)
    idx = np.flatnonzero(ok)
    o = idx[np.lexsort((tb[idx], st[idx], k[idx]))]
    ks, ss = k[o], st[o]
    cut = np.flatnonzero((np.diff(ks) != 0) | (np.diff(ss) != 0)) + 1
    bounds = np.concatenate(([0], cut, [len(o)]))
    fin = dock.copy()                                        # when the loader of each trailer is free again
    r = hc.load_rate
    for a, b in zip(bounds[:-1], bounds[1:]):
        kk, s = int(ks[a]), int(ss[a]); g = o[a:b]
        s0 = max(S["t_open"][kk, s], fin[kk])
        start[kk, s] = s0
        av = np.maximum(tb[g], s0)
        if r > 0:
            j = np.arange(len(g))
            c = (j + 1) / r + np.maximum.accumulate(av - j / r)
        else:
            c = av
        comp[g] = c
        fin[kk] = c[-1]
    avail = np.maximum(tb, np.where(np.isnan(start[k, st]), tb, start[k, st]))
    seq_wait = np.where(ok, np.maximum(0.0, avail - np.maximum(tb, dock[k])), 0.0)       # waited on the floor for its stop's turn (beyond arrival / dock)
    return {"comp": comp, "start": start, "ok": ok, "seq_wait": seq_wait}


def load_times_agentic(hc: SortingConfig, P: dict, S: dict, win: pd.DataFrame, pol: dict):
    """Agentic loading. SOCKET 6 (D6): a parcel can be loaded once its stage is open (a stage opens when the one before it is complete at the bay,
    or when Dispatch released it because the loader stood idle); among the parcels that can go, the loader takes the lowest stage first (LIFO wherever
    it can). SOCKET 7 (D4): during Dispatch's helper windows an idle loader from another door of the same arm helps: factor x load_rate.
    Parcels after the cut-off (U - close) are never loaded."""
    k = P["out_truck"]; tb = S["t_floor"]; st = S["stage"]; MS = S["MS"]; ntr = len(win)
    lim = win["U_min"].to_numpy(dtype=float) - hc.close_min
    dock = win["dock_min"].to_numpy(dtype=float)
    ok = tb <= lim[k]
    if "cut" in P:
        ok = ok & ~np.asarray(P["cut"], dtype=bool)
    comp = np.full(len(k), np.nan); sstart = np.full(len(k), np.nan)
    start = np.full((ntr, MS), np.nan)
    r = float(hc.load_rate); fac = float(pol.get("help_factor", 1.8)); hw = pol.get("help_win") or {}
    topen = S["t_open"]
    idx_all = np.flatnonzero(ok)
    av_all = np.maximum(tb, topen[k, st])
    by_k = pd.Series(idx_all).groupby(k[idx_all]).apply(list).to_dict() if len(idx_all) else {}
    rel = S["ag"]["relsd"] if "ag" in S else np.zeros((ntr, MS), dtype=bool)     # stages Dispatch passed (D6): the next stage may load before they are complete
    for kk, idx in by_k.items():
        idx = np.array(idx); av = av_all[idx]; o = np.argsort(av, kind="stable"); idx = idx[o]; av = av[o]
        wins = sorted(hw.get(int(kk), []))
        t = float(dock[kk]); j = 0; n = len(idx); heap = []; wi = 0
        rem = np.bincount(st[idx], minlength=MS)                                   # parcels of every stage not loaded yet
        while j < n or heap:
            while j < n and av[j] <= t + 1e-12:
                heapq.heappush(heap, (int(st[idx[j]]), float(av[j]), int(idx[j]))); j += 1
            if not heap:
                t = float(av[j]); continue
            s_ = heap[0][0]
            if any(rem[s2] > 0 and not rel[kk, s2] for s2 in range(s_)):           # LIFO: an earlier stage is not loaded yet and was not released
                if j >= n:
                    raise RuntimeError("agentic loader: a stage waits for parcels that never come")
                t = max(t, float(av[j])); continue
            s_, _, x = heapq.heappop(heap)
            rem[s_] -= 1
            while wi < len(wins) and wins[wi][1] <= t:
                wi += 1
            rr = r * (fac if (wi < len(wins) and wins[wi][0] <= t < wins[wi][1]) else 1.0)
            sstart[x] = t
            if np.isnan(start[kk, s_]):
                start[kk, s_] = t
            t = t + (1.0 / rr if rr > 0 else 0.0)
            comp[x] = t
    seq_wait = np.where(ok, np.maximum(0.0, np.where(np.isnan(sstart), tb, sstart) - np.maximum(tb, dock[k])), 0.0)
    return {"comp": comp, "start": start, "ok": ok, "seq_wait": seq_wait}


def out_of_order(P: dict, S: dict, L: dict) -> np.ndarray:
    """Parcels loaded after a parcel of a later stage on the same trailer (the LIFO order broken by a stage release)."""
    ok = L["ok"]; idx = np.flatnonzero(ok)
    if not len(idx):
        return np.zeros(0, dtype=int)
    df = pd.DataFrame({"i": idx, "k": P["out_truck"][idx], "s": S["stage"][idx], "c": L["comp"][idx]}).sort_values(["k", "c"])
    later_min = df.groupby(["k", "s"])["c"].min()
    bad = []
    for (kk, s_), g in df.groupby(["k", "s"]):
        later = later_min.loc[kk]
        lm = later[later.index > s_]
        if len(lm):
            m = float(lm.min()); bad.extend(g["i"][g["c"] > m + 1e-9].tolist())
    return np.array(bad, dtype=int)


def lifo_order_ok(P: dict, S: dict, L: dict) -> bool:
    """Every parcel of stage s is loaded before any parcel of stage s + 1, on every trailer."""
    if S["MS"] < 2:
        return True
    ok = L["ok"]; k = P["out_truck"][ok]
    d = pd.DataFrame({"k": k, "st": S["stage"][ok], "c": L["comp"][ok]}).groupby(["k", "st"])["c"].agg(["min", "max"]).unstack()
    for s in range(S["MS"] - 1):
        m = d[("max", s)].notna() & d[("min", s + 1)].notna()
        if not bool((d[("max", s)][m] <= d[("min", s + 1)][m] + 1e-9).all()):
            return False
    return True


# ----------------------------------------------------------------------------------------------
# 4. OUTCOMES PER OUTBOUND TRAILER
# ----------------------------------------------------------------------------------------------
def truck_outcomes(hc: SortingConfig, P: dict, S: dict, win: pd.DataFrame, trk: pd.DataFrame, L: dict):
    k = P["out_truck"]; ntr = len(win); ix = range(ntr)
    Pm = win["P_min"].to_numpy(dtype=float); Um = win["U_min"].to_numpy(dtype=float)
    tb, comp = S["t_floor"], L["comp"]
    tf = floor_times(hc, S["t_free"], S["ob"])                # the same trip with no sorting delay, through the same bay-floor worker
    lim = Um[k] - hc.close_min
    ok = tb <= lim
    okf = tf <= lim
    notdone = ok & (comp > Um[k] + 1e-9)                     # at the bay in time, but the loader did not finish by U
    cutp = np.asarray(P["cut"], dtype=bool) if "cut" in P else None          # ROAD CLOSED: the parcel's stop is cut from its trailer
    if cutp is not None:
        notdone = notdone & ~cutp
        ok = ok | cutp                                        # counted on its own below, not as 'missed the bay'
        okf = okf | cutp
    left = ~ok | notdone if cutp is None else (~ok | notdone | cutp)
    g = pd.DataFrame({"k": k, "tb": tb}).groupby("k")
    n = g.size().reindex(ix, fill_value=0).to_numpy()
    last = pd.Series(np.where(ok if cutp is None else ok & ~cutp, tb, np.nan)).groupby(k).max().reindex(ix).to_numpy()
    last_load = pd.Series(comp).groupby(k).max().reindex(ix).to_numpy()
    lastf = pd.Series(np.where(okf if cutp is None else okf & ~cutp, tf, np.nan)).groupby(k).max().reindex(ix).to_numpy()
    missed = pd.Series(left).groupby(k).sum().reindex(ix, fill_value=0).to_numpy()
    missed_bay = pd.Series(~ok).groupby(k).sum().reindex(ix, fill_value=0).to_numpy()
    missedf = pd.Series(~okf if cutp is None else (~okf | cutp)).groupby(k).sum().reindex(ix, fill_value=0).to_numpy()
    n_cut = pd.Series(cutp).groupby(k).sum().reindex(ix, fill_value=0).to_numpy() if cutp is not None else None
    last_any = g["tb"].max().reindex(ix).to_numpy()
    ready = np.where(np.isnan(last), Pm, np.fmax(last + hc.close_min, last_load))
    readyf = np.where(np.isnan(lastf), Pm, lastf + hc.close_min)
    full = (n - missed) >= dsp.TRAILER_CAPACITY             # trailer holds its full capacity (it still waits for P unless dispatch.FULL_LEAVES_EARLY)
    fullf = (n - missedf) >= dsp.TRAILER_CAPACITY
    depart = dsp.depart_times(Pm, Um, ready, full)       # Dispatch decides when the trailer leaves
    departf = dsp.depart_times(Pm, Um, readyf, fullf)
    dockm = win["dock_min"].to_numpy(dtype=float)
    depart = np.maximum(depart, np.minimum(dockm, Um)); departf = np.maximum(departf, np.minimum(dockm, Um))      # a trailer cannot leave before it has docked (only matters when its bay was closed)
    sw = L["seq_wait"]
    waited = pd.Series(sw > 1e-9).groupby(k).sum().reindex(ix, fill_value=0).to_numpy()
    wmean = pd.Series(np.where(sw > 1e-9, sw, np.nan)).groupby(k).mean().reindex(ix).fillna(0).to_numpy()
    routes = [[s.strip() for s in str(r).split(">")] for r in trk["route_stops"]]
    order_txt = [" > ".join(reversed(r)) if hc.lifo else "as they arrive" for r in routes]
    out = pd.DataFrame({
        "truck_id": win["truck_id"], "route": win["route"], "load_order": order_txt, "bay": win["bay"], "arm": (win["bay"] - 1) // hc.bays_per_out_arm + 1,   # HUB_140K_SORT (was // 3)
        "planned_load": win["planned_load"], "parcels_sorted_to_trailer": n,
        "dock_min": win["dock_min"], "P_min": Pm, "needed_by_min": win["needed_by_min"], "U_min": Um,
        "last_parcel_at_bay_min": np.round(last_any, 2),
        "slack_to_needed_by_min": np.round(win["needed_by_min"].to_numpy() - last_any, 2),
        "last_parcel_loaded_min": np.round(last_load, 2),
        "loading_after_last_parcel_min": np.round(last_load - last, 2),
        "parcels_waited_for_stop_turn": waited, "mean_wait_for_stop_turn_min": np.round(wmean, 2),
        "full_trailer": full, "depart_min": np.round(depart, 2), "held_min": np.round(depart - Pm, 2),
        "held_if_no_sorting_delay_min": np.round(departf - Pm, 2),
        "held_caused_by_sorting_min": np.round(depart - departf, 2),
        "parcels_left_behind": missed, "left_behind_missed_the_bay": missed_bay, "left_behind_not_loaded_by_U": missed - missed_bay - (n_cut if n_cut is not None else 0),
        "parcels_left_behind_if_no_sorting_delay": missedf,
    })
    if n_cut is not None:                                      # ROAD CLOSED: parcels left at the bay because their stop is cut from this trailer
        out.insert(out.columns.get_loc("left_behind_not_loaded_by_U") + 1, "left_behind_stop_cut_by_road", n_cut)
    if "k_plan" in P:                                          # parcels Sorting re-routed: out of the trailer the plan chose, into another trip's trailer
        kp = P["k_plan"]; mvd = kp != k
        out.insert(out.columns.get_loc("parcels_sorted_to_trailer") + 1, "rerouted_in", np.bincount(k[mvd], minlength=ntr))
        out.insert(out.columns.get_loc("rerouted_in") + 1, "rerouted_out", np.bincount(kp[mvd], minlength=ntr))
    out["P"] = out["P_min"].map(bm_clock); out["depart"] = out["depart_min"].map(bm_clock); out["dock"] = out["dock_min"].map(bm_clock)
    if "dock_plan_min" in win:                                 # outbound bay closures: the trailer waited in the yard for its bay
        i0 = out.columns.get_loc("dock") + 1
        out.insert(i0, "dock_planned", win["dock_plan_min"].map(bm_clock).to_numpy())
        out.insert(i0 + 1, "yard_wait_for_bay_min", np.round(win["dock_wait_min"].to_numpy(), 1))
        out.insert(i0 + 2, "could_not_dock_in_time", win["no_dock"].to_numpy())
    out["status"] = np.select([out["parcels_left_behind"] > 0, out["held_min"] > 1e-6, out["held_min"] < -1e-6], ["leaves at U, parcels left behind", "held for parcels", "left early, full"], "on time")
    return out


def bm_clock(m):
    m = int(round(float(m) + 360)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def piece_table(hc: SortingConfig, P: dict, S: dict, win: pd.DataFrame, asg: pd.DataFrame, inb: pd.DataFrame, types):
    NT = len(types)                                                               # HUB_140K_SORT (was 6)
    key = P["trailer"].astype(np.int64) * NT + P["type"]
    df = pd.DataFrame({"key": key, "k": P["out_truck"], "tb": S["t_bay"], "delay": S["t_bay"] - S["t_free"]})
    g = df.groupby(["key", "k"]).agg(parcels=("tb", "size"), last_parcel_at_bay_min=("tb", "max"), worst_sort_delay_min=("delay", "max")).reset_index()
    ids = inb["truck_id"].to_numpy()
    g["group_id"] = [f"{ids[int(x) // NT]}-{types[int(x) % NT]}" for x in g["key"]]
    g["truck_id"] = win["truck_id"].to_numpy()[g["k"].to_numpy()]
    g["needed_by_min"] = win["needed_by_min"].to_numpy()[g["k"].to_numpy()]
    g["slack_to_needed_by_min"] = (g["needed_by_min"] - g["last_parcel_at_bay_min"]).round(2)
    g["last_parcel_at_bay"] = g["last_parcel_at_bay_min"].map(bm_clock)
    g["needed_by"] = g["needed_by_min"].map(bm_clock)
    g["worst_sort_delay_min"] = g["worst_sort_delay_min"].round(2)
    g["last_parcel_at_bay_min"] = g["last_parcel_at_bay_min"].round(2)
    return g[["group_id", "truck_id", "parcels", "last_parcel_at_bay", "needed_by", "slack_to_needed_by_min", "worst_sort_delay_min",
              "last_parcel_at_bay_min", "needed_by_min"]]


# ----------------------------------------------------------------------------------------------
# 5. MISSED-PARCEL STAGING AREA (two boxes beside the loop)
# ----------------------------------------------------------------------------------------------
def missed_mask(hc: SortingConfig, P: dict, S: dict, win: pd.DataFrame, L: dict):
    """True for every parcel that is left behind: not at the bay by U - close, or at the bay but not loaded by U."""
    k = P["out_truck"]
    Um = win["U_min"].to_numpy(dtype=float)
    lim = Um[k] - hc.close_min
    ok = S["t_floor"] <= lim
    notdone = ok & (L["comp"] > Um[k] + 1e-9)
    if "cut" in P:                                             # ROAD CLOSED: a parcel whose stop is cut from its trailer is left behind
        return ~ok | notdone | np.asarray(P["cut"], dtype=bool)
    return ~ok | notdone


def _box_release(t_in, dock, prio, gap):
    """One staging box puts one parcel on the loop every `gap` minutes. A parcel can go once it is in the box AND the trailer Dispatch gave it
    has docked. Whoever can go and has the highest priority (shift it was missed in, then the earlier dock, then the order of the miss) goes first."""
    import heapq
    n = len(t_in)
    out = np.empty(n)
    if n == 0:
        return out
    a = np.maximum(t_in, dock)
    order = np.argsort(a, kind="stable")
    ptr = 0; heap = []; t = -1e18
    while ptr < n or heap:
        if not heap:
            t = max(t, a[order[ptr]])
        while ptr < n and a[order[ptr]] <= t + 1e-12:
            i = order[ptr]; heapq.heappush(heap, (prio[i, 0], prio[i, 1], prio[i, 2], i)); ptr += 1
        i = heapq.heappop(heap)[3]
        out[i] = t; t += gap
    return out


def staging_release(hc: SortingConfig, box, t_in, dock, prio):
    """Which box every staged parcel goes to, when it is put on the loop, and whether it fits (box capacity hc.stage_box_cap).
    A parcel goes to the box next to the arm of the bay it was missed at; if that box is full at that moment it goes to the OTHER box;
    if both are full it OVERFLOWS: it goes into the box beside its arm anyway and the box holds more than its capacity (hc.stage_overflow, default).
    With hc.stage_overflow off it is NOT placed instead (it needs a backup truck). Returns (release time, placed, box used, overflow flag).
    Occupancy depends on the release times, which depend on who is in the box, so this settles by repetition."""
    pref = np.asarray(box).astype(int); t_in = np.asarray(t_in, dtype=float); dock = np.asarray(dock, dtype=float); prio = np.asarray(prio)
    n = len(pref); gap = 1.0 / hc.stage_rate; cap = hc.stage_box_cap; ovf = bool(hc.stage_overflow)
    cur = pref.copy(); placed = np.ones(n, dtype=bool)
    order = np.argsort(t_in, kind="stable")

    def releases(cur, placed):
        t_rel = np.full(n, np.nan)
        for b in (0, 1):
            ix = np.flatnonzero((cur == b) & placed)
            t_rel[ix] = _box_release(t_in[ix], dock[ix], prio[ix], gap)
        return t_rel

    t_rel = releases(cur, placed)
    for _ in range(8):
        rel = [np.sort(t_rel[(cur == b) & placed]) for b in (0, 1)]
        entered = [0, 0]; new = cur.copy(); newp = np.ones(n, dtype=bool)
        for i in order:
            for b in (int(pref[i]), 1 - int(pref[i])):
                if entered[b] - np.searchsorted(rel[b], t_in[i], side="right") < cap:
                    new[i] = b; entered[b] += 1; break
            else:
                new[i] = pref[i]
                if ovf:
                    entered[int(pref[i])] += 1                     # overflow: it goes in anyway
                else:
                    newp[i] = False
        same = (new == cur).all() and (newp == placed).all()
        cur, placed = new, newp
        t_rel = releases(cur, placed)
        if same:
            break
    # final true check with the releases of exactly these parcels: who is above the capacity when entering is an overflow parcel (or, without overflow, not placed)
    rel = [np.sort(t_rel[(cur == b) & placed]) for b in (0, 1)]
    entered = [0, 0]; drop = np.zeros(n, dtype=bool); over = np.zeros(n, dtype=bool)
    for i in order:
        if not placed[i]:
            continue
        b = int(cur[i])
        if entered[b] - np.searchsorted(rel[b], t_in[i], side="right") < cap:
            entered[b] += 1
        elif ovf:
            entered[b] += 1; over[i] = True
        else:
            drop[i] = True
    if drop.any():
        placed = placed & ~drop
        t_rel = releases(cur, placed)
    t_rel[~placed] = np.nan
    return t_rel, placed, cur, over


def staged_parcels(hc: SortingConfig, rel_t, box, target, typ, grp, n_in, orig=None):
    """Build the parcels that come out of the staging boxes. They are put on the loop by a box at stage_rate parcels/min, in unbroken runs;
    every run is one 'pseudo inbound trailer' (so the dashboard can replay it): start s0, parcel k leaves the box at s0 + (k + 1) / rate, no arm to ride.
    Returns (parcel arrays, table of runs). The pseudo trailer ids start at n_in."""
    rate = hc.stage_rate
    order = np.lexsort((np.arange(len(rel_t)), rel_t, box))
    cols = {k: [] for k in ("trailer", "type", "out_truck", "emit", "in_arm", "d_in", "grp", "mv0", "orig_P")}
    orig = np.full(len(rel_t), np.nan) if orig is None else np.asarray(orig, dtype=float)   # HUB_140K_AG: planned departure P of the parcel's FIRST trip
    runs = []; src = []
    prev_b = None; prev_t = None; cur = None
    for i in order:
        b = int(box[i]); t = float(rel_t[i])
        if cur is None or b != prev_b or abs(t - prev_t - 1.0 / rate) > 1e-6:
            cur = {"box": b, "s0": t - 1.0 / rate, "n": 0}; runs.append(cur)
        k = cur["n"]; cur["n"] += 1
        cols["trailer"].append(n_in + len(runs) - 1); cols["type"].append(int(typ[i])); cols["out_truck"].append(int(target[i]))
        cols["emit"].append(cur["s0"] + (k + 1) / rate); cols["in_arm"].append(2 + b); cols["d_in"].append(0.0)
        cols["grp"].append(int(grp[i])); cols["mv0"].append(hc.alt_max_moves); cols["orig_P"].append(float(orig[i]))
        src.append(int(i))
        prev_b, prev_t = b, t
    dt = {"trailer": np.int32, "type": np.int8, "out_truck": np.int32, "emit": float, "in_arm": np.int8, "d_in": float, "grp": np.int64, "mv0": np.int8, "orig_P": float}
    arr = {k: np.array(v, dtype=dt[k]) for k, v in cols.items()}
    runs_df = pd.DataFrame({"box": [r["box"] for r in runs], "start_min": [r["s0"] for r in runs], "parcels": [r["n"] for r in runs]})
    return arr, runs_df, np.array(src, dtype=int)
