# Sorting at 140k - changes (2026-12-08)

The 140k hub now runs end to end: `python hub.py --case <case>` for BASE, C1, C2, BC1, D1-D3, R1-R3, Prio or `--inbound-rule fcfs`.
Every changed line is marked `HUB_140K_SORT` and keeps the old value in its comment. Inbound, Load Planning, Dispatch, the plan and the inputs are unchanged.
Full write-up (decisions, results per case, open items): the Claude doc "Sorting at 140k: Changes".

## Decisions (team, 2026-12-08)
| # | Decision | Value |
|---|---|---|
| 1 | Keep the X | 2 inbound arms x 5 bays, 2 outbound arms x 11 doors, one loop, 2 staging boxes |
| 2 | One bigger loop | 300 m at 2.5 m/s, pitch 0.5 m: 600 on the loop, 300 parcels/min (was 200 m, 1.0 m: 200, 150/min) |
| 3 | Door spacing (our choice) | 20, 32, ... 140 m (12 m apart; was 25, 50, 75 m) |
| 4 | Door-to-arm as before | doors 1-11 north-east arm, 12-22 south-west arm (= dispatch.ARM); door 1 / 12 nearest the loop |
| 5 | Outbound crew and floor unchanged | floor 600, floor worker 10/min, loader 12/min |
| 6 | Staging boxes | 1,000 each (was 200); release 10/min per box unchanged |
| 7 | Dashboard | same pages and features, scaled to 10 bays, 22 doors, 14 destinations |

Plan hub time unchanged: raw 131.3 -> 134.9 min with the new loop and arm, still 135 after rounding; the plan was not re-made.

## Code
- sorting.py: inbound bays read from inbound.BayConfig; outbound bay positions, loop, pitch, staging capacity as above; new `bays_per_out_arm`, `n_out`;
  every `6` / `3` for bays replaced; freight-group key trailer * 14 + destination (was * 6: destinations 7-14 collided with the next trailer); stop-offset table 14 columns.
- hub.py: floor and staging tables for 22 bays and 14 destinations; staging box per arm via `bays_per_out_arm`; summary texts.
- scenarios/bay_closure.py: 10 inbound / 22 outbound bays (same 12% / 9% closed time).
- scenarios/road_closure.py: road weights of the 155-trip plan (13 roads).
- dashboard/hub_page.py: parcel code trip * 16 + destination (was * 8: destinations 9-14 showed on the wrong trip).
- dashboard/hub_dashboard_template.html: 14 destination colours; drawing frame sized to the hub; truck yard above the loop; narrower outbound trailers at 12 m;
  inbound cards one row per arm; 22 outbound cards scroll beside the drawing; staging boxes 40 x 25 cells; late-trailer tile text shortened.
- dashboard/kpi_dashboard_template.html: KPI 3 wording when the loop reaches capacity without backing up an arm.

## Results (Prio, 7 days)
| Case | Late trailers | Missed (run) | Outstanding | Loop peak / 600 | Paused |
|---|---|---|---|---|---|
| BASE | 4 | 0 | 0 | 600 | 0 |
| C1 | 8 | 395 | 0 | 600 | 0 |
| C2 | 90 | 7,238 | 815 | 564 | 0 |
| BC1 | 10 | 3,456 | 0 | 600 | 0 |
| D1 | 3 | 0 | 0 | 600 | 0 |
| D2 | 171 | 67,419 | 22,244 | 600 | 0 |
| D3 | 315 | 635,605 | 629,398 | 600 | 0 |
| R1 | 4 | 0 | 0 | 600 | 0 |
| R2 | 4 | 412 | 0 | 600 | 0 |
| R3 | 4 | 1,252 | 0 | 600 | 0 |

## Later the same day: agent layer and outstanding (HUB_140K_AG)
- The agentic workflow of the 39k model is attached (agents/, the Agent network switch, agent_communication.html, KPI compare). See the top of AGENTIC_WORKFLOW.txt.
- Prio is the baseline rule in both workflows: the agentic run uses the baseline's yard order (inbound_prio.py), not its own.
- KPI 5 outstanding = missed parcels not yet loaded on a later trailer, at the end of each day (chart 5 line, Daily_Summary) and at the end of the run (Summary, tile).

## 2026-12-09: missed-parcel rule and new metric (HUB_140K_AG)
- Room for a missed parcel = 1,140 minus what the trip REALLY carries (was its planned load). Conventional rule = OPERATING_PROCEDURES 3a: the best trip in the
  same shift of the next plan day, else any possible trip (cut-off >= miss + 30 min). Agentic D5 keeps its same-day rule with the same real room.
- New metric "sent beyond the next day" (staged parcels whose new trip is on plan day >= missed day + 2): Summary, Staging_Daily, KPI page tile 5 and tables.
- Capacity check counts parcels actually loaded. --stage-rate sets the box release. D3 is not tuned (passes do not settle at 10/min per box).

## 2026-12-09 afternoon (team): hub settings, D3, fix 2, KPI 5
- Loop capacity 500 (300 m, pitch 0.6 m, 250 parcels/min; was 600 at 0.5 m) and staging boxes 12/min each (was 10), in both workflows. Plan hub time unchanged (same loop length).
- D3 severe spike: factor 1.3 - 1.5 (was 2.2 - 2.6), 2 days, all 14 destinations.
- Agentic D5 fix 2: a missed parcel gets a trip only if its staging box can release it >= 10 min before that trip's cut-off.
- KPI 5 = missed outstanding (end of each day, end of run) + parcels more than a day late (left > 24 h after their first trip's planned P; replaces "sent beyond the next day").
