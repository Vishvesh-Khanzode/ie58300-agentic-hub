# hub master final (2026-12-07)

**Master = hub 140k + Prio as the Inbound baseline rule.** Both sources are untouched:
- `DEMHS\HUB\hub 140k\hub` (140k parcels/day, 14 destinations, 10 inbound bays, U 15, 22 doors, demand spikes D1-D3 at 14 destinations; changes marked `HUB_140K`, log in HUB_140K_CHANGES.md)
- `DEMHS\HUB\hub final baseline - prio\hub` (smaller hub, Prio default; changes marked `PRIO_HOOK`, see PRIO_BASELINE.md)

Inbound rule: **I1 Prio is binding** (default). FCFS = conventional comparison (`--inbound-rule fcfs`).

## How it was merged
The two folders differ only in the Prio hook, so the merge is clean (checked file by file against the teammate's
hub_final_baseline_demand_spikes, which both started from):

| File | Taken from |
|---|---|
| everything else (inbound.py sizing, load_planning, dispatch, scenarios, inputs, inputs_30d, dashboard, docs) | hub 140k |
| `hub.py`, `sorting.py` | prio (140k never changed them; only diff is the PRIO_HOOK lines) |
| `inbound.py` | 140k + the 4 PRIO_HOOK hunks from prio (BayConfig.rule/plan_path, simulate_bays dispatches on rule, FCFS check skipped under Prio, rule label). Pre-merge file: archive/master_merge_2026-12-07/inbound_140k_before_prio.py |
| `inbound_prio.py`, `PRIO_BASELINE.md`, `planning_tools/run_all_rules.py`, `planning_tools/compare_rules.py` | prio (inbound_prio reads destinations from the plan and the trailer type_ columns, so it works with 14 destinations unchanged) |

New in master (Inbound only):
- `planning_tools/plan_140k_page.py`: `--inbound-rule prio|fcfs` (default prio). Prio -> outputs/HUB_140K/plan_140k.html, FCFS -> outputs/HUB_140K_fcfs/plan_140k.html.
- `planning_tools/inbound_rules_140k.py`: Inbound yard, Prio vs FCFS, every case that touches the inbound bays (BASE, C1, C2, BC1, D1-D3) -> outputs/HUB_140K/inbound_prio_vs_fcfs.csv.

No change to Sorting, Load Planning or Dispatch beyond what the two sources already had.

## What runs and what does not
- **2026-12-08: fixed.** Sorting and the dashboards are now sized for 140k (10 inbound bays, 22 doors, 14 destinations, one 300 m loop); `python hub.py --case <any case>` runs end to end with every check passing. See SORTING_140K_CHANGES.md. The two lines below describe the state before that fix.
- `python hub.py --case BASE` runs the inbound bays (Prio) then **stops in sorting.py** ("list index out of range"): sorting.py still hardcodes 2 inbound bays per arm and 6 doors (recs S-12..S-15, LP-14, D-13 in recommendations-other-functions.md). Not fixed here (outside Inbound scope). So no hub_dashboard.html, no missed-parcel KPI at 140k yet.
- Runs: the Inbound yard under both rules, the 140k plan browser page, test_demand_spikes_140k.py.

## Results: Inbound yard at 140k, 7 days, 10 bays, U 15 (inbound_rules_140k.py)
"Late" = parcels on trailers whose unloading ends after the trailer's needed-by score (U - 15 of the outbound trailers its parcels
are planned on). Inbound-only proxy for missed parcels; ignores sorting time and arm pauses.

| Case | Rule | Trailers | Wait mean | p95 | max | Late trailers | Late parcels |
|---|---|---|---|---|---|---|---|
| BASE | Prio | 1,668 | 3.3 | 20.0 | 65.0 | 0 | 0 |
| BASE | FCFS | 1,668 | 3.3 | 18.3 | 41.8 | 0 | 0 |
| C1 | Prio | 1,668 | 3.3 | 18.7 | 77.2 | 0 | 0 |
| C1 | FCFS | 1,668 | 3.3 | 18.0 | 40.4 | 0 | 0 |
| C2 | Prio | 1,668 | 3.2 | 18.1 | 64.0 | 0 | 0 |
| C2 | FCFS | 1,668 | 3.2 | 17.6 | 37.5 | 0 | 0 |
| BC1 | Prio | 1,668 | 3.5 | 20.4 | 65.0 | 0 | 0 |
| BC1 | FCFS | 1,668 | 3.5 | 18.8 | 41.8 | 0 | 0 |
| D1 | Prio | 1,701 | 3.9 | 22.8 | 65.0 | 0 | 0 |
| D1 | FCFS | 1,701 | 3.9 | 19.5 | 40.4 | 0 | 0 |
| D2 | Prio | 1,800 | 74.8 | 298.8 | 381.4 | 354 | 207,228 |
| D2 | FCFS | 1,800 | 74.8 | 297.0 | 333.2 | 355 | 208,020 |
| D3 | Prio | 2,345 | 1,022 | 2,525 | 2,695 | 1,563 | 923,247 |
| D3 | FCFS | 2,345 | 1,022 | 2,534 | 2,622 | 1,557 | 919,605 |

Reading: mean wait is the same (Prio only reorders). With 10 bays the yard is rarely long enough for order to matter, and the
140k plan gives 135 min hub time, so no trailer is late at the inbound bays in BASE/C/BC1/D1 under either rule. Prio moves some
low-urgency trailers back (max wait +23 to +37 min). D2/D3 overload the yard; the rules are within 0.5% of each other
(same pattern as the smaller hub: Prio still serves trailers that are already too late). The hub-level effect (missed parcels)
needs sorting.py at 140k.

## Run steps (Windows, from the hub folder)
```
cd "C:\Users\menka\Desktop\DEMHS\HUB\hub master final\hub"
python planning_tools\inbound_rules_140k.py                  # Prio vs FCFS table, ~2 min
python planning_tools\plan_140k_page.py                      # Prio baseline, opens the browser page
python planning_tools\plan_140k_page.py --inbound-rule fcfs  # FCFS comparison page
python planning_tools\test_demand_spikes_140k.py             # D1-D3 checks at 140k (FCFS yard, as in hub 140k)
```
Open the browser view by hand: double-click `outputs\HUB_140K\plan_140k.html` (Prio) or `outputs\HUB_140K_fcfs\plan_140k.html`
(FCFS), or `start "" "C:\Users\menka\Desktop\DEMHS\HUB\hub master final\hub\outputs\HUB_140K\plan_140k.html"`.
Once sorting.py is resized: `python hub.py --case BASE` (Prio -> outputs\BASE\hub_dashboard.html) and
`python hub.py --case BASE --inbound-rule fcfs` (-> outputs_fcfs\BASE\hub_dashboard.html).
