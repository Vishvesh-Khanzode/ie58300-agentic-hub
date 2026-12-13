# Note for teammates: the final numbers

Every number below comes from `outputs/` and is also on `outputs/index.html` and in `outputs/tables/`.

## What changed for everyone

- **Two models only:** "Conventional baseline" and "Agentic". Use these names in the paper and the slides.
- **The Conventional baseline now includes Dispatch's four own-information rules** (same-day trips for missed parcels, limit U without the P + 30 cap, a full trailer leaves when full, the loader moves on). Its numbers are those of the former run B, unchanged. Please replace every conventional number in your section.
- **Agentic numbers changed a little:** Inbound, Sorting and Load now answer requests with refusal rules (`docs/refusal_rules.md`). Please replace every agentic number too.
- **Measures:** the team's six KPIs, K1 to K6, with their definitions unchanged, and the two measures the final design added (late parcel-minutes, door-floor overflow). On the pages each carries a letter: L K1 late departures, H K2 inbound hold, U K3 unloading paused, R K4 re-routed parcels, M and D K5 missed and more than a day late, O K6 overflow.
- **The refusal rule DSR4 stays on** in the agentic run: it cuts re-routed parcels (K4) by 480 to 1,380 a week, at the cost of one or two more late trailers (K1) in C1, C2 and D2 (`docs/refusal_rules.md`).

## Eshaan (inbound delay and bay closure)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| C1 | K1 Trailers leaving after P | 8 | 7 |
| C1 | K1 Minutes past P | 104 | 81 |
| C1 | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| C1 | K3 Unloading paused (min) | 2 | 0 |
| C1 | K4 Re-routed parcels | 4,346 | 1,457 |
| C1 | K5 Missed parcels | 155 | 0 |
| C1 | K5 Missed, still waiting at the end | 0 | 0 |
| C1 | K5 More than a day late | 0 | 0 |
| C1 | K6 Staging-box overflow | 0 | 0 |
| C1 | Added: late parcel-minutes at stations | 91,139 | 43,261 |
| C1 | Added: door-floor overflow | 322,383 | 7,188 |
| C2 | K1 Trailers leaving after P | 79 | 20 |
| C2 | K1 Minutes past P | 687 | 263 |
| C2 | K2 Yard hold per inbound truck (min) | 3.2 | 4.3 |
| C2 | K3 Unloading paused (min) | 0 | 0 |
| C2 | K4 Re-routed parcels | 5,041 | 4,211 |
| C2 | K5 Missed parcels | 1,005 | 24 |
| C2 | K5 Missed, still waiting at the end | 0 | 0 |
| C2 | K5 More than a day late | 0 | 0 |
| C2 | K6 Staging-box overflow | 0 | 0 |
| C2 | Added: late parcel-minutes at stations | 134,621 | 62,132 |
| C2 | Added: door-floor overflow | 281,181 | 13,182 |
| BC1 | K1 Trailers leaving after P | 9 | 8 |
| BC1 | K1 Minutes past P | 191 | 170 |
| BC1 | K2 Yard hold per inbound truck (min) | 3.5 | 4.5 |
| BC1 | K3 Unloading paused (min) | 0 | 0 |
| BC1 | K4 Re-routed parcels | 7,306 | 3,320 |
| BC1 | K5 Missed parcels | 3,308 | 1,611 |
| BC1 | K5 Missed, still waiting at the end | 0 | 0 |
| BC1 | K5 More than a day late | 0 | 0 |
| BC1 | K6 Staging-box overflow | 0 | 0 |
| BC1 | Added: late parcel-minutes at stations | 1,175,307 | 549,889 |
| BC1 | Added: door-floor overflow | 338,132 | 7,099 |

