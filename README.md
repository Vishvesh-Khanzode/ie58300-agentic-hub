# Agentic coordination in a parcel sorting hub (IE 58300 final project)

A discrete-event model of a 140,000-parcel-a-day hub: 10 inbound bays, a 300 m sorting loop and 22 outbound doors serving 155 trips a day. It plays one week under ten operating cases (inbound delays, bay closures, demand spikes, road closures) in two models:

- **Conventional baseline**: each function (Inbound, Sorting, Load Planning, Dispatch) decides on its own by fixed rules, with no messages between them. Dispatch uses four rules that need only its own information.
- **Agentic**: the four functions are agents that share reports, send requests, answer them yes, partly or no, and decide **live**, in one play of the week, from what they can see at that minute (no look-ahead).

Everything below runs on your own computer from this folder. Nothing needs the internet after the packages are installed.

## Folders

```
README.md          this file: setup, commands and settings
CHANGES.md         what changed, version by version
requirements.txt   pinned package versions
run_all.py         every run behind the results, then the results pages (Windows, macOS, Linux)
data/              the input data (inbound week, due times, truck plan) + README
code/              the model, the agents, the cases, the pages + README
outputs/           every run, the results pages, the paper tables + README
docs/              the refusal rules, the checks, design links, earlier notes + README
```

## Get a copy

On this page, click the green **Code** button, then **Download ZIP**, and unzip it. Or, with git installed:

```
git clone https://github.com/Vishvesh-Khanzode/ie58300-agentic-hub.git
cd ie58300-agentic-hub
```

## Setup

Python 3.10 or newer (tested with 3.13). Open a terminal (on Windows, Command Prompt) in the top of this folder and type:

```
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS or Linux
pip install -r requirements.txt
```

(On macOS and Linux the command may be `python3` instead of `python`.)

## Run

```
python code/hub.py --case C2 --preset conventional     # one case, Conventional baseline   -> outputs/conventional/C2/
python code/hub.py --case C2 --preset agentic          # one case, Agentic workflow         -> outputs/agentic/C2/
python run_all.py                                      # every case, both models, and the runs with one part switched off
python run_all.py --only main                          # both models, all ten cases (20 runs)
python run_all.py --pages                              # only rebuild the pages from the existing outputs (seconds)
```

Each run writes `outputs/<preset>/<case>/` and rebuilds the pages. Open **`outputs/index.html`** for the results, **`outputs/kpi_dashboard.html`** for the team's six KPIs per case and per day, and **`outputs/hub_dashboard.html`** to play the runs back (double-click; no server, no internet). Add `--no-open` to stop the browser from opening after a run.

**Playback page on a fresh copy.** The playback data of each run (`hub_data.js`, 6 to 25 MB per run) is too large for this repository, so `outputs/hub_dashboard.html` shows a run only after that run is made on your computer with `python code/hub.py ...` as above (or all 20 with `python run_all.py --only main`). All other pages and every number are already in `outputs/`. How to read the playback page: `docs/Hub_dashboard_guide.pdf`.

**Operating cases** (`--case`):

| Case | What happens |
|---|---|
| `BASE` | The planned week, nothing goes wrong |
| `C1` | Inbound delay, normal operations: 20% of trucks late (exponential, mean 20 min, cap 120) |
| `C2` | Inbound delay, routine variation: 30% of trucks late (mean 45 min, cap 120) |
| `BC1` | Random bay closures: an inbound bay closed 12% of the time and an outbound bay 9% |
| `D1`, `D2`, `D3` | Demand variation: a mild, routine and severe volume spike (D3: on 2 days all 14 destinations x1.3 to 1.5) |
| `R1`, `R2`, `R3` | Road closure: one short closure, routine closures (3 days), daily closures |

**Seeds.** Every random draw has a fixed seed, so the same command gives the same result, and both models see the same late trucks, closures and spikes: `--delay-seed`, `--closure-seed`, `--demand-seed`, `--road-seed` (all 583) and `--seed` (order of parcels inside a truck, 1). Each run writes them to `settings_used.json`.

## Settings

**Presets** (`--preset`, defined in `code/settings.py`): `conventional` and `agentic`. A run of the agentic workflow with one part switched off is named by its folder: `agentic__no-hold`, `agentic__no-help`, `agentic__no-early-dock`, `agentic__no-requests`, `agentic__no-reports`, `agentic__no-refusals` (for example `python code/hub.py --case C2 --preset agentic__no-hold`).

**Switches** of the agentic workflow (`--switch NAME=on|off`, repeatable; `--switch ALL=off` turns all off). Off always means the conventional rule for that part. A switch that needs another switch is turned off with it.

