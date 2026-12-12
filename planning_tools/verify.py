"""Independent checks of truck_plan.xlsx against due_times.xlsx (no code shared with the planners)."""
import sys
import numpy as np
import pandas as pd

plan, due = sys.argv[1], sys.argv[2]
DAY = 1440
X = lambda s: pd.read_excel(plan, sheet_name=s)
G = pd.read_excel(due, sheet_name="Group_Due_Times"); G = G[G.day <= 7]
TM = pd.read_excel(due, sheet_name="Travel_Min", index_col=0)
T, P, A, FG, W = X("Trips"), X("Plan"), X("Alternates"), X("Freight_Groups"), X("Dispatch_Windows")
SI, R, IP, DC = X("Sort_Instructions"), X("Replay_Groups"), X("Inbound_Priority"), X("Decisions")
limit = int(X("Design_Choice").query("chosen").planned_limit.iloc[0])
STOP = 15.0
_lc = DC[DC.item == "Load and close"].value.astype(str)
CLOSE = float(_lc.iloc[0].split()[0]) if len(_lc) else 15.0     # planned last parcel at the door CLOSE min before P (Decisions sheet; 15 in version 2, 45 in the final baseline)
res = []
def chk(name, ok, detail=""):
    res.append((name, "PASS" if ok else "FAIL", detail))

def m(c):  # clock 'hh:mm' -> minutes from 06:00 (0..1439)
    h, mi = map(int, c.split(":")); return (h * 60 + mi - 360) % DAY

# 1 loads
load = P.groupby("trip_id").planned_parcels.sum()
chk("Trip loads equal the sum of their planned parcels", (load.reindex(T.trip_id).values == T.planned_load.values).all())
chk(f"No trip over the planned limit {limit}", T.planned_load.max() <= limit, f"max {T.planned_load.max()}")
# 2 design volumes fully planned
q = FG.set_index("fg_id").design_parcels
chk("Every freight group's design parcels are planned", (P.groupby("fg_id").planned_parcels.sum().reindex(q[q > 0].index).fillna(0) == q[q > 0]).all())
# 3 timing recomputed from the travel table
def offset(route, d):
    t, p = 0.0, "H"
    for s in route.split("-"):
        t += TM.loc[p, s]
        if s == d: return t
        t += STOP; p = s
    return np.nan
fgt = FG.set_index("fg_id")
bad_early = bad_late = 0
for r in P.itertuples(index=False):
    f = fgt.loc[r.fg_id]
    w0 = m(f.ready_hour.split("-")[0])
    earliest = w0 + 60 + CLOSE
    due_f = w0 + CLOSE + TM.loc["H", r.destination] + 180
    t = r.t_from_fg_day
    if t < earliest - 1e-6: bad_early += 1
    if t + offset(r.route, r.destination) > due_f - 30 + 1e-6: bad_late += 1
    assert (t % DAY) == m(r.departure)
chk(f"Recomputed: no trip leaves before its freight group is at the door + {CLOSE:g}", bad_early == 0, f"{bad_early} rows")
chk("Recomputed: every planned trip arrives by D - 30", bad_late == 0, f"{bad_late} rows")
# 4 doors
over = 0
for d, g in W.groupby("door"):
    s = np.sort(g.P_min.values % DAY)
    gaps = np.diff(np.r_[s, s[0] + DAY]) if len(s) > 1 else [DAY]
    over += int((np.array(gaps) < 130).sum())
chk("No two trailers at the same door within 130 min (120 docked + 10 changeover) (around the clock)", over == 0, f"{over}")
chk("Doors 1 to 6 only", W.door.between(1, 6).all())
dmap = W.set_index("trip_id").door
chk("Sort instructions use the same doors as the door plan",
    all(dmap[t] == d for t, d in zip(SI.planned1_trip, SI.planned1_door) if isinstance(t, str)))
# 5 replay
chk("Replay covers every parcel of the week once", R.parcels.sum() == G.parcels.sum() and
    (R.groupby("group_id").parcels.sum().reindex(G.group_id).values == G.parcels.values).all(), f"{R.parcels.sum()} vs {G.parcels.sum()}")
chk("Every inbound truck has a priority row", set(IP.truck_id) == set(G.truck_id), f"{IP.truck_id.nunique()} trucks")
# 6 window logic
chk("U never before P and never after L", ((W.U_min >= W.P_min - 1e-6) & (W.U_min <= W.L_min + 1e-6)).all())
chk("L - P at least 30 min", (W.L_min - W.P_min).min() >= 30 - 1e-6, f"min {(W.L_min - W.P_min).min():.1f}")
out = pd.DataFrame(res, columns=["check", "result", "detail"])
print(out.to_string(index=False))
print("ALL PASS" if (out.result == "PASS").all() else "SOME FAILED")
