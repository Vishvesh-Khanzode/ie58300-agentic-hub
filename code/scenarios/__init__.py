"""
Precomputed scenarios. A scenario is DATA applied to the baseline hub before the run; the hub runs the same way whatever the scenario.

  (none)          BASE: no button selected = the baseline hub with no event at all (the default of hub.py).
  inbound_delay   late inbound trailers (cases C1, C2; the reference file also holds C0 and C3, which are not offered).  Module: scenarios/inbound_delay.py
                  (Inbound's master draw, stand-alone; every workflow gets exactly the same delays).
  bay_closure     random closures of inbound bays (12 % of the 8 days) and outbound bays (9 %), one of each at a time, never together (BC1).
                  Module: scenarios/bay_closure.py
  demand_mix      demand variation: volume spikes per destination on 1-2 random days, normal +-6 % on the rest (D1-D3); extra parcels come
                  on new inbound trailers, fewer parcels come off the last trailers; the plan is not changed.  Module: scenarios/demand_mix.py
  road_closure    a road between two delivery stations is closed for 2 hours, known before the day (R1-R3).  Module: scenarios/road_closure.py

The scenario only says WHEN things happen to the hub (when a trailer is physically at the hub, when a bay is closed, how many parcels of each
destination come). It never decides anything: the hub's operating procedures (hub.py / inbound.py / sorting.py / dispatch.py / load_planning.py: yard for
inbound and outbound bays, loop back-pressure, staging overflow, assign at arrival, ...) are always active, whatever scenario runs. Add the next scenario
as one more module here, one more row in GROUPS and one more branch in `kind`.
"""
from . import inbound_delay as _delay
from . import bay_closure as _closure
from . import demand_mix as _demand
from . import road_closure as _road

BASE = "BASE"          # no scenario selected

# case -> (scenario module or None, short name). The reference files also hold C0 / C3 / D0; they are not offered as scenarios.
CASES = {BASE: (None, "No scenario (baseline)")}
CASES.update({c: (_delay, v["name"]) for c, v in _delay.CASES.items() if c in ("C1", "C2")})
CASES.update({c: (_closure, v["name"]) for c, v in _closure.CASES.items()})
CASES.update({c: (_demand, v["name"]) for c, v in _demand.CASES.items() if c != "D0"})
CASES.update({c: (_road, v["name"]) for c, v in _road.CASES.items() if c != "R0"})
GROUPS = [("inbound_delay", "Inbound delay", ["C1", "C2"]),
          ("bay_closure", "Bay closure", list(_closure.CASES)),
          ("demand_mix", "Demand variation", [c for c in _demand.CASES if c != "D0"]),
          ("road_closure", "Road closure", [c for c in _road.CASES if c != "R0"])]
DEFAULT_CASE = BASE
DEFAULT_SEED = _delay.SEED
DEMAND_SEED = _demand.SEED
ROAD_SEED = _road.SEED


def kind(case: str) -> str:
    m = CASES[case][0]
    return "none" if m is None else "closure" if m is _closure else "demand" if m is _demand else "road" if m is _road else "delay"


def is_demand(case: str) -> bool:
    return kind(case) == "demand"


def apply_case(case: str, cfg, bcfg, trucks, seed: int = DEFAULT_SEED):
    """Returns (trucks as they physically come, the scenario table, inbound closures list). `trucks` is the schedule as inbound.load_inbound() returns it.
    BASE: nothing changes (table None).  Inbound delay: trucks with the ACTUAL arrivals, the delays table.
    Bay closure: trucks on time, the closures table (inbound ones go to bcfg.closures, outbound ones to bcfg.out_closures).
    Demand variation: the trailers as they come (changed counts, new trailers, no late trailers, no closures), and {"periods", "changes", "before", "after", "delays"}.
    Road closure: trucks on time, the road closures table (they go to bcfg.road_closures: [(station a, station b, from, to)])."""
    if case not in CASES:
        raise ValueError(f"unknown case {case!r}; choose one of {', '.join(CASES)}")
    bcfg.closures = []; bcfg.out_closures = []; bcfg.road_closures = []
    k = kind(case)
    if k == "none":
        return trucks, None, []
    if k == "road":
        tab = _road.draw_closures(case, seed)
        bcfg.road_closures = _road.road_closures(tab)
        return trucks, tab, []                                          # the trailers arrive on time; no bay is closed
    if k == "closure":
        tab = _closure.draw_closures(case, seed)
        bcfg.closures = _closure.inbound_closures(tab); bcfg.out_closures = _closure.outbound_closures(tab)
        return trucks, tab, list(bcfg.closures)                      # the trailers arrive on time
    if k == "demand":
        D = _delay.draw_delays(cfg, trucks, "C0", _delay.SEED)          # no late trailers: the same columns as the delay cases, every delay 0
        t0 = _delay.apply_to_trucks(trucks, D)
        periods, changes = _demand.draw_changes(t0, case, seed)
        t = _demand.apply_to_trucks(t0, changes)
        return t, {"periods": periods, "changes": changes, "before": t0, "after": t, "delays": D}, []
    D = _delay.draw_delays(cfg, trucks, case, seed)
    return _delay.apply_to_trucks(trucks, D), D, []


