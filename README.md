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

**Hub replay dashboard.** One page, **`outputs/hub_dashboard.html`**, replays every main run: pick the case with the buttons at the top, and flip the **Agent network** switch between the conventional and the agentic run of that case (same clock time). Each run's data is a file `hub_data.js` in its run folder (6 to 25 MB); the page loads it when its case is picked. Every `hub.py` run of the conventional or agentic preset writes its `hub_data.js` and updates the page, and opens it at that case. The data files are too large for a light git repository, so `.gitignore` leaves them out of git; the zip has them, and anyone can re-make one by running its case.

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

| What | Time |
|---|---|
| One case (BASE, C1, C2, BC1, D1, R1 to R3), either workflow | about 0.6 to 1.5 min |
| D2 or D3, either workflow | about 3.2 to 7.2 min, about 1 GB of memory |
| `python run_all.py --heavy-parallel` (43 runs, two at a time) | 47 min (measured); about an hour without `--heavy-parallel` |
| `python run_all.py --pages` | a few seconds |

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

Missed parcels over the week (parcels left behind by their trailer, all journeys), and two costs. The full table is on the results home page and in `outputs/tables/`.

| Case | Conventional | Agentic | Late parcel-minutes at stations, conventional / agentic | Trailers leaving after P, conventional / agentic |
|---|---|---|---|---|
| BASE | 0 | 0 | 113,632 / 39,416 | 4 / 3 |
| C1 | 838 | 0 | 1,308,206 / 43,261 | 8 / 6 |
| C2 | 8,110 | 27 | 9,242,105 / 58,596 | 90 / 18 |
| BC1 | 3,456 | 1,611 | 3,392,457 / 549,852 | 10 / 8 |
| D1 | 0 | 0 | 295,190 / 50,376 | 3 / 2 |
| D2 | 128,725 | 26,641 | 134,295,180 / 78,077,184 | 185 / 158 |
| D3 | 111,246 | 22,738 | 37,233,893 / 26,120,316 | 289 / 225 |
| R1 | 0 | 0 | 113,632 / 39,416 | 4 / 3 |
| R2 | 412 | 412 | 674,718 / 195,340 | 4 / 3 |
| R3 | 1,252 | 1,252 | 1,730,647 / 388,862 | 4 / 3 |

Earlier results for reference (not live): old run B (own rules, no talking) and the replay with hindsight are in `outputs/tables/earlier_results_old_run_B_and_replay.csv`.

**What to note when reading these numbers:**

- **Effect of each part (missed parcels added when the part is switched off):**
  - C2: holding (D3) +305, the requests +254, shared reports +268.
  - D2: holding +29,802, the requests +75,732, shared reports +29,493.
  - BC1: early docking (D1) +860, the requests +1,254.
  - Loader help (D4) changes little: only +498 in D2, because the loader now moves on by itself (D6).
  - Early docking cuts the door-floor overflow by about 95% in every case.
- **Costs that got worse:**
  - Inbound yard wait rises by about 1 minute per truck in every case except D2 and D3, because a helper crew walks back to its own bay before the next truck can start.
  - In D3, more parcels are more than a day late with agentic (4,917 against 2,673), even though far fewer parcels are missed.
  - In the demand spikes, trailers spend more minutes past P (D2: +91%, D3: +23%): holding past the limit trades minutes for parcels. Fewer trailers leave late, though.
- **Chains of holds appear in the demand spikes.** In D2, 52 of the 95 trailers held past their limit were followed at the same door by another held trailer; in D3, 49 of 113.
- **Road closures (R2, R3) are not changed by the agents.** Those parcels are cut from their trip by the closed road, which Dispatch cannot undo.
- **Staging passes.** The conventional D2 and D3 runs reach the limit of 12 staging passes without settling. The frozen version does the same, since its results are identical. See `docs/checks.md`.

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

## Putting it on GitHub

The folder is already a git repository. The code is committed, and the final code version is tagged `v1.0-final`. The outputs are not committed yet. To publish:

```
git add -A && git commit -m "outputs of the final runs"
git remote add origin <your GitHub repository URL>
git push -u origin main --tags
```

`.gitignore` leaves out the hub replay data (`outputs/*/*/hub_data.js`), so no file pushed is larger than 50 MB. To publish the replay, zip `outputs/*/*/hub_data.js` and attach the zip to a release; unzipped next to `outputs/hub_dashboard.html`, the page shows every run.