## Vishvesh (demand variation)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| BASE | K1 Trailers leaving after P | 4 | 3 |
| BASE | K1 Minutes past P | 32 | 27 |
| BASE | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| BASE | K3 Unloading paused (min) | 1 | 0 |
| BASE | K4 Re-routed parcels | 4,059 | 1,461 |
| BASE | K5 Missed parcels | 0 | 0 |
| BASE | K5 Missed, still waiting at the end | 0 | 0 |
| BASE | K5 More than a day late | 0 | 0 |
| BASE | K6 Staging-box overflow | 0 | 0 |
| BASE | Added: late parcel-minutes at stations | 80,970 | 39,416 |
| BASE | Added: door-floor overflow | 336,676 | 4,452 |
| D1 | K1 Trailers leaving after P | 3 | 2 |
| D1 | K1 Minutes past P | 26 | 14 |
| D1 | K2 Yard hold per inbound truck (min) | 3.9 | 4.9 |
| D1 | K3 Unloading paused (min) | 2 | 0 |
| D1 | K4 Re-routed parcels | 4,048 | 1,170 |
| D1 | K5 Missed parcels | 0 | 0 |
| D1 | K5 Missed, still waiting at the end | 0 | 0 |
| D1 | K5 More than a day late | 0 | 0 |
| D1 | K6 Staging-box overflow | 0 | 0 |
| D1 | Added: late parcel-minutes at stations | 186,258 | 50,499 |
| D1 | Added: door-floor overflow | 351,675 | 5,148 |
| D2 | K1 Trailers leaving after P | 151 | 159 |
| D2 | K1 Minutes past P | 3,605 | 8,140 |
| D2 | K2 Yard hold per inbound truck (min) | 74.8 | 74.5 |
| D2 | K3 Unloading paused (min) | 0 | 0 |
| D2 | K4 Re-routed parcels | 25,767 | 19,351 |
| D2 | K5 Missed parcels | 61,096 | 26,657 |
| D2 | K5 Missed, still waiting at the end | 41,612 | 12,780 |
| D2 | K5 More than a day late | 16,197 | 13,749 |
| D2 | K6 Staging-box overflow | 15,721 | 11,758 |
| D2 | Added: late parcel-minutes at stations | 96,959,913 | 78,110,106 |
| D2 | Added: door-floor overflow | 362,830 | 77,406 |
| D3 | K1 Trailers leaving after P | 276 | 225 |
| D3 | K1 Minutes past P | 6,239 | 7,916 |
| D3 | K2 Yard hold per inbound truck (min) | 91.9 | 91.5 |
| D3 | K3 Unloading paused (min) | 0 | 0 |
| D3 | K4 Re-routed parcels | 13,870 | 9,170 |
| D3 | K5 Missed parcels | 53,120 | 22,754 |
| D3 | K5 Missed, still waiting at the end | 46,046 | 16,171 |
| D3 | K5 More than a day late | 5,739 | 4,917 |
| D3 | K6 Staging-box overflow | 4,448 | 3,099 |
| D3 | Added: late parcel-minutes at stations | 36,957,601 | 26,120,968 |
| D3 | Added: door-floor overflow | 268,973 | 28,700 |

## Denver (road closure)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| R1 | K1 Trailers leaving after P | 4 | 3 |
| R1 | K1 Minutes past P | 32 | 27 |
| R1 | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R1 | K3 Unloading paused (min) | 1 | 0 |
| R1 | K4 Re-routed parcels | 4,059 | 1,461 |
| R1 | K5 Missed parcels | 0 | 0 |
| R1 | K5 Missed, still waiting at the end | 0 | 0 |
| R1 | K5 More than a day late | 0 | 0 |
| R1 | K6 Staging-box overflow | 0 | 0 |
| R1 | Added: late parcel-minutes at stations | 80,970 | 39,416 |
| R1 | Added: door-floor overflow | 336,676 | 4,452 |
| R2 | K1 Trailers leaving after P | 4 | 3 |
| R2 | K1 Minutes past P | 32 | 27 |
| R2 | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R2 | K3 Unloading paused (min) | 1 | 0 |
| R2 | K4 Re-routed parcels | 4,471 | 1,876 |
| R2 | K5 Missed parcels | 412 | 412 |
| R2 | K5 Missed, still waiting at the end | 0 | 0 |
| R2 | K5 More than a day late | 0 | 0 |
| R2 | K6 Staging-box overflow | 0 | 0 |
| R2 | Added: late parcel-minutes at stations | 250,912 | 195,340 |
| R2 | Added: door-floor overflow | 337,240 | 4,899 |
| R3 | K1 Trailers leaving after P | 4 | 3 |
| R3 | K1 Minutes past P | 32 | 27 |
| R3 | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| R3 | K3 Unloading paused (min) | 1 | 0 |
| R3 | K4 Re-routed parcels | 5,311 | 2,716 |
| R3 | K5 Missed parcels | 1,252 | 1,252 |
| R3 | K5 Missed, still waiting at the end | 0 | 0 |
| R3 | K5 More than a day late | 0 | 0 |
| R3 | K6 Staging-box overflow | 0 | 0 |
| R3 | Added: late parcel-minutes at stations | 459,873 | 388,862 |
| R3 | Added: door-floor overflow | 338,109 | 5,450 |

## Dan (baseline)

| Case | Measure | Conventional baseline | Agentic |
|---|---|---|---|
| BASE | K1 Trailers leaving after P | 4 | 3 |
| BASE | K1 Minutes past P | 32 | 27 |
| BASE | K2 Yard hold per inbound truck (min) | 3.3 | 4.4 |
| BASE | K3 Unloading paused (min) | 1 | 0 |
| BASE | K4 Re-routed parcels | 4,059 | 1,461 |
| BASE | K5 Missed parcels | 0 | 0 |
| BASE | K5 Missed, still waiting at the end | 0 | 0 |
| BASE | K5 More than a day late | 0 | 0 |
| BASE | K6 Staging-box overflow | 0 | 0 |
| BASE | Added: late parcel-minutes at stations | 80,970 | 39,416 |
| BASE | Added: door-floor overflow | 336,676 | 4,452 |

## Where to look

- `outputs/index.html`: every case and measure, the effect of each part, which decision targets which KPI, every run.
- `outputs/agentic/<case>/run.html`: the requests between agents, the decisions, any single trailer from dock to departure.
- `outputs/kpi_dashboard.html`: the KPI page, the six KPIs per case and per day, each model and the two compared.
- `outputs/hub_dashboard.html`: the playback of every main run.
- `outputs/tables/headline_conventional_vs_agentic.csv`: the table for the paper.
- `docs/figures/request_network.png`: the request network of the final model.
