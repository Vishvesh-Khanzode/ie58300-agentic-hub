# What changed from the frozen version

The starting point was the team's frozen model, "hub master final - 140k agentic" (md5 82096cd6ac0028f960ecc11d8e12f276). It is not changed by any of the steps below except where a step says so. The conventional workflow gives byte-identical `kpi.json` and identical `hub_results.xlsx` sheets to the frozen version. This was checked on BASE and C2 after every step, and on all ten cases at the end.

## Why

The frozen "agentic" workflow played the week once, then replayed it up to three times with hindsight. In the replays, early docks (D1), holds (D3) and loader help (D4) were chosen from what the previous play had shown. The messages between the agents were written after the run. Departures in both workflows used foresight: a trailer left when its last parcel was in, a moment known only after the run. The final build makes the agentic workflow live: one play, decisions from what the agents can see at that minute, and every request answered as it happens.

## Steps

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

## Bugs found and fixed while building

- The hold value ignored the 15-minute close rule. A parcel counts as caught only if it is on the floor 15 minutes before the trailer leaves.
- The floor-time projection ignored the next trailer's parcels sharing the same door worker.
- A hold could be shortened to a cut-off already in the past. A cut-off now never moves back past the current time.
- A full trailer left one minute before its last parcel was loaded.
- Sorting's backup check now also checks that the door worker can put the parcel on the floor before the cut-off.
- With D5 switched off, the missed-parcel check now applies the conventional rule's check.
- A helper's door is now kept closed to D1 until the helper has walked back.
- Two small look-ahead paths were closed. Staged parcels booked for a trailer are not counted before they reach the box. The 40% dock trigger counts against the planned parcels.
- The replay page's trailer card could show one parcel more left behind than the model, on 9 of about 11,000 agentic trailers. Departure times are rounded to 0.01 minute, so a departure could sit a hair past U and the page stopped counting loads too early. The model's numbers were right; only the page was off. The page now counts loads up to the departure in that case.
