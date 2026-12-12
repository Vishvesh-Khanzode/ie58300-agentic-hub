# Note for teammates: the final numbers

**Freeze time:** to be agreed by all four (suggestion: Dec 13, 12:00 noon India time). After it, nobody reruns anything for the paper. Every number below comes from `outputs/` and is also on `outputs/index.html` and in `outputs/tables/`.

## What changed for everyone
- **Conventional numbers did not change.** The conventional workflow reproduces the frozen version exactly (checked on all ten cases).
- **Agentic numbers changed in every case.** The agentic workflow is now live: one play of the week, every decision from what the agents can see at that minute. There are no replay rounds, and departures are chosen from reports instead of foresight. Please replace any agentic number in your section.
- **Names to use in the paper and slides:** "Conventional", "Agentic". For old results: "Own rules, no talking (old run B)" and "Agentic with replay (hindsight)".
- **New measures** (in `kpi_extra.json`): late parcel-minutes at stations, door-floor overflow, decision and request counts.

## Eshaan (inbound delay and bay closure)

| Case | Measure | Conventional | Agentic |
|---|---|---|---|
| C1 | Missed parcels | 838 | 0 |
| C1 | More than a day late | 543 | 0 |
| C1 | Trailers leaving after P | 8 | 6 |
| C1 | Minutes past P | 113 | 74 |
| C1 | Late parcel-minutes at stations | 1,308,206 | 43,261 |
| C1 | Door-floor overflow | 323,344 | 7,078 |
| C1 | Yard wait per inbound truck (min) | 3.3 | 4.4 |
| C2 | Missed parcels | 8,110 | 27 |
| C2 | More than a day late | 2,740 | 0 |
| C2 | Trailers leaving after P | 90 | 18 |
| C2 | Minutes past P | 939 | 223 |
| C2 | Late parcel-minutes at stations | 9,242,105 | 58,596 |
| C2 | Door-floor overflow | 289,508 | 13,301 |
| C2 | Yard wait per inbound truck (min) | 3.2 | 4.3 |
| BC1 | Missed parcels | 3,456 | 1,611 |
| BC1 | More than a day late | 124 | 0 |
| BC1 | Trailers leaving after P | 10 | 8 |
| BC1 | Minutes past P | 185 | 170 |
| BC1 | Late parcel-minutes at stations | 3,392,457 | 549,852 |
| BC1 | Door-floor overflow | 338,267 | 7,169 |
| BC1 | Yard wait per inbound truck (min) | 3.5 | 4.5 |

## Vishvesh (demand variation)

| Case | Measure | Conventional | Agentic |
|---|---|---|---|
| BASE | Missed parcels | 0 | 0 |
| BASE | More than a day late | 0 | 0 |
| BASE | Trailers leaving after P | 4 | 3 |
| BASE | Minutes past P | 32 | 27 |
| BASE | Late parcel-minutes at stations | 113,632 | 39,416 |
| BASE | Door-floor overflow | 336,676 | 4,520 |
| BASE | Yard wait per inbound truck (min) | 3.3 | 4.4 |
| D1 | Missed parcels | 0 | 0 |
| D1 | More than a day late | 0 | 0 |
| D1 | Trailers leaving after P | 3 | 2 |
| D1 | Minutes past P | 25 | 14 |
| D1 | Late parcel-minutes at stations | 295,190 | 50,376 |
| D1 | Door-floor overflow | 351,675 | 5,188 |
| D1 | Yard wait per inbound truck (min) | 3.9 | 4.9 |
| D2 | Missed parcels | 128,725 | 26,641 |
| D2 | More than a day late | 28,514 | 13,749 |
| D2 | Trailers leaving after P | 185 | 158 |
| D2 | Minutes past P | 4,248 | 8,135 |
| D2 | Late parcel-minutes at stations | 134,295,180 | 78,077,184 |
| D2 | Door-floor overflow | 370,267 | 77,426 |
| D2 | Yard wait per inbound truck (min) | 74.8 | 74.5 |
| D3 | Missed parcels | 111,246 | 22,738 |
| D3 | More than a day late | 2,673 | 4,917 |
| D3 | Trailers leaving after P | 289 | 225 |
| D3 | Minutes past P | 6,463 | 7,938 |
| D3 | Late parcel-minutes at stations | 37,233,893 | 26,120,316 |
| D3 | Door-floor overflow | 274,262 | 28,788 |
| D3 | Yard wait per inbound truck (min) | 91.9 | 91.5 |

## Denver (road closure)

| Case | Measure | Conventional | Agentic |
|---|---|---|---|
| R1 | Missed parcels | 0 | 0 |
| R1 | More than a day late | 0 | 0 |
| R1 | Trailers leaving after P | 4 | 3 |
| R1 | Minutes past P | 32 | 27 |
| R1 | Late parcel-minutes at stations | 113,632 | 39,416 |
| R1 | Door-floor overflow | 336,676 | 4,520 |
| R1 | Yard wait per inbound truck (min) | 3.3 | 4.4 |
| R2 | Missed parcels | 412 | 412 |
| R2 | More than a day late | 0 | 0 |
| R2 | Trailers leaving after P | 4 | 3 |
| R2 | Minutes past P | 32 | 27 |
| R2 | Late parcel-minutes at stations | 674,718 | 195,340 |
| R2 | Door-floor overflow | 337,240 | 4,967 |
| R2 | Yard wait per inbound truck (min) | 3.3 | 4.4 |
| R3 | Missed parcels | 1,252 | 1,252 |
| R3 | More than a day late | 176 | 0 |
| R3 | Trailers leaving after P | 4 | 3 |
| R3 | Minutes past P | 32 | 27 |
| R3 | Late parcel-minutes at stations | 1,730,647 | 388,862 |
| R3 | Door-floor overflow | 338,109 | 5,518 |
| R3 | Yard wait per inbound truck (min) | 3.3 | 4.4 |

## Dan (baseline)

| Case | Measure | Conventional | Agentic |
|---|---|---|---|
| BASE | Missed parcels | 0 | 0 |
| BASE | More than a day late | 0 | 0 |
| BASE | Trailers leaving after P | 4 | 3 |
| BASE | Minutes past P | 32 | 27 |
| BASE | Late parcel-minutes at stations | 113,632 | 39,416 |
| BASE | Door-floor overflow | 336,676 | 4,520 |
| BASE | Yard wait per inbound truck (min) | 3.3 | 4.4 |

## Where to look
- `outputs/index.html`: every case and measure, the effect of each part, every run.
- `outputs/agentic/<case>/run.html`: the requests between agents, the decisions, any single trailer from dock to departure.
- `outputs/tables/headline_conventional_vs_agentic.csv`: the table for the paper.
