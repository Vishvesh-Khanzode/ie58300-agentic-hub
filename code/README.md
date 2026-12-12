# code/

All the model code. Run it from the top of the repository, for example `python code/hub.py --case C2 --preset agentic`.

## Files

| File or folder | What it does |
|---|---|
| `hub.py` | The run driver. Reads the settings, the inbound file and the truck plan, applies the case, runs the chosen workflow, and writes every output of one run. `python code/hub.py --help` lists all options. |
| `settings.py` | Presets (`conventional`, `agentic`, `own-rules`, `sanity`, plus the earlier `agentic-replay` and `same-rules`), the switches (one per part of the agentic workflow) and the weights. |
| `settings_overflow10.json` | Example settings file: the agentic preset with the overflow weight 10 instead of 4 (the sensitivity run). |
| `inbound.py` | Inbound trucks and bays: the inbound model, the yard, unloading at 15 parcels/min, the bay log. |
| `inbound_prio.py` | Inbound's yard order (Prio): every time a bay frees up, the truck whose parcels are needed first goes next. The same rule in both workflows. |
| `sorting.py` | The play: inbound bays, arms, the loop, the door floors and, in the agentic workflow, the doors, the loaders and Dispatch's live decisions, all in one event loop. Also the loaders of the conventional workflow and the trailer outcomes. |
| `load_planning.py` | Load Planning: due times and the trip plan (which trailer takes which parcels). Used only to re-make `data/truck_plan.xlsx`. |
| `dispatch.py` | Dispatch's plan-time rules: doors, dock times, P, L and U, and the conventional rule for missed parcels. |
| `make_plan_inputs.py` | Links the inbound file to the plan (Plan_Link and Truck_Priority sheets). |
| `same_rules.py` | The earlier run B (conventional engine plus Dispatch's own rules). Kept to re-make the earlier results. |
| `paths.py` | Where the data and the outputs are (relative to the repository). |
| `agents/` | The agentic workflow: `policy.py` (runs the live play and writes the logs), `live_math.py` (the formulas: door worker, loader projection, hold value), `dispatch_agent.py` (Dispatch's constants, D5 booking, the U limit), `inbound_agent.py` (Prio keys, crew help), `messages.py` (the 32 messages and the log for the agent pages), `bus.py`, `ids.py` (codes and names of messages, requests, decisions). |
| `scenarios/` | The ten cases: inbound delay (C1, C2), bay closure (BC1), demand variation (D1 to D3), road closure (R1 to R3). |
| `dashboard/` | Every page: `build_index.py` (results home page, run pages, paper tables), `hub_page.py` (hub replay dashboard per run), `kpi_page.py` (KPI page), `agent_page.py` (agent communication page), `kpi_extra.py` (the three added measures), `run_files.py` (run information, checks, trailer data). |
| `planning_tools/` | Helper scripts: `test_no_lookahead.py` (the no-look-ahead and same-result test), `compare_runs.py` (are two run folders identical?), and the scripts used while building the plan and the cases. |
| `VERSION` | The code version printed on every page. |

## How the workflows map to the code

**Conventional** (`--preset conventional`) runs the original code path, unchanged. The decisions are fixed rules. Each trailer leaves at `min(max(P, ready), U)`. Here "ready" is 15 minutes after its last in-time parcel reached the door floor, or the moment that parcel is loaded if later. It is computed after the play, so the rule knows which parcel is the last one. That is the conventional engine's perfect-foresight departure, kept so the conventional numbers stay identical to the frozen version.

**Agentic** (`--preset agentic`) runs one live play of the week (`agents/policy.py: run_live`). Inside `sorting.py: simulate_sorting`, the blocks marked `LIVE_BUILD` add these parts:

- The door table (dock, limit, cut-off, state).
- One door worker and one loader per door, parcel by parcel.
- A door clock that ticks every minute.
- Dispatch's live decisions:
  - D1: dock early, or hand over the door.
  - D3: hold past the limit.
  - D4: loader help.
  - D6: the loader moves on to the next station.
- Departures from reports.

Every decision reads only what the agents can see at that minute. The live log is written as the play runs.

**Switches.** Each part has a switch in `settings.py`. Off returns that part to the conventional rule, so the effect of each part can be measured with the same code.

**Missed parcels.** Missed parcels go to the staging box and the week is played again with them until the bookings stop changing (`hub.py: staging_passes`). This is the same in both workflows.
