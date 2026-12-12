# Slack_new: hub slack sized from measured run data

Folder: `DEMHS\HUB\Slack_new` (a copy of `HUB\hub - inbound delay`). The original folder is unchanged.
Date: 2026-12-04. Changed files: `load_planning.py`, `dispatch.py`, and the three plan inputs in `inputs\` (rebuilt with `--replan`).
Every changed line in the code is marked `SLACK_NEW` with the old value, so `grep SLACK_NEW *.py` lists them all.

## 1. Why (context)

The professor asked us to size the hub's slack properly instead of using fixed guesses. The old plan used a planned hub time of 105 min. That figure sets every due time and the time each parcel is planned to reach its outbound door:

- due time = scheduled inbound arrival + hub time + drive time to the destination + 180 min promise slack
- planned "ready at the door" = arrival + hub time - load-and-close allowance (old: 105 - 15 = 90)
- a planned trip may leave no earlier than ready at the door + load-and-close allowance

We measured every stage of the hub in the runs of the old plan (cases C1 and C2, seed 583, 7 days, 503 inbound trailers, 303 outbound trailers) and compared each one with its allowance:

| Stage | Old allowance (min) | Measured 95th percentile, C1 / C2 (min) | Verdict |
|---|---|---|---|
| Yard wait for an inbound bay | 25 | 36.0 / 36.5 | Too low. The 25 came from an older bay model without the 10-min changeover. |
| Unload a trailer (600 parcels at 10/min) | 60 | 60 / 60 | OK |
| Conveyors, loop, discharge to the outbound bay | 4.1 | 4.8 / 4.8 | Slightly low |
| Arrival to last parcel at the outbound bay | 90 | 98.5 / 100.1 | 9% of parcels later than planned |
| Last parcel at the bay to trailer loaded and closed | 15 | 74.5 / 76.7 | Far too low: 251 of 303 trailers needed more than 15 min |
| Hold window P to U (Dispatch) | 30 | used in full by 27 / 65 trailers | Spent on finishing loading, not on waiting for late parcels |
| Promise slack inside the due time | 180 | plan leaves 30 to 120 min margin to due | OK: equals the longest gap between two trips to one destination (3.0 h for A, C, E) |

So the outbound loading stage uses most of the slack, not inbound. Loading is slow because the load order is last stop first: parcels for the first stop wait for their turn (46 min on average in C1), and a 1,000-parcel trailer needs 83 min at the 12 parcels/min loader. In the old plan 6,063 of C1's 6,530 missed parcels were at the bay before the cut-off but not loaded by U.

## 2. What changed (code)

### load_planning.py

| Setting | Old | New | Reason |
|---|---|---|---|
| `DueConfig.yard_wait_min` | 25 | 40 | p95 yard wait 36.0 / 36.5 min, rounded up to 40 |
| `DueConfig.extra_laps` | 1 | 2 | conveyor + loop allowance 4.1 -> 5.4 min, above the measured p95 of 4.8 |
| `DueConfig.load_close_min` | 15 | 45 | measured p95 last parcel -> loaded is 75 min; 45 min before P plus the 30-min hold window (P to U) covers 75 |
| `PlanConfig.close` | 15 | 45 | the plan's "last parcel at the door by P - close" must match the allowance above |

Resulting planned hub time: 40 + 60 + 5.4 + 45 = 150.4, rounded up (multiple of 5, as before) to **155 min** (was 105).
Planned ready at the door: arrival + 110 (was 90). Measured p95 arrival to last parcel at the bay was 98.5 to 100.1, so 110 holds.

### dispatch.py

| Where | Old | New | Reason |
|---|---|---|---|
| `inbound_tables` (Inbound_Priority sheet), `planned_ready_at_doors` | arrival + 90 (hard-coded) | arrival + hub time - close (= 110) | follows the hub time instead of a fixed number |
| `read_windows`, `needed_by_min` (hub reports: Pieces, Outbound_Trucks) | P - 15 (hard-coded) | P - PlanConfig.close (= P - 45) | the report's "needed by" now matches the plan |
| Decisions sheet text | - | updated | explains the new values |

### Not changed (on purpose)

- Promise slack 180 min: it equals the longest gap between trips to a destination (3 h), so it is justified as it is.
- Planning buffer beta 30 min and hold limit H 30 min.
- The execution cut-off in Sorting stays U - 15 (`SortingConfig.close_min`), loader speed 12/min, the 10-min inbound changeover, early departure of full trailers (D-6) and next-day staging (D-7). Those belong to other recommendations; keeping them fixed isolates the effect of the slack change.
- `inbound.py`, `sorting.py`, `hub.py`: unchanged.

## 3. Results (C0 to C3, seed 583, 7 days)

Three plans were run through the same unchanged hub (`hub.py`, `sorting.py`, `inbound.py`):

- **Team plan**: the `truck_plan.xlsx` the team built earlier (hub time 105).
- **Replan, old settings**: `--replan` with the old values. This is the control. The optimiser has a time limit, so a replan alone gives a slightly different plan; this row shows how much of the change comes from re-planning and not from the slack.
- **Slack_new**: `--replan` with the new values (hub time 155).

| Case | Plan | Parcel misses | Still outstanding at the end | Missed the bay | At the bay but not loaded by U | Re-routed parcels | Trailers held past P | Full trailers leaving before P | Parcels to the overflow floor |
|---|---|---|---|---|---|---|---|---|---|
| C0 no delays | Team plan | 1,241 | 0 | 0 | 1,241 | 7,074 | 80 | 40 | 28,656 |
| C0 | Replan, old settings | 1,956 | 107 | 0 | 1,956 | 6,825 | 76 | 33 | 27,745 |
| C0 | **Slack_new** | **0** | **0** | 0 | 0 | 6,215 | 6 | 62 | 87,100 |
| C1 normal | Team plan | 6,530 | 754 | 467 | 6,063 | 11,662 | 111 | 35 | 28,736 |
| C1 | Replan, old settings | 5,867 | 393 | 442 | 5,425 | 10,799 | 94 | 34 | 25,729 |
| C1 | **Slack_new** | **731** | **0** | 159 | 572 | 7,362 | 18 | 56 | 82,425 |
| C2 routine delay | Team plan | 23,033 | 3,512 | 3,523 | 19,510 | 26,071 | 162 | 27 | 29,810 |
| C2 | Replan, old settings | 19,400 | 2,053 | 2,969 | 16,431 | 22,929 | 153 | 25 | 26,018 |
| C2 | **Slack_new** | **6,158** | **0** | 674 | 5,484 | 12,583 | 44 | 46 | 72,035 |
| C3 severe (C1 + bay B1 closed 10:00-14:00) | Team plan | 10,593 | 1,822 | 694 | 9,899 | 15,512 | 135 | 28 | 27,812 |
| C3 | Replan, old settings | 10,391 | 1,131 | 658 | 9,733 | 15,337 | 119 | 30 | 24,441 |
| C3 | **Slack_new** | **1,524** | **0** | 164 | 1,360 | 7,956 | 25 | 51 | 77,003 |

Against the control, misses fall by 88% in C1 (5,867 -> 731), 68% in C2 and 85% in C3, and no parcel is left outstanding at the end of any run. Trailers held past P fall from 94 to 18 in C1. All self-checks of the plan and of every hub run passed. The plan keeps 43 trips a day, 6 doors, 1,000 parcels planned per trip at most, L - P >= 30 for every trip.

## 4. What it costs (read before adopting)

1. **The promise to customers is 50 min longer.** Due time = arrival + 155 + drive + 180, so every due time is 50 min later than in the old plan (lead time about 6.1 to 6.9 h instead of 5.3 to 6.1 h). Fewer misses partly come from planning trips later after the parcels arrive. This is the honest trade-off: a promise the hub can keep vs a shorter promise it misses.
2. **Parcels wait longer on the outbound floor.** Trips now leave later relative to the parcels, while the trailer still docks only 120 min before P. Parcels sent to the overflow floor rise from about 26,000 to 72,000 to 87,000 a week (the floor limit is 600 per bay, a placeholder, soft). The floor needs sizing (recommendation S-8), or docking earlier.
3. **More full trailers leave before P** (C1: 34 -> 56), because loading now finishes earlier. Removing early departures (recommendation D-6, in `dispatch.depart_times`) is a separate one-line change, not made here.
4. The load-and-close of 45 min is sized from the old plan's loading behaviour. A later step could size it lower once loading itself is improved (recommendation D-10).

## 5. Files

| File | What |
|---|---|
| `load_planning.py`, `dispatch.py` | the changed code (`SLACK_NEW` markers) |
| `inputs\due_times.xlsx`, `inputs\truck_plan.xlsx` | rebuilt by `python hub.py --replan` with the new values |
| `inputs\due_output\`, `inputs\door_plan.png` | side outputs of the replan (charts, a copy of due times) |
| `inputs\inbound_assignment.xlsx` | unchanged. Its `Plan_Link` and `Truck_Priority` sheets still describe the OLD plan (ready = arrival + 90); the hub does not read them. Use `truck_plan.xlsx` -> `Inbound_Priority` for the new plan |
| `outputs\C0` .. `outputs\C3` | hub results and dashboards with the new plan |
| `planning_tools\run_c0.py` | runs the no-delay case C0 (hub.py offers only C1 to C3) |
| `slack_comparison.csv` | the table in section 3, plus p95 loading and yard numbers |

Known label left over: the `Checks` sheet of `truck_plan.xlsx` reads "at the door + 15 min" for one check; the check itself used 45 (the code label is fixed for the next replan).

## 6. How to run

From `DEMHS\HUB\Slack_new` in a terminal (Python with numpy, pandas, openpyxl, matplotlib):

1. `python hub.py --case C1` (or C2, C3). Results go to `outputs\C1\`. A run takes a minute or two and reuses the rebuilt plan.
2. `python planning_tools\run_c0.py` for the no-delay case C0 -> `outputs\C0\`.
3. Only if you change a slack value again: `python hub.py --replan --case C1` (about 15 min, also needs scipy and highspy). It overwrites `inputs\due_times.xlsx` and `inputs\truck_plan.xlsx`.

Browser dashboard: the hub dashboard opens by itself after each run. With `--no-open`, or to look at the results already in the folder, double-click `outputs\C1\hub_dashboard.html` (whole hub, with C1 / C2 / C3 buttons) or `outputs\C1\inbound_dashboard.html` (inbound bays only) and it opens in your browser.

