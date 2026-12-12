# Agentic coordination in a parcel sorting hub (IE 58300 final project)

A discrete-event model of a 140,000-parcel-a-day hub: 10 inbound bays, a 300 m sorting loop, and 22 outbound doors serving 155 trips a day. It plays one week under ten cases (inbound delays, bay closures, demand spikes, road closures) in two workflows. **Conventional** runs today's rules, each function on its own. **Agentic** has four agents (Inbound, Sorting, Load, Dispatch) that share reports, send requests and decide live, in one play of the week with no look-ahead.

## Setup

Python 3.10 or newer (tested with 3.13).

```
pip install -r requirements.txt
```

## Run

From the top of the repository:

```
python code/hub.py --case C2 --preset conventional      # one case, conventional workflow
python code/hub.py --case C2 --preset agentic           # one case, agentic workflow
python code/hub.py --case C2 --preset agentic --switch D3_hold=off    # one part switched off
python run_all.py                                       # every run behind the results, then the pages
python run_all.py --pages                               # only rebuild the pages from existing outputs
```

Each run writes `outputs/<preset>/<case>/`. Open **`outputs/index.html`** for the results (double-click; no server, no internet).

**Cases** (`--case`): `BASE` (nothing goes wrong), `C1`/`C2` (inbound delays, normal/routine), `BC1` (random inbound and outbound bay closures), `D1`/`D2`/`D3` (demand spike, mild/routine/severe), `R1`/`R2`/`R3` (road closures, one/routine/daily).

**Presets** (`--preset`, defined in `code/settings.py`):

| Preset | What it is |
|---|---|
| `conventional` | Today's rules, unchanged code path; identical results to the team's frozen version |
| `agentic` | The live agentic workflow, every part on |
| `own-rules` | Each agent uses only its own information: reports and requests off |
| `sanity` | The agentic engine with every decision and request off (reports on); should come close to conventional |
| `agentic__no-hold`, `agentic__no-help`, `agentic__no-early-dock`, `agentic__no-requests`, `agentic__no-reports` | Agentic with one part off (the one-off runs) |
| `agentic-replay`, `same-rules` | Earlier versions, kept to re-make earlier results (replay with hindsight; old run B) |

**Switches** (`--switch NAME=on|off`, repeatable; `--switch ALL=off` turns all off). Off always means the conventional rule for that part:

| Switch | Part | Off means |
|---|---|---|
| `reports` | Agents share what they know at the minute | Each agent sees only its own state |
| `SIR1` | Sorting asks Inbound to slow down when the loop is near full | Helper crews stay |
| `SDR3` | Sorting asks Dispatch to dock a trailer early (40% of its parcels sorted) | D1 never fires |
| `DSR4` | Dispatch asks Sorting to send late parcels of a passed station to a backup trip | They stay and load out of order |
| `LDR7_hold` | Load asks Dispatch to hold a trailer past its limit | D3 never fires |
| `LDR7_take` | Load asks Dispatch to take missed parcels on a later trip | Same shift, next day |
| `SLR8` | Sorting asks Load for another trip when a parcel has no backup | No other trip |
| `I3_crews` | An idle inbound crew helps a busy bay of its arm | Each bay keeps its crew |
| `D1_free_door`, `D1_handover` | Dock early when the door is free; release a complete trailer to free the door | Dock at the planned time |
| `D3_hold` | Hold a trailer past its limit when the parcels caught are worth more than the lateness caused | Never past the limit |
| `D4_help`, `D4_reports` | A free loader of the same arm helps a trailer at risk (judged from the floor only, or with reports) | One loader per door |
| `D5_same_day` | Missed parcels on the first same-day trip with room | Same shift, next day |
| `D6_move_on` | The loader moves to the next station after 5 idle minutes | Waits for every station |
| `U_no_cap` | Limit U without the P + 30 cap | U keeps the cap |
| `full_leaves_early` | A full trailer leaves when full | Waits for P |

Weights (overflow 4 parcel-minutes, helper factor 1.8, walk 3 min, move-on 5 min, dock trigger 40%, and the others) are in `code/settings.py`. They can be changed with a settings file: `--settings code/settings_overflow10.json`.

## Run times

Measured on a cloud machine with two cores, two runs at a time. A laptop is similar.

RUN_TIMES_PLACEHOLDER

## Where the paper's numbers come from

| In the paper | File |
|---|---|
| Conventional vs agentic, every case and measure | `outputs/tables/headline_conventional_vs_agentic.csv` (home page, first section) |
| Effect of each part | `outputs/tables/effect_of_each_part.csv` (home page, second section) |
| Earlier results (old run B, replay with hindsight) | `outputs/tables/earlier_results_old_run_B_and_replay.csv` |
| Demand-variation cases | `outputs/tables/demand_variation_cases.csv` |
| Every run with its settings and checks | `outputs/tables/all_runs.csv` |
| A single trailer, a request, a decision | `run.html`, `decisions_log.csv` and `requests_log.csv` of that run |

The pages and the tables are written by the same script (`code/dashboard/build_index.py`), so they cannot disagree.

## Results in short

RESULTS_PLACEHOLDER

## Reproducibility

- Same command, same result. Every random draw (the cases, the order of parcels inside a truck) uses a fixed seed (`--delay-seed`, `--closure-seed`, `--demand-seed`, `--road-seed`, all 583; `--seed 1` for the order of parcels in a truck). Each run writes its seeds to `settings_used.json`.
- The conventional workflow reproduces the team's frozen version exactly (`kpi.json` byte for byte, every sheet of `hub_results.xlsx`), checked on all ten cases.
- Every run prints its checks and writes them to `checks.csv`; the home page shows how many passed.
- No look-ahead: `python code/planning_tools/test_no_lookahead.py --repeat` runs C2 as it is and with one inbound truck 90 minutes late, and checks that every decision and request before the truck's planned arrival is the same in both runs. It also runs the same command twice and checks the results are identical (about 3 minutes).
- No absolute paths: the code finds `data/` and `outputs/` from its own location (`code/paths.py`).

## Repository

```
README.md          this file
CHANGES.md         what changed from the frozen version, step by step
requirements.txt   pinned package versions
run_all.py         every run, then the pages (Windows, macOS, Linux)
data/              the inputs (inbound week, due times, truck plan) + README
code/              the model, the agents, the cases, the pages + README
outputs/           every run, the results pages, the paper tables + README
docs/              design links, a note for teammates, the team's earlier notes + README
```
