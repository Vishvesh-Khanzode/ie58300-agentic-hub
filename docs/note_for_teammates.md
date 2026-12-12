# Note for teammates: the final numbers

Every number below comes from `outputs/` and is also on `outputs/index.html` and in `outputs/tables/`.

## What changed for everyone

- **Two models only:** "Conventional baseline" and "Agentic". Use these names in the paper and the slides.
- **The Conventional baseline now includes Dispatch's four own-information rules** (same-day trips for missed parcels, limit U without the P + 30 cap, a full trailer leaves when full, the loader moves on). Its numbers are those of the former run B, unchanged. Please replace every conventional number in your section.
- **Agentic numbers changed a little:** Inbound, Sorting and Load now answer requests with refusal rules (`docs/refusal_rules.md`). Please replace every agentic number too.
- **Measures:** the team's KPIs, each with its letter: L late departure, H yard hold, M missed, D more than a day late, O overflow.

## Eshaan (inbound delay and bay closure)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| C1 | Missed parcels | 155 | 0 |
| C1 | Missed, still waiting at the end | 0 | 0 |
| C1 | More than a day late | 0 | 0 |
| C1 | Trailers leaving after P | 8 | 7 |
| C1 | Minutes past P | 104 | 81 |
| C1 | Late parcel-minutes at stations | 91,139 | 43,261 |
| C1 | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| C1 | Door-floor overflow | 322,383 | 7,188 |
| C1 | Staging-box overflow | 0 | 0 |
| C2 | Missed parcels | 1,005 | 24 |
| C2 | Missed, still waiting at the end | 0 | 0 |
| C2 | More than a day late | 0 | 0 |
| C2 | Trailers leaving after P | 79 | 20 |
| C2 | Minutes past P | 687 | 262 |
| C2 | Late parcel-minutes at stations | 134,621 | 62,132 |
| C2 | Yard hold per inbound truck (min) | 3.1 | 4.3 |
| C2 | Door-floor overflow | 281,181 | 13,182 |
| C2 | Staging-box overflow | 0 | 0 |
| BC1 | Missed parcels | 3,308 | 1,611 |
| BC1 | Missed, still waiting at the end | 0 | 0 |
| BC1 | More than a day late | 0 | 0 |
| BC1 | Trailers leaving after P | 9 | 8 |
| BC1 | Minutes past P | 191 | 170 |
| BC1 | Late parcel-minutes at stations | 1,175,307 | 549,888 |
| BC1 | Yard hold per inbound truck (min) | 3.5 | 4.5 |
| BC1 | Door-floor overflow | 338,132 | 7,099 |
| BC1 | Staging-box overflow | 0 | 0 |

## Vishvesh (demand variation)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| BASE | Missed parcels | 0 | 0 |
| BASE | Missed, still waiting at the end | 0 | 0 |
| BASE | More than a day late | 0 | 0 |
| BASE | Trailers leaving after P | 4 | 3 |
| BASE | Minutes past P | 32 | 27 |
| BASE | Late parcel-minutes at stations | 80,970 | 39,416 |
| BASE | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| BASE | Door-floor overflow | 336,676 | 4,452 |
| BASE | Staging-box overflow | 0 | 0 |
| D1 | Missed parcels | 0 | 0 |
| D1 | Missed, still waiting at the end | 0 | 0 |
| D1 | More than a day late | 0 | 0 |
| D1 | Trailers leaving after P | 3 | 2 |
| D1 | Minutes past P | 26 | 14 |
| D1 | Late parcel-minutes at stations | 186,258 | 50,499 |
| D1 | Yard hold per inbound truck (min) | 3.9 | 4.9 |
| D1 | Door-floor overflow | 351,675 | 5,148 |
| D1 | Staging-box overflow | 0 | 0 |
| D2 | Missed parcels | 61,096 | 26,657 |
| D2 | Missed, still waiting at the end | 41,612 | 12,780 |
| D2 | More than a day late | 16,197 | 13,749 |
| D2 | Trailers leaving after P | 151 | 159 |
| D2 | Minutes past P | 3,604 | 8,140 |
| D2 | Late parcel-minutes at stations | 96,959,913 | 78,110,106 |
| D2 | Yard hold per inbound truck (min) | 74.8 | 74.5 |
| D2 | Door-floor overflow | 362,830 | 77,406 |
| D2 | Staging-box overflow | 15,721 | 11,758 |
| D3 | Missed parcels | 53,120 | 22,754 |
| D3 | Missed, still waiting at the end | 46,046 | 16,171 |
| D3 | More than a day late | 5,739 | 4,917 |
| D3 | Trailers leaving after P | 276 | 225 |
| D3 | Minutes past P | 6,239 | 7,916 |
| D3 | Late parcel-minutes at stations | 36,957,601 | 26,120,968 |
| D3 | Yard hold per inbound truck (min) | 91.9 | 91.5 |
| D3 | Door-floor overflow | 268,973 | 28,700 |
| D3 | Staging-box overflow | 4,448 | 3,099 |

## Denver (road closure)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| R1 | Missed parcels | 0 | 0 |
| R1 | Missed, still waiting at the end | 0 | 0 |
| R1 | More than a day late | 0 | 0 |
| R1 | Trailers leaving after P | 4 | 3 |
| R1 | Minutes past P | 32 | 27 |
| R1 | Late parcel-minutes at stations | 80,970 | 39,416 |
| R1 | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R1 | Door-floor overflow | 336,676 | 4,452 |
| R1 | Staging-box overflow | 0 | 0 |
| R2 | Missed parcels | 412 | 412 |
| R2 | Missed, still waiting at the end | 0 | 0 |
| R2 | More than a day late | 0 | 0 |
| R2 | Trailers leaving after P | 4 | 3 |
| R2 | Minutes past P | 32 | 27 |
| R2 | Late parcel-minutes at stations | 250,912 | 195,340 |
| R2 | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R2 | Door-floor overflow | 337,240 | 4,899 |
| R2 | Staging-box overflow | 0 | 0 |
| R3 | Missed parcels | 1,252 | 1,252 |
| R3 | Missed, still waiting at the end | 0 | 0 |
| R3 | More than a day late | 0 | 0 |
| R3 | Trailers leaving after P | 4 | 3 |
| R3 | Minutes past P | 32 | 27 |
| R3 | Late parcel-minutes at stations | 459,873 | 388,862 |
| R3 | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R3 | Door-floor overflow | 338,109 | 5,450 |
| R3 | Staging-box overflow | 0 | 0 |

## Dan (baseline)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| BASE | Missed parcels | 0 | 0 |
| BASE | Missed, still waiting at the end | 0 | 0 |
| BASE | More than a day late | 0 | 0 |
| BASE | Trailers leaving after P | 4 | 3 |
| BASE | Minutes past P | 32 | 27 |
| BASE | Late parcel-minutes at stations | 80,970 | 39,416 |
| BASE | Yard hold per inbound truck (min) | 3.3 | 4.4 |
| BASE | Door-floor overflow | 336,676 | 4,452 |
| BASE | Staging-box overflow | 0 | 0 |

## Where to look

- `outputs/index.html`: every case and measure, the effect of each part, which decision targets which KPI, every run.
- `outputs/agentic/<case>/run.html`: the requests between agents, the decisions, any single trailer from dock to departure.
- `outputs/hub_dashboard.html`: the playback of every main run.
- `outputs/tables/headline_conventional_vs_agentic.csv`: the table for the paper.
- `docs/figures/request_network.png`: the request network of the final model.
