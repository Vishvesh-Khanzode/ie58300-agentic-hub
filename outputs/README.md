# outputs/

Open **`index.html`** first (double-click; it works offline, no server, no internet). Its four tabs:

- **Results**: the agentic workflow against the Conventional baseline, case by case, on the team's KPIs, and any one measure in full.
- **Effect of each part**: the agentic run of C1, C2, BC1 and D2 with one part switched off at a time.
- **Decisions and KPIs**: every decision and request, how each model takes it (live or a fixed rule), and the KPIs it acts on.
- **Runs and checks**: every run, its checks, and links to its run page and its playback.

**`kpi_dashboard.html`**, the KPI page, shows the team's six KPIs (K1 late departures, K2 inbound hold time, K3 unloading time delay, K4 re-routed parcels, K5 missed parcels, K6 overflow) per case and per day. Its switch picks the Conventional baseline, the Agentic run, the two compared, or the Agentic run compared with the same run with one part switched off.

**`hub_dashboard.html`** plays back the 20 main runs: case buttons at the top, and the **Agent network** switch flips between the Conventional baseline and the Agentic run of the case at the same clock time. It is a playback of finished runs; in the agentic run every decision it shows was taken live, during the run.

## Folders

| Folder | What it holds |
|---|---|
| `conventional/<case>/` | The Conventional baseline, ten cases |
| `agentic/<case>/` | The agentic workflow, ten cases |
| `agentic__no-hold/`, `agentic__no-help/`, `agentic__no-early-dock/`, `agentic__no-requests/`, `agentic__no-reports/`, `agentic__no-refusals/` | The agentic workflow with one part switched off (holding past the limit, loader help, early docking, all requests, shared reports, the refusal rules), on C1, C2, BC1 and D2 |
| `tables/` | The paper's tables as CSV, written by the same script as the pages |
| `logs/` | The console output of every run of `run_all.py` |

## Files in a run folder

| File | What it holds |
|---|---|
| `run.html` | The run page: headline numbers, the requests between agents, the decisions, one trailer from dock to departure, checks and settings |
| `hub_data.js` | The data of this run for the playback page `outputs/hub_dashboard.html`. Main runs only. Git ignores these files because of their size |
| `kpi.json` | The team's six KPIs (K1 to K6), per day |
| `kpi_extra.json` | The added measures: late parcel-minutes at stations, door-floor overflow, decision and request counts |
| `hub_results.xlsx` | Every table of the run: trailers, parcels, floors, staging, checks; agentic runs add the agent log sheets, the Conventional baseline its Dispatch rules |
| `decisions_log.csv` | Agentic only. Every decision as the play took it: time, agent, decision, trailer, choice, the numbers behind it |
| `requests_log.csv` | Agentic only. Every request: time asked, request, from, to, subject, what it asks, answer (yes, partly, no), reason, numbers, time answered |
| `agents.js` | Agentic only. The agents' reports, requests and decisions for the playback page |
| `settings_used.json` | The preset, every switch and weight (agentic) or the rules (conventional), and the seeds |
| `run_info.json` | Case, settings, code version, run time, checks passed |
| `checks.csv` | Every check of the run, passed or not |
| `trailers.js` | Per trailer: dock, P, U, L, departure, parcels, missed, and the parcels reaching the floor and loaded per minute (the drill-down on the run page) |
| `bay_assignment.xlsx`, `*.png` | The inbound bays: truck log, bay summary, hourly unloading, charts |

The runs with one part switched off keep their numbers, logs, checks and run page; their workbooks and charts are left out to keep the folder light (running the case re-makes them).

To rebuild every page from the existing outputs (seconds): `python run_all.py --pages`.
