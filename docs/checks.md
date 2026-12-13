# Checks of the final build (version 2.0)

**Which code made which run.** Commit `3b4f343` made the ten agentic runs and the 24 one-off runs. Commit `bb2a8ad` made the ten Conventional baseline runs. The model files are the same in both commits. `bb2a8ad` changed only the pages, the documents and one thing in the playback data: the playback now gets the model's exact loading times for both models (see "The playback agrees with the model" below). Each run's `run_info.json` names its commit. Each check below can be re-run with the command shown.

## The Conventional baseline is the former run B, unchanged

Dispatch's rule B was not touched. The ten Conventional baseline runs were compared with run B of the team's build (`ie58300-agentic-hub (1).zip`, folder `outputs/earlier_runs/same-rules/`, which kept only `kpi.json`):

| Case | BASE | C1 | C2 | BC1 | D1 | D2 | D3 | R1 | R2 | R3 |
|---|---|---|---|---|---|---|---|---|---|---|
| `kpi.json` identical to run B | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |

The only difference is the new key `"workflow": "conventional"`, which this build adds.

Command: `python code/planning_tools/compare_runs.py <team build>/outputs/earlier_runs/same-rules/C2 outputs/conventional/C2 --ignore workflow`

**Removing the replay changed nothing in the live agentic run.** After the replay engine and the dropped requests were removed, and before the refusal rules were added, agentic C2 was re-run. Its `kpi.json`, `kpi_extra.json`, `decisions_log.csv` and `requests_log.csv` were byte-identical to the team's build.

## No look-ahead, and the same command gives the same result

`python code/planning_tools/test_no_lookahead.py --repeat` runs agentic C2 twice:

- once as the case is;
- once with inbound truck D04-S1-P1-T02 arriving 90 minutes later than planned (planned arrival day 4, 06:21).

Result:

- **Decisions:** the 594 decisions logged before that truck's planned arrival are identical in both runs.
- **Requests:** the 1,347 requests logged before that arrival are identical in both runs.
- **After the planned arrival** the two logs differ, as they should.
- **Same command twice:** `kpi.json`, `kpi_extra.json`, `decisions_log.csv` and `requests_log.csv` are byte-identical.

Result printed: **PASSED**. This covers the three new refusal rules too: each one decides from what is known at that minute.

## Checks printed with every run

Each run prints its checks at the end, writes them to `checks.csv`, and the results home page counts them ("Runs and checks" tab).

The agentic runs add these checks to the conventional ones:

- One trailer per door: each trailer docks at least 10 minutes after the one before it left.
- No trailer docks at a door while that door is closed.
- A trailer leaves after its limit only with a D3 hold in the log.
- A trailer leaves before P only if full or handed over by D1.
- No trailer leaves after the limit in force.
- Helpers come only from an empty door of the same arm, and are back 3 minutes before that door's next dock.
- Loading is last stop first; the only exceptions are stations D6 passed.
- Every request is answered once, with yes, partly or no.
- Inbound crews help only on their own arm.
- The yard order follows the Prio rule.

The conventional checks themselves: parcels in = parcels out, capacity, loop limit, staging-box rules, and the rest.

**Result: 44 runs; every check passes except one check in two runs.** Both failures are the check "The staging passes settled", in:

- Conventional baseline D2. In D2 the staging passes reach their limit of 12 without settling. Run B has the same flaw, because its outputs are identical.
- The one-off run "agentic without the requests" on D2. With the requests off, missed parcels follow the conventional rule, so it shows the same flaw.

The agentic D2 and D3 runs settle.

## The playback agrees with the model

`python code/planning_tools/check_dashboards.py` opens the playback of all 20 main runs in a headless browser. For every outbound trailer it compares, with the model's output, three counts: parcels that reached the door, parcels loaded, and parcels left behind. It also checks the missed-parcel tile of each run page against `kpi.json`, and that the results home page opens. On the KPI page it opens every case in every position of the switch (Conventional baseline, Agentic, the two compared, and Agentic compared with each of the six one-off runs): 54 views. In each view it compares the six KPI tiles, and the compared run's values below them, with the same KPIs worked out from each run's `kpi.json`. Needs Playwright; `requirements.txt` says how to install it.

**Result: 20 of 20 playbacks, 20 of 20 run pages and 54 of 54 KPI-page views agree, with no script error.**

The first try found one disagreement: one trailer in Conventional baseline D3 (T94-D06). The cause was in the page. The playback rebuilt the baseline's loading itself, with one loader per stop. Under Dispatch's rule 6 the loader can move on before a stop is complete, and the page then loaded two stops at once. The model was right. The playback now takes the model's exact loading times, as the agentic playback already did. The ten baseline runs were then re-made, and their `kpi.json` files are again identical to run B.

## The refusal rules

- **DSR4 (Sorting keeps a late parcel)** fires in every case. Its effect, measured against the run `agentic__no-refusals`, is in `docs/refusal_rules.md`.
- **SLR8 (Load refuses a trip)** refuses no parcel in the ten cases: every trip it is asked about is better than the parcel's fallback.
- **SIR1 (Inbound keeps a helper)** is never sent in the ten cases: the loop never reaches its soft cap.

**A forced SIR1 test.** C2 was run with the soft cap lowered to 40% of the loop (`loop_soft_cap_share` 0.4 in a settings file). SIR1 was sent 15 times:

- 9 times the answer was no, because no helper crew was active;
- 6 times the answer was yes. For each helper, the valuation showed 0 parcels would miss, against 295 to 1,028 parcel-minutes of extra laps, so every crew went home.

With the rule switched off, the answers were the same. To repeat it, write a settings file with `{"preset": "agentic", "name": "test_soft-cap-40", "weights": {"loop_soft_cap_share": 0.4}}` and run `python code/hub.py --case C2 --settings <that file> --no-open`. The `name` keeps the test in its own output folder, `outputs/test_soft-cap-40/`.

## Test trailers from the formula document (C2)

| Trailer | Expected before the build | What the live run did |
|---|---|---|
| T63-D01 hands its door to T82-D01 when Sorting asks | hand-over | **Yes.** T82-D01's dock request at d1 14:44 was answered by releasing the complete T63-D01; T82-D01 docked 10 minutes later |
| T125-D01 held about 13 to 15 minutes past U | hold | **Not held.** In the live play it docked 55 minutes early. It was complete 3 minutes before P with nothing more reported, so it was handed over to the next trailer. Early docking changed the situation around it |
| T11-D07 gets a helper and loads all 1,200 parcels | helper, full | **Loaded all 1,200, without a helper.** It docked 24 minutes early and D6 moved the loader on once. D3 raised its limit by 4 minutes while late parcels were reported, but the trailer filled up and left at d7 06:55. That is 10 minutes after P and before its original limit |

The direction held for T63-D01 and T11-D07. For T125-D01 the decision that fired was a different one: earlier docking removed the need to hold.

## A flaw in a team check, not in the build

The inbound workbook (`bay_assignment.xlsx`) has its own check list. One of its checks rebuilds each truck's parcel count from:

- its unloading time,
- minus the paused minutes,
- plus the extra speed of a helper crew.

In the test runs of the team's build this check failed once, in D2 with early docking switched off, a run where the loop pauses unloading very often. In that run the total check "Parcels unloaded over all bays = parcels on all trailers" passed, so no parcel was lost or added. The per-truck time accounting in the team's inbound code does not cover that situation exactly. This build did not change that code.
