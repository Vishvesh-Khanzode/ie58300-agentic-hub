# Hub 140k - changes from hub v final (2026-12-06)

Goal: 140,000 parcels a day (about 1 million a week), trailer capacity unchanged (inbound K = 600, outbound 1,200, plan limit 1,140).
Base: `HUB\hub v final\hub` (copied, not changed). Every changed line in the code is marked `HUB_140K` and shows the old value.
Sizing follows Lobo's "Hub Expansion Options" rules; 140k sits between his Level 3 (118k) and Level 4 (197k).

## Run

From `C:\Users\menka\Desktop\DEMHS\HUB\hub 140k\hub`:

1. Inbound schedule: `python inbound.py --days 7 --seed 42 --out inputs` (the 30-day file: `--days 30 --out inputs_30d`; days 1-7 are identical)
2. Load plan + dispatch plan: `python make_plan_inputs.py` (about 15 min; needs `pip install scipy highspy`). It re-adds Plan_Link / Truck_Priority to the inbound file.
3. Browser page: `python planning_tools/plan_140k_page.py` -> opens `outputs\HUB_140K\plan_140k.html` (day selector, hover on every trailer and door block).

`python hub.py` does NOT run at 140k yet: `sorting.py` is sized for 2 bays per inbound arm and 6 outbound doors (stops with "list index out of range"). See S-12 to S-15 in recommendations-other-functions.md.

## Inbound (inbound.py, ours)

| Setting | Was | Now | Why |
|---|---|---|---|
| `Config.mean_demand` | 39,400/day | 140,000/day (x 3.553, same daily shape) | Eshaan's target |
| `Config.types` | A-F (6) | A-G, I-O (14; no H, H is the hub) | Lobo: 12 at 118k, 16 at 197k |
| `Config.type_prob` | 12 x 6 | 12 x 14: A-F unchanged; new columns follow the A-F patterns shifted in time; each destination about 1/14 | |
| `Config.p_zero` | 6 values | 14 (A-F unchanged, repeated) | |
| `Config.min_trucks / max_trucks` | 5 / 7 | 10 / 30 per 2-h period | per-period demand 9,590-13,870 |
| `capacity_k` | 600 | 600 (unchanged) | trailer capacity kept |
| `BayConfig.unload_rate_U` | 10/min | 15/min | 900/h, inside 700-1,300/h per person (UPS Hodgkins); Lobo Level 3 |
| `BayConfig.bays_per_arm` | 2 (4 bays) | 5 (10 bays) | simulation below |
| `BayConfig.bay_distance_m` / `arm_length_m` | 20, 38 / 48 | 20, 38, 56, 74, 92 / 110 | same 18 m spacing |
| charts | 4 bay colours, 6 type colours | any number | |

Bay sizing (30-day schedule, FCFS, 10-min changeover): U 10 with 12 bays p95 wait 55 min; U 12 with 10 bays 88 min; U 15 with 10 bays 18.5 min (chosen); U 10 with 14 bays 16 min (the alternative without a faster crew).

## Load Planning (load_planning.py, teammates' file: scaling settings only)

- `DESTS` = inbound types (was "ABCDEF"); 8 new stations: G Franklin, I Martinsville, J Greencastle, K Danville, L Crawfordsville, M Lebanon, N Kokomo, O Muncie (28-73 min from the hub).
- `DueConfig.unload_rate_U` 10 -> 15, `inbound_arm_m` 38 -> 92: hub time 155 -> 135 min (unloading 600/15 = 40 min instead of 60), so due times are 20 min earlier.
- `PlanConfig.n_doors` 6 -> 22.
- `load_inputs` reads `len(DESTS) + 1` rows of Travel_Miles (was 7); map colours and legend; check / README texts say n_doors.
- Bug fix in `alternates()`: a group ready 05:00-06:00 has earliest departure 06:45 next day, so a trip leaving 06:00-06:44 needed "+ 2 days" (crashed with StopIteration at 14 destinations).

## Dispatch (dispatch.py, teammates' file: scaling settings only)

- `HOME_DOOR`: A-G -> doors 1-7, I-O -> doors 12-18 (doors 8-11, 19-22 overflow). `ARM`: doors 1-11 arm 1, 12-22 arm 2. Both still ASSUMED (see S-11 / D-9).
- Door busy-share label uses n_doors.

