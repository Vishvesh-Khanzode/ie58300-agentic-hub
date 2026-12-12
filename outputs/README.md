# outputs/

Open **`index.html`** first (double-click; it works offline). It answers five questions:

- Is agentic better than conventional, case by case?
- Which part made the difference?
- What did it cost?
- What happened in each run?
- Can the numbers be trusted?

The three other pages at this level:

| Page | What it shows |
|---|---|
| `hub_dashboard.html` | The hub replay: one page for all 20 main runs. Case buttons at the top; the **Agent network** switch flips between the conventional and the agentic run of the case |
| `kpi_dashboard.html` | The six KPIs, case by case, conventional and agentic side by side |
| `agent_communication.html` | Every message, request and decision of the agentic runs |

## Folders

| Folder | What it holds |
|---|---|
| `conventional/<case>/` | Conventional workflow, ten cases |
| `agentic/<case>/` | Agentic workflow (live, final), ten cases |
| `agentic__no-hold/`, `agentic__no-help/`, `agentic__no-early-dock/`, `agentic__no-requests/`, `agentic__no-reports/` | Agentic with one part switched off, on C1, C2, BC1 and D2 (the effect of each part) |
| `sanity/<case>/` | The agentic engine with every decision and request off (reports on), on BASE and C2: shows how close the new engine comes to conventional when nothing is decided |
| `agentic__overflow-weight-10/C2/` | Sensitivity run: the door-floor overflow weighed 10 parcel-minutes instead of 4 |
| `earlier_runs/` | Results of earlier versions (old run B; agentic with replay, which used hindsight). Reference only, see its README |
| `tables/` | The paper's tables as CSV, written by the same script as the pages |
| `logs/` | The console output of every run of `run_all.py` |

## Files in every run folder

The side runs (one-off, sanity, sensitivity) keep their numbers, logs, checks and run page. Their workbooks (`hub_results.xlsx`, `bay_assignment.xlsx`), inbound charts and replay data are left out to keep the repository light; running the case re-makes them.


| File | What it holds |
|---|---|
| `run.html` | The run page: headline numbers, the request network, decisions, one trailer from dock to departure, checks and settings |
| `hub_data.js` | The data of this run for the one hub replay dashboard, `outputs/hub_dashboard.html` (inbound bays, loop, doors, trailers; agentic runs also show the agents). Main runs only (conventional and agentic). Git ignores these files because of their size |
| `kpi.json` | The team's six KPIs (K1 to K6), per day; definitions unchanged from the frozen version |
| `kpi_extra.json` | The added measures: late parcel-minutes at stations, door-floor overflow, decision and request counts |
| `hub_results.xlsx` | Every table of the run: trailers, parcels, floors, staging, checks; agentic runs add the agent log sheets |
| `decisions_log.csv` | Agentic only. Every decision as the play took it: time, agent, decision, trailer, choice, the numbers behind it |
| `requests_log.csv` | Agentic only. Every request: time, request, from, to, subject, what it asks, answer (yes, partly, no), reason, numbers, time of the answer |
| `agents.js` | Main agentic runs only. The messages, requests and decisions for the agent communication page |
| `settings_used.json` | The preset, every switch, every weight and the seeds this run used |
| `run_info.json` | Case, settings, code version, run time, checks passed |
| `checks.csv` | Every check of the run, passed or not |
| `trailers.js` | Per trailer: dock, P, U, L, departure, parcels, missed, and the parcels reaching the floor and loaded per minute (the drill-down on the run page) |
| `bay_assignment.xlsx`, `*.png` | The inbound bays: truck log, bay summary, hourly unloading, charts |

The KPI page (`kpi_dashboard.html`) and the agent communication page (`agent_communication.html`) from the team's earlier work are kept and read the same folders.

To rebuild every page from the existing outputs (seconds): `python code/dashboard/build_index.py` (or `python run_all.py --pages`).