| Switch | Part | Off means |
|---|---|---|
| `reports` | Agents share what they know at the minute | Each agent sees only its own state |
| `SIR1` | Sorting asks Inbound to slow down when the loop is near full | Helper crews stay |
| `SDR3` | Sorting asks Dispatch to dock a trailer early (40% of its parcels sorted) | D1 never fires |
| `DSR4` | Dispatch asks Sorting to send late parcels of a passed station to a backup trip | They stay and load out of order |
| `LDR7_hold` | Load asks Dispatch to hold a trailer past its limit | D3 never fires |
| `LDR7_take` | Load asks Dispatch to take missed parcels on a later trip | Same shift, next day |
| `SLR8` | Sorting asks Load for another trip when a parcel has no backup | No other trip |
| `SIR1_refuse` | Inbound keeps a helper crew when sending it home would make parcels miss | Every helper goes home |
| `DSR4_refuse` | Sorting keeps a late parcel on its own trailer when that costs the trailer nothing | Every late parcel with a backup goes to it |
| `SLR8_refuse` | Load refuses a new trip when the parcel's fallback trip is no worse | Any trip that stops there on time with room |
| `I3_crews` | An idle inbound crew helps a busy bay of its arm | Each bay keeps its crew |
| `D1_free_door`, `D1_handover` | Dock early when the door is free; release a complete trailer to free the door | Dock at the planned time |
| `D3_hold` | Hold a trailer past its limit when the parcels caught are worth more than the lateness caused | Never past the limit |
| `D4_help`, `D4_reports` | A free loader of the same arm helps a trailer at risk (judged from the floor only, or with reports) | One loader per door |
| `D5_same_day` | Missed parcels on the first same-day trip with room | Same shift, next day |
| `D6_move_on` | The loader moves to the next station after 5 idle minutes | Waits for every station |
| `U_no_cap` | Limit U without the P + 30 cap | U keeps the cap |
| `full_leaves_early` | A full trailer leaves when full | Waits for P |

The Conventional baseline has no switches; its Dispatch rules are listed in `code/same_rules.py`.

**Weights** (in `code/settings.py`, in parcel-minutes where they price something): overflow 4 per parcel, helper factor 1.8, walk 3 min, shortest help window 10 min, move-on 5 min, dock trigger 40%, loop soft cap 90%, and the timing of D3 and D4. A settings file changes them without touching the code, for example `python code/hub.py --case C2 --settings code/settings_overflow10.json` (overflow weight 10).

## Run times

Measured on a cloud machine with two cores, two runs at a time; a laptop is similar.

| What | Time |
|---|---|
| One case (BASE, C1, C2, BC1, D1, R1 to R3), either model | about 1 to 1.5 min |
| D2 or D3, either model | about 3 to 7 min, about 1 GB of memory |
| `python run_all.py` (44 runs, two at a time) | about 1 to 1.5 hours |
| `python run_all.py --pages` | a few seconds |

## Every run in the paper

`python run_all.py` makes the main comparison (both models, all ten cases) and the one-off runs on C1, C2, BC1 and D2. The commands below make the other runs reported in the paper. Each writes `outputs/<name>/<case>/` with the run's numbers (`kpi.json`, `run.html`, logs). Runs with `--name` print "No dashboard was written": this only means they are not added to the playback page; the run is complete. On Windows, type the loops in **Command Prompt** (not PowerShell).

**1. One part switched off, on the other six cases** (36 runs, about 1 to 1.5 hours):

```
Windows:
for %c in (BASE D1 D3 R1 R2 R3) do @for %p in (no-hold no-help no-early-dock no-requests no-reports no-refusals) do python code/hub.py --case %c --preset agentic__%p --name agentic__%p --no-open

macOS or Linux:
for c in BASE D1 D3 R1 R2 R3; do for p in no-hold no-help no-early-dock no-requests no-reports no-refusals; do python code/hub.py --case $c --preset agentic__$p --name agentic__$p --no-open; done; done
```

**2. Nine further single switches on C1, C2 and BC1** (paper Table C5; 27 runs, about 30 to 45 minutes):

```
Windows:
for %c in (C1 C2 BC1) do @for %s in (D6_move_on I3_crews DSR4 SLR8 D5_same_day U_no_cap full_leaves_early D4_reports ALL) do python code/hub.py --case %c --preset agentic --switch %s=off --name off_%s --no-open

macOS or Linux:
for c in C1 C2 BC1; do for s in D6_move_on I3_crews DSR4 SLR8 D5_same_day U_no_cap full_leaves_early D4_reports ALL; do python code/hub.py --case $c --preset agentic --switch $s=off --name off_$s --no-open; done; done
```

**3. Three more scenario seeds (101, 202, 303) on C1, C2 and BC1, both models** (18 runs, about 25 minutes):

```
Windows:
for %c in (C1 C2) do @for %s in (101 202 303) do @for %p in (conventional agentic) do python code/hub.py --case %c --preset %p --delay-seed %s --name seed%s_%p --no-open
for %s in (101 202 303) do @for %p in (conventional agentic) do python code/hub.py --case BC1 --preset %p --closure-seed %s --name seed%s_%p --no-open

macOS or Linux:
for c in C1 C2; do for s in 101 202 303; do for p in conventional agentic; do python code/hub.py --case $c --preset $p --delay-seed $s --name seed${s}_$p --no-open; done; done; done
for s in 101 202 303; do for p in conventional agentic; do python code/hub.py --case BC1 --preset $p --closure-seed $s --name seed${s}_$p --no-open; done; done
```

