# code/

All the model code. Run it from the top of the repository, for example `python code/hub.py --case C2 --preset agentic`.

## Files

| File or folder | What it does |
|---|---|
| `hub.py` | The run driver. Reads the settings, the inbound file and the truck plan, applies the case, runs the chosen model, and writes every output of one run. `python code/hub.py --help` lists all options. |
| `settings.py` | The two presets (`conventional`, `agentic`), the switches of the agentic workflow (one per part), the weights, and the runs with one part switched off. |
| `same_rules.py` | The Conventional baseline's Dispatch rules (1 same-day trips for missed parcels, 2 limit U without the P + 30 cap, 3 a full trailer leaves when full, 6 the loader moves on) and their checks. |
| `settings_overflow10.json` | Example settings file: the agentic preset with the overflow weight 10 instead of 4 (a sensitivity run). |
| `inbound.py` | Inbound trucks and bays: the inbound model, the yard, unloading at 15 parcels/min, the bay log. |
| `inbound_prio.py` | Inbound's yard order (Prio): every time a bay frees up, the truck whose parcels are needed first goes next. The same rule in both models. |
| `sorting.py` | The play: inbound bays, arms, the loop, the door floors and, in the agentic workflow, the doors, the loaders, Dispatch's live decisions and the refusal rules of Inbound, Sorting and Load, all in one event loop. Also the loaders of the Conventional baseline and the trailer outcomes. |
| `load_planning.py` | Load Planning: due times and the trip plan (which trailer takes which parcels). Used only to re-make `data/truck_plan.xlsx`. |
| `dispatch.py` | Dispatch's plan-time rules: doors, dock times, P, L and U. |
| `make_plan_inputs.py` | Links the inbound file to the plan (Plan_Link and Truck_Priority sheets). |
| `paths.py` | Where the data and the outputs are (relative to the repository). |
| `agents/` | The agentic workflow: `policy.py` (runs the live play and writes the logs), `live_math.py` (the formulas: door worker, loader projection, hold value), `dispatch_agent.py` (Dispatch's shared values, D5's booking rule, the U limit), `inbound_agent.py` (Prio keys, crew help), `messages.py` (the agents' reports and the log for the pages), `bus.py`, `ids.py` (codes and names of messages, requests and decisions). |
| `scenarios/` | The ten cases: inbound delay (C1, C2), bay closure (BC1), demand variation (D1 to D3), road closure (R1 to R3). |
| `dashboard/` | Every page: `build_index.py` (results home, run pages, paper tables), `hub_page.py` and `hub_dashboard_template.html` (the hub playback), `results_*` (templates of the results pages), `kpi_page.py` and `kpi_dashboard_template.html` (the team's six KPIs of a run, `kpi.json`, and the KPI page), `kpi_extra.py` (the added measures), `run_files.py` (run information, checks, trailer data). |
| `planning_tools/` | `test_no_lookahead.py` (the no-look-ahead and same-result test), `check_dashboards.py` (the pages show what the model computed), `compare_runs.py` (are two run folders identical?), `verify.py` (independent check of the truck plan), `build_inbound_week.py` (cuts the team's inbound workbook to the planned week). |
| `VERSION` | The code version printed on every page. |

## How the two models map to the code

**Conventional baseline** (`--preset conventional`, `same_rules.py`). Each function decides on its own by fixed rules, with no messages between them. It runs the conventional code path with Dispatch's four own-information rules. A trailer leaves when it is ready (its last parcel loaded) and never after its limit U; "ready" is computed after the play, so the rule knows which parcel is the last one (the conventional departure rule of the team's frozen version, kept unchanged).

**Agentic** (`--preset agentic`, `agents/policy.py: run`) plays the week once. Inside `sorting.py: simulate_sorting`, the blocks after `LIVE = ...` add:

- the door table (dock, limit, cut-off, state), one door worker and one loader per door, a door clock;
- Dispatch's live decisions: D1 dock early or hand the door over, D3 hold past the limit, D4 loader help, D5 missed-parcel trips, D6 the loader moves on;
- Inbound's crew help (I3) and the answers to requests, with the refusal rules: SIR1 (Inbound), DSR4 (Sorting), SLR8 (Load), see `docs/refusal_rules.md`;
- departures from reports: a trailer leaves when its floor is empty, its loader idle and no report shows a parcel still coming before its cut-off.

Every decision reads only what the agents can see at that minute. The live log (`decisions_log.csv`, `requests_log.csv`) is written as the play runs.

**Switches.** Each part of the agentic workflow has a switch in `settings.py`. Off returns that part to the conventional rule, so the effect of each part is measured with the same code.

**Missed parcels.** Missed parcels go to the staging box and the week is played again with them until the bookings stop changing (`hub.py: staging_passes`). This is the same in both models; a missed parcel re-enters only after it was missed, so nothing earlier changes.