def summary_rows(case: str, table) -> list:
    """The scenario's rows for the SCENARIO block of the Summary sheet (the module decides what they are)."""
    k = kind(case)
    if k == "none":
        return [("  no scenario selected: no late trailer, no closed bay, the parcels are as the plan has them", "")]
    if k == "closure":
        sm = _closure.summary(table)
        return [("  inbound bay closures: events / hours in total / share of the 8 days", f"{sm['inbound']['events']} / {sm['inbound']['minutes'] / 60:.1f} / {sm['inbound']['share']:.1%}"),
                ("  outbound bay closures: events / hours in total / share of the 8 days", f"{sm['outbound']['events']} / {sm['outbound']['minutes'] / 60:.1f} / {sm['outbound']['share']:.1%}"),
                ("  closures (bay, from, to)", _closure.describe_events(table))]
    if k == "demand":
        return _demand.summary_rows(table["periods"], table["changes"], table["before"], table["after"])
    if k == "road":
        return _road.summary_rows(table)
    return _delay.summary_rows(table)


def summary_text(case: str, table) -> str:
    """One console line."""
    k = kind(case)
    if k == "none":
        return "no scenario: the baseline hub"
    if k == "closure":
        return "  ".join(f"{a} {b}" for a, b in _closure.summary(table).items())
    if k == "demand":
        s = _demand.summary(table["periods"], table["changes"], table["before"], table["after"])
        return "  ".join(f"{a} {b}" for a, b in s.items())
    if k == "road":
        return "  ".join(f"{a} {b}" for a, b in _road.summary(table).items()) + "  |  " + _road.describe_events(table)
    return "  ".join(f"{a} {b}" for a, b in _delay.summary(table).items())


def write_tables(case: str, table, out):
    """The scenario's own tables in the case folder: delays.csv, closures.csv, or demand_periods.csv + demand_trailers.csv (BASE: no table)."""
    k = kind(case)
    if k == "closure":
        table.to_csv(out / "closures.csv", index=False)
    elif k == "demand":
        table["periods"].to_csv(out / "demand_periods.csv", index=False)
        table["changes"].to_csv(out / "demand_trailers.csv", index=False)
        table["changes"].attrs["factors"].to_csv(out / "demand_factors.csv", index=False)
    elif k == "road":
        table.to_csv(out / "road_closures.csv", index=False)
    elif k == "delay":
        table.to_csv(out / "delays.csv", index=False)


def describe(case: str) -> str:
    k = kind(case)
    if k == "none":
        return "BASE No scenario: the baseline hub with no late trailer, no closed bay and the parcels as the plan has them"
    if k == "closure":
        v = _closure.CASES[case]
        return (f"{case} {v['name']}: over {_closure.DAYS} days an inbound bay is closed {v['share_in']:.0%} of the time and an outbound bay {v['share_out']:.0%}, "
                f"one of each at a time and never together; every bay is equally likely to be the one closed")
    if k == "demand":
        v = _demand.CASES[case]
        nt = len(_demand.TYPES)                                       # HUB_140K (was 6 hardcoded): 14 destinations
        nd = f"all {nt}" if v["spike_dests"] == nt else f"{v['spike_dests']} of {nt}"
        return (f"{case} {v['name']}: on {v['spike_days']} random day{'s' if v['spike_days'] > 1 else ''} {nd} destinations spike "
                f"(x{v['lo']:g}-{v['hi']:g} each, drawn); every other day and destination varies x0.94-1.06; extra parcels come on new inbound "
                f"trailers in the same 2-hour period; the plan (trips, doors, P, L, U, due times) is not changed")
    if k == "road":
        v = _road.CASES[case]
        return (f"{case} {v['name']}: on {v['days']} day{'s' if v['days'] > 1 else ''} of the week ({'days 1-6' if v['pool'] == 6 else 'every day'}) {v['per_day']} road{'s' if v['per_day'] > 1 else ''} between two stations "
                f"close{'s' if v['per_day'] == 1 else ''} for 2 hours, known before the day (road and start hour drawn at random, busier roads more often); "
                f"a trailer that would drive it cannot reach the stops after it: their parcels go to an alternate trip, else to the staging box (next day)")
    v = _delay.CASES[case]
    return f"{case} {v['name']}: {v['p_late']:.0%} of trailers late, delay exponential with mean {v['mean_min']:g} min (cap {_delay.CAP_MIN:g})"


def catalog():
    """Scenario buttons for the dashboards: [{id, name, cases: [(case, short name, description)]}]. One button per scenario, one sub-button per case.
    BASE (no button selected) is not a button: the dashboards show it as the 'No scenario' chip."""
    return [{"id": gid, "name": name, "cases": [(c, CASES[c][1], describe(c)) for c in cases]} for gid, name, cases in GROUPS]
