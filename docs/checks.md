# Checks of the final build

Each check below was run on the final code (tag `v1.0-final`), the same code that made every run in `outputs/`. Commits after the tag change only the page builder and the documents, never the model. Each check can be re-run with the command shown.

## The conventional workflow is unchanged

All ten conventional runs were compared with the frozen version's outputs. `kpi.json` was compared byte for byte, and every sheet of `hub_results.xlsx` cell by cell.

| Case | BASE | C1 | C2 | BC1 | D1 | D2 | D3 | R1 | R2 | R3 |
|---|---|---|---|---|---|---|---|---|---|---|
| Identical to frozen | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |

Command: `python code/planning_tools/compare_runs.py <frozen>/outputs/C2 outputs/conventional/C2`

**A flaw the frozen version already had.** In conventional D2 and D3, the staging passes reach the limit of 12 passes without settling. That run's check list shows the check "The staging passes settled" as failed. The frozen version shows the same, because the outputs are identical. The agentic runs of D2 and D3 settle (in 2 and 4 passes). The one-off run "agentic without the requests" on D2 does not settle either. With the requests off, missed parcels follow the conventional rule.

## No look-ahead, and the same command gives the same result

`python code/planning_tools/test_no_lookahead.py --repeat` ran agentic C2 twice:

- once as the case is;
- once with inbound truck D04-S1-P1-T02 arriving 90 minutes later than planned (planned arrival day 4, 06:21).

Result:

- **Decisions:** the 597 decisions logged before that truck's planned arrival are identical in both runs.
- **Requests:** the 1,860 requests logged before that arrival are identical in both runs.
- **After the planned arrival** the two logs differ, as they should.
- **Same command twice:** `kpi.json`, `kpi_extra.json`, `decisions_log.csv` and `requests_log.csv` are byte-identical.

Result printed: **PASSED**.

## Checks printed with every agentic run

These checks are printed at the end of every agentic run, written to `checks.csv`, and counted on the results home page:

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
- Every check the conventional run also has: parcels in = parcels out, capacity, loop limit, staging-box rules, and the rest.

Every run with the agentic workflow passes all its checks but one: the one-off run without the requests on D2 does not settle its staging passes (see above). The run list on the results page shows the counts for every run.

**One flaw in a team check, not in the build.** The inbound workbook (`bay_assignment.xlsx`) has its own check list. One of its checks rebuilds each truck's parcel count from:

- its unloading time,
- minus the paused minutes,
- plus the extra speed of a helper crew.

In the test runs this check failed once, in D2 with early docking switched off, a run where the loop pauses unloading very often. The total check "Parcels unloaded over all bays = parcels on all trailers" passed in that run, so no parcel was lost or added. The per-truck time accounting of this check, in the team's inbound code from the frozen version, does not cover that situation exactly. That code was not changed.

## Test trailers from the formula document (C2)

| Trailer | Expected before the build | What the live run did |
|---|---|---|
| T63-D01 hands its door to T82-D01 when Sorting asks | hand-over | **Yes.** T82-D01's dock request at d1 14:44 was answered by releasing the complete T63-D01; T82-D01 docked at d1 14:55, 80 minutes before plan |
| T125-D01 held about 13 to 15 minutes past U | hold | **Not held.** In the live play it docked 55 minutes early. It was complete 3 minutes before P with nothing more reported, so it was handed over to the next trailer. Early docking changed the situation around it |
| T11-D07 gets a helper and loads all 1,200 parcels | helper, full | **Loaded all 1,200, without a helper.** It docked 24 minutes early and D6 moved the loader on once. D3 raised its limit by 3 minutes while late parcels were reported, but the trailer filled up and left at d7 06:55. That is 10 minutes after P and before its original limit |

The direction held for T63-D01 and T11-D07. For T125-D01 the decision that fired was a different one: earlier docking removed the need to hold.
