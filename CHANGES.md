# What changed

## Version 2.0: two models, refusal rules, clearer pages

The repository now has **two models**: the **Conventional baseline** and the **Agentic** workflow.

1. **Conventional baseline = the conventional rules plus Dispatch's four own-information rules** (`code/same_rules.py`, formerly "run B"): same-day trips for missed parcels (rule 1), the limit U without the P + 30 cap (rule 2), a full trailer leaves when full (rule 3), the loader moves on after 5 idle minutes (rule 6). No messages between functions. Its rules and numbers are unchanged from run B: its `kpi.json` matches the earlier run B results on all ten cases (only the label `workflow` changed, from `same-rules` to `conventional`). It now writes every output the agentic run writes (playback data, run page, added measures), so both models are shown side by side. The earlier conventional preset without Dispatch's rules is no longer a model of this repository.
2. **The agentic workflow is always one live play.** The replay engine (rounds with hindsight) is removed from the code, the presets, the pages and the documents. Removing it changed no agentic result (C2 gave byte-identical `kpi.json`, `kpi_extra.json`, `decisions_log.csv` and `requests_log.csv` before the refusal rules were added).
3. **Refusal rules for Inbound, Sorting and Load** (`docs/refusal_rules.md`), each behind its own switch (`SIR1_refuse`, `DSR4_refuse`, `SLR8_refuse`; off = yes whenever physically possible) and priced like Dispatch prices its decisions, in parcel-minutes (a missed parcel costs the delay to its D5 fallback trip, an overflow parcel 4). Every answer is logged live with its reason and numbers. New one-off run: `agentic__no-refusals`. New setting: `loop_soft_cap_share` (the loop share at which Sorting sends SIR1, 0.90).
4. **Only the requests and decisions in the model are named.** The ID lists, the logs, the pages and the documents no longer carry the door swap (IDR2, D2), the yard hold (I2), or the requests to start an inbound truck sooner (DIR5, LIR6). The remaining names are unchanged: requests SIR1, SDR3, DSR4, LDR7 (hold, take), SLR8; decisions I1, I3, S1 to S4, L1 to L4, D1, D3 to D6.
5. **Reports use only what was known at their time.** A late inbound truck is reported when it is overdue at its scheduled arrival, and again when it arrives (it was reported 60 minutes before its scheduled arrival with its real lateness); the parcels expected per period follow the timetable; a trailer's limit and room are reported as they were before any later hold or booking.
6. **Pages: three instead of five, live versus playback made explicit.**
   - `outputs/index.html`: Results (the team's six KPIs and the added measures, each tagged with its letter: L K1 late departures, H K2 inbound hold, U K3 unloading paused, R K4 re-routed parcels, M and D K5 missed and more than a day late, O K6 overflow), Effect of each part, Decisions and KPIs (every decision and request, live or fixed rule in each model, and the KPIs it targets), Runs and checks.
   - `outputs/<model>/<case>/run.html`: every agentic request and decision is marked *live* with the minute it was asked and answered; the Conventional baseline shows its fixed rules.
   - `outputs/hub_dashboard.html`: labelled as a playback of a finished run; five tiles, one per KPI; legend texts describe the two current models.
   - `outputs/kpi_dashboard.html`, the KPI page: the team's six KPIs per case and per day, for the Conventional baseline, the agentic run, the two compared, and the agentic run compared with the same run with one part switched off (the one-off runs).
   - The agent communication page is retired: every request and decision, with its answer, reason and numbers, is on the run page of each agentic run.
7. **Repository tidied for the professor's instructions**: top-level README with setup, commands and settings to rerun both models for every case; a README in each folder; `run_all.py` runs the 20 main runs and the 24 one-off runs; obsolete helper scripts removed; `check_dashboards.py` checks that the playback and the run pages show what the model computed.
8. **The playback uses the model's exact loading times for both models.** Before, the page rebuilt the baseline's loading itself with one loader per stop. Under Dispatch's rule 6 that over-counted the parcels loaded on one D3 trailer. `compare_runs.py` gained `--ignore workflow`, so the baseline can be compared with run B. All checks and their results: `docs/checks.md`.
9. **The KPI page is back**, with the team's six KPIs (K1 to K6) as before: Conventional baseline, Agentic, the two compared, and agentic with one part off. K3 (unloading paused) and K4 (re-routed parcels) are also on the results home and the run pages, tagged U and R. `check_dashboards.py` checks every view of the KPI page against kpi.json.
10. **The request-network figure** (`docs/figures/request_network.*`) shows the final model: the five requests and who answers each, the condition for partly or no, the KPIs on both sides with the U and R tags, the formulas, and what each request did in the ten runs.

## Version 1.0: the live agentic build

The starting point was the team's frozen model, "hub master final - 140k agentic" (md5 82096cd6ac0028f960ecc11d8e12f276). It is not changed by any of the steps below except where a step says so. The conventional workflow gives byte-identical `kpi.json` and identical `hub_results.xlsx` sheets to the frozen version. This was checked on BASE and C2 after every step, and on all ten cases at the end.

### Why

The frozen "agentic" workflow played the week once, then replayed it up to three times with hindsight. In the replays, early docks (D1), holds (D3) and loader help (D4) were chosen from what the previous play had shown. The messages between the agents were written after the run. Departures in both workflows used foresight: a trailer left when its last parcel was in, a moment known only after the run. The final build makes the agentic workflow live: one play, decisions from what the agents can see at that minute, and every request answered as it happens.

### Steps

1. **Settings, presets and switches** (`code/settings.py`). The presets are `conventional`, `agentic` and `own-rules`, plus a `sanity` run. The earlier versions are kept as `agentic-replay` and `same-rules`. There is one switch per part of the agentic workflow; off means the conventional rule for that part. The weights live in one place. The old `--workflow` flag still works. Each run copies its settings into its output folder. Outputs moved to `outputs/<preset>/<case>/`.
2. **Reports.** Each agent publishes what it knows at the minute:
   - Inbound: parcels still in trucks, unloading progress, a yard forecast in Prio order, and the timetable for trucks not yet arrived. An overdue truck is expected at now plus the mean lateness seen so far.
   - Sorting: parcels on the arms and the loop, with their ride time.
   - Load: parcels booked out of the staging box, visible only once they are in the box.
   - Dispatch: the door table.
3. **One loader per door inside the play.** Parcels are loaded last station first, in floor-arrival order, at 12 a minute, and 21.6 with a helper. D6 (move on after 5 idle minutes) reads this loader, and so does Sorting's backup check. The replay rounds are gone.
4. **Door table and departures as events.** A trailer leaves at the first minute after P when its floor is empty, its loader is idle and no report shows a parcel coming before its cut-off. A full trailer leaves when full. No trailer leaves after its limit unless D3 holds it.
5. **D3 live (hold past the limit).** Load asks when a parcel is reported to reach the door after the cut-off. Dispatch values every candidate leave time in parcel-minutes: delay avoided by the parcels caught, minus extra lateness of parcels on board, minus the next trailer's loss. The next trailer's loss counts 4 per overflow parcel, plus its lost parcels priced with their own fallback trip. Dispatch re-values at most once a minute.
6. **D1 live (dock early).** Sorting asks when 40% of a trailer's planned parcels are sorted. If the door is free, the trailer docks now. If the trailer before is still working, it docks the moment that one leaves. If the trailer before is complete and Inbound, Sorting and Load all confirm nothing more is coming, that trailer is released and the next one docks 10 minutes later.
7. **D4 live (loader help).** Dispatch checks risk at dock time and every 5 minutes after. If the loader projection leaves parcels at the limit, the loader of an empty door on the same arm walks over (3 minutes) and helps. It must be back 3 minutes before its own door's next dock.
8. **D5 from bookings.** A missed parcel gets the first same-day trip with room, where room is counted from what is booked, not from what the trip carries at the end of the run.
9. **Live log.** `decisions_log.csv` and `requests_log.csv` are written as the play runs. Every request is answered yes, partly or no, with a reason and numbers. The agent pages read these logs.
10. **New measures** (both workflows, in `kpi_extra.json`, so `kpi.json` stays unchanged): late parcel-minutes at stations; door-floor overflow; decision and request counts.
11. **New checks**, printed with every agentic run:
    - One trailer per door.
    - Late only with a D3 hold, and early only if full or handed over.
    - Helpers only from empty doors.
    - Loading order.
    - Every request answered.
    - A no-look-ahead test: one truck in C2 was delayed 90 minutes, and every decision before its planned arrival stayed the same.
12. **Results pages.** `outputs/index.html` (home), a `run.html` per run, and paper tables in `outputs/tables/`. All of them are built by `code/dashboard/build_index.py`.
13. **Repository layout.** `data/`, `code/`, `outputs/`, `docs/`, each with a README. Paths are relative. `run_all.py` re-makes everything. The team's notes files moved to `docs/team_notes/`.
14. **One hub replay dashboard.** `outputs/hub_dashboard.html` replays all 20 main runs. Case buttons pick the case. The Agent network switch flips between the conventional and the agentic run of that case, at the same clock time. Each run's data is `hub_data.js` in its run folder, loaded when its case is picked. Each `hub.py` run of the conventional or agentic preset writes its data file and updates the page. The 20 runs were converted from their earlier single pages without running again; a fresh run of BASE gave a byte-identical data file. A page with the data inside is still written for `--out` runs.

### Bugs found and fixed while building

- The hold value ignored the 15-minute close rule. A parcel counts as caught only if it is on the floor 15 minutes before the trailer leaves.
- The floor-time projection ignored the next trailer's parcels sharing the same door worker.
- A hold could be shortened to a cut-off already in the past. A cut-off now never moves back past the current time.
- A full trailer left one minute before its last parcel was loaded.
- Sorting's backup check now also checks that the door worker can put the parcel on the floor before the cut-off.
- With D5 switched off, the missed-parcel check now applies the conventional rule's check.
- A helper's door is now kept closed to D1 until the helper has walked back.
- Two small look-ahead paths were closed. Staged parcels booked for a trailer are not counted before they reach the box. The 40% dock trigger counts against the planned parcels.
- The replay page's trailer card could show one parcel more left behind than the model, on 9 of about 11,000 agentic trailers. Departure times are rounded to 0.01 minute, so a departure could sit a hair past U and the page stopped counting loads too early. The model's numbers were right; only the page was off. The page now counts loads up to the departure in that case.