## Results (inputs\, 7-day week, seed 42)

- Inbound: 139,356 parcels/day, 238 trucks/day (584 per truck), busiest hour 11,559 (1.99 x average). Yard wait mean 3.3 min, p95 18.3, max 42; 32% of trailers wait; bays busy 81% incl. changeover. All 9 bay checks pass.
- Load Planning: 155 trips/day (138 direct, 14 two-stop, 3 three-stop), planned limit 1,140 chosen by the team rule, 900 planned parcels per trip, replay 99.80% on time. All checks pass. The optimiser hit its 180 s limit without a lower bound (gap shown as 100%): the plan is the improved start plan. 143 of 316 freight groups only have a late alternate.
- Dispatch: 22 doors, 84 trips on the home door, 66 same arm, 5 other arm; door busy 63.6% (v final 64.7%); no door overlaps; all checks pass.

`hub 140k\_work\src.tgz` is only the transfer copy used to run the optimiser; safe to delete. The old hub v final results in this copy were moved to `outputs\_hub_v_final_results` (they are 39k results).

## Demand spikes D1-D3 (2026-12-07)

Ported from the teammate's `HUB\hub_final_baseline_demand_spikes\hub` (that folder not changed). Old files kept in `archive\pre_demand_spikes_2026-12-07\`.

- `scenarios/demand_mix.py`: the teammate's volume-spike version, with `TYPES` = the 14 destinations (was A-F). Spiking destinations keep the same share: D1 5 of 14 (was 2 of 6), D2 9 of 14 (was 4 of 6), D3 all 14. Factors, spike days, seed 583 and the 600-parcel trailer unchanged. Old mix-reallocation version: `archive/demand_mix_reallocation_v1.py`.
- `scenarios/__init__.py`, `hub.py` (help text only), `dashboard/hub_dashboard_template.html` (labels): the teammate's versions; `__init__` says "x of 14" instead of a hardcoded 6.
- `load_planning.assign_at_arrival`: the teammate's 10-line patch. A spike trailer the plan never saw gets ready = scheduled arrival + planned hub time (`DueConfig().hub_time()`, 135 min at 140k).
- Bug fix, `load_planning.py` (4 lines, `read_alternates`, `assign_at_arrival`, `road_cuts`, `road_closed`): the stop lists were read with `[A-F]`, so G and I-O were dropped. `assign_at_arrival` crashed with KeyError 'G' at 140k before this fix. Now `[A-Z]`.

Test: `python planning_tools/test_demand_spikes_140k.py` (about 1 min; table in `outputs\HUB_140K\demand_spikes_test.csv`). All checks pass.

| Case | Spike day(s) | Parcels in the week | New trailers | Yard wait mean / p95 / max (min) | Late by the plan's rules |
|---|---|---|---|---|---|
| BASE | - | 975,491 | 0 | 3 / 18 / 42 | 1,994 |
| D1 (5 of 14, x1.2-1.4) | 4 | 989,976 (+1.5%) | 33 | 4 / 20 / 40 | 7,756 |
| D2 (9 of 14, x1.6-2.0) | 4 | 1,049,080 (+7.5%, day 4 +58%) | 132 | 75 / 297 / 333 | 221,564 |
| D3 (all 14, x2.2-2.6) | 4, 6 | 1,376,883 (+41%, days 4/6 about +145%) | 677 | 1,022 / 2,534 / 2,622 | 934,856 |

"Late by the plan's rules" counts parcels whose trip arrives after their due time when assign at arrival places them; it does not include yard wait or sorting, so the real effect is larger. The 10 inbound bays absorb D1, D2 backs up about 5.5 h on day 4, D3 swamps the yard. Every spike trailer gets the right ready time.

Known, not changed: even with no spike the plan's rules reproduce the plan's own replay except for 410 of 975,491 parcels that swap between two trailers with the same ready time (tie order), so `same_as_plan` shows False at 140k.

The D cases run end to end only when `hub.py` runs at 140k (sorting limits, S-12 to S-15): `python hub.py --case D1` (D2, D3).