Afterwards, `python run_all.py --pages` rebuilds the results pages from every run folder.

## Where the results are

| What | File |
|---|---|
| Conventional baseline vs Agentic, every case and measure | `outputs/tables/headline_conventional_vs_agentic.csv` (home page, Results) |
| Effect of each part of the agentic workflow | `outputs/tables/effect_of_each_part.csv` (home page, Effect of each part) |
| Demand-variation cases | `outputs/tables/demand_variation_cases.csv` |
| Every run with its settings and checks | `outputs/tables/all_runs.csv` |
| The team's six KPIs (K1 to K6) per case and per day, each model, compared, and with one part off | `outputs/kpi_dashboard.html` (the KPI page), from each run's `kpi.json` |
| A single trailer, request or decision | `run.html`, `decisions_log.csv` and `requests_log.csv` of that run |
| The refusal rules and their formulas | `docs/refusal_rules.md` |

The pages and the tables are written by the same script (`code/dashboard/build_index.py`), so they cannot disagree; `code/planning_tools/check_dashboards.py` checks the playback, the run pages and the KPI page against the model's own numbers.

## Results in short

Conventional baseline / **Agentic**, one week per case. K1 to K6 are the team's six KPIs; the KPI page (`outputs/kpi_dashboard.html`) shows them per day. The full table, with every measure, is on the results home page and in `outputs/tables/`.

| Case | Missed parcels (K5) | More than a day late (K5) | Trailers leaving after P (K1) | Yard hold per truck, min (K2) | Unloading paused, min (K3) | Re-routed parcels (K4) | Staging-box overflow (K6) | Door-floor overflow (added) |
|---|---|---|---|---|---|---|---|---|
| BASE | 0 / **0** | 0 / **0** | 4 / **3** | 3.3 / **4.4** | 1 / **0** | 4,059 / **1,461** | 0 / **0** | 336,676 / **4,452** |
| C1 | 155 / **0** | 0 / **0** | 8 / **7** | 3.3 / **4.4** | 2 / **0** | 4,346 / **1,457** | 0 / **0** | 322,383 / **7,188** |
| C2 | 1,005 / **24** | 0 / **0** | 79 / **20** | 3.2 / **4.3** | 0 / **0** | 5,041 / **4,211** | 0 / **0** | 281,181 / **13,182** |
| BC1 | 3,308 / **1,611** | 0 / **0** | 9 / **8** | 3.5 / **4.5** | 0 / **0** | 7,306 / **3,320** | 0 / **0** | 338,132 / **7,099** |
| D1 | 0 / **0** | 0 / **0** | 3 / **2** | 3.9 / **4.9** | 2 / **0** | 4,048 / **1,170** | 0 / **0** | 351,675 / **5,148** |
| D2 | 61,096 / **26,657** | 16,197 / **13,749** | 151 / **159** | 74.8 / **74.5** | 0 / **0** | 25,767 / **19,351** | 15,721 / **11,758** | 362,830 / **77,406** |
| D3 | 53,120 / **22,754** | 5,739 / **4,917** | 276 / **225** | 91.9 / **91.5** | 0 / **0** | 13,870 / **9,170** | 4,448 / **3,099** | 268,973 / **28,700** |
| R1 | 0 / **0** | 0 / **0** | 4 / **3** | 3.3 / **4.4** | 1 / **0** | 4,059 / **1,461** | 0 / **0** | 336,676 / **4,452** |
| R2 | 412 / **412** | 0 / **0** | 4 / **3** | 3.3 / **4.4** | 1 / **0** | 4,471 / **1,876** | 0 / **0** | 337,240 / **4,899** |
| R3 | 1,252 / **1,252** | 0 / **0** | 4 / **3** | 3.3 / **4.4** | 1 / **0** | 5,311 / **2,716** | 0 / **0** | 338,109 / **5,450** |

## Checks

- Every run prints its checks and writes them to `checks.csv`; the home page shows how many passed. `docs/checks.md` lists every check and what it found.
- The Conventional baseline is the former run B: `python code/planning_tools/compare_runs.py <team build>/outputs/earlier_runs/same-rules/C2 outputs/conventional/C2 --ignore workflow`.
- No look-ahead: `python code/planning_tools/test_no_lookahead.py --repeat` runs agentic C2 as it is and with one inbound truck 90 minutes late, checks that every decision and request before that truck's planned arrival is the same in both runs, and that the same command gives identical results twice (about 3 minutes).
- The pages show what the model computed: `python code/planning_tools/check_dashboards.py` (needs `pip install playwright` and `playwright install chromium`).
- No absolute paths: the code finds `data/` and `outputs/` from its own location (`code/paths.py`).

## Re-making the input data (optional)

Every result was made with the files in `data/` as they are. `python code/hub.py --replan` re-makes the truck plan from the inbound file (about 14 minutes; needs `scipy` and `highspy`, listed as comments in `requirements.txt`). See `data/README.md`.
