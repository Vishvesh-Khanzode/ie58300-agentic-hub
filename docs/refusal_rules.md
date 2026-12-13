# Refusal rules: when Inbound, Sorting and Load say partly or no

In the agentic workflow every request is answered **yes**, **partly** or **no**, live, at the minute it is asked, with the reason and the numbers behind the answer (`requests_log.csv` of each run). Dispatch's answers (SDR3 → D1, LDR7 hold → D3, LDR7 take → D5) value their choices in **parcel-minutes**: one parcel delayed by one minute. The three refusal rules below let the other agents also say no when a request is not worth it. They price their choice the same way Dispatch does, so the agents compare like with like:

- a parcel that misses its trailer costs the delay to its **fallback trip**: D5's rule, the earliest same-day trip that stops at its station and that the staging box can still feed (`fallback` in `code/sorting.py`, the same function D3 uses);
- a parcel sent to the door-floor overflow costs **W_OV = 4** parcel-minutes (two extra laps of 2 minutes; `overflow_weight` in `code/settings.py`);
- waiting before a parcel's due time costs nothing; lateness counts only past the due time (as in D3).

Letters name the team's KPIs, as on the results pages: L K1 late departures, H K2 inbound hold, U K3 unloading paused, R K4 re-routed parcels, M and D K5 missed and more than a day late, O K6 overflow. There are no other weights and no margins. Each rule has its own switch in `code/settings.py`; off means the receiver says yes whenever it physically can (the conventional answer). The run `agentic__no-refusals` switches all three off.

## DSR4 · Sorting keeps a late parcel on its own trailer when that costs nothing

*Request.* Dispatch's loader has stood idle 5 minutes because its station still waits for some parcels, so it moves on to the next station (D6) and asks Sorting to send the late parcels of the passed station to a backup trip.

*Today's answer (switch off).* Every late parcel that has a backup trip (one that stops at its station on time and has room) goes to it.

*Refusal rule (`DSR4_refuse`).* For each late parcel, when it reaches the junction at time t, Sorting keeps it on its own trailer k if

    tf ≤ c_k   and   fin ≤ P_k   and   fin ≤ ready_k(without it)

- tf: when the door worker puts it on k's floor (door worker queue at 10 parcels a minute);
- c_k: k's cut-off in force (U − 15, moved by D3 if D3 holds k);
- fin: when k's loader can load it (the loader of the play, stations still to load ahead of it, 12 parcels a minute, 21.6 with a helper);
- P_k: k's planned departure;
- ready_k(without it): when k would be ready to leave without this parcel: its floor loaded and every other parcel reported as coming for it arrived.

Then the trailer leaves exactly when it would have left, and the parcel rides its own trip instead of a later backup (the backup's delivery minus its own delivery is saved). Otherwise it goes to a backup trip as before. After P a late parcel is never kept for a held trailer: D3 prices a parcel it does not catch with its staging-box fallback, so keeping late parcels for a held trailer would make the hold look more valuable than it is.

*Answer.* yes (all sent to a backup), partly (some sent, some kept or without a backup), no (none sent: kept, or no backup trip), with the counts.

*KPIs.* R (K4: fewer re-routed parcels, each kept parcel rides its own trip instead of a backup), M (no parcel is put at risk of missing), L (no departure delay for the trailer it keeps the parcel for).

*What it does in the ten cases.* DSR4 is the only one of the three rules that changes the runs. Over the week Sorting kept 1,335 to 4,138 late parcels on their own trailer per case, instead of sending them to a backup trip (C2: 52 requests; 3,631 kept, 350 sent, 205 with no backup). The run `agentic__no-refusals` shows what that changes, compared with the agentic run (with rules → without):

| Case | Re-routed parcels (R, K4) | Missed (M, K5) | Trailers after P (L, K1) | Minutes past P (L, K1) | Door-floor overflow (O) |
|---|---|---|---|---|---|
| C1 | 1,457 → 2,150 | 0 → 0 | 7 → 6 | 81 → 74 | 7,188 → 7,078 |
| C2 | 4,211 → 5,595 | 24 → 27 | 20 → 18 | 263 → 223 | 13,182 → 13,301 |
| BC1 | 3,320 → 3,802 | 1,611 → 1,611 | 8 → 8 | 170 → 170 | 7,099 → 7,169 |
| D2 | 19,351 → 20,036 | 26,657 → 26,641 | 159 → 158 | 8,140 → 8,135 | 77,406 → 77,426 |

The rule does what it promises for the parcels it keeps: 480 to 1,380 fewer re-routed parcels (K4) per week, and in C2 three fewer missed parcels. It does not delay the trailer it keeps a parcel for. It does change timing elsewhere: a kept parcel occupies that trailer's loader, and that can move a later D1 hand-over by a few minutes. In C1, C2 and D2 this leaves one or two more trailers after P (for example, in C2 T81-D01 was not handed over by D1 at d1 17:41, 4 minutes before P; it left at d1 17:47, 2 minutes after P). On the team's KPIs: a clear gain on K4 in every case; on K5 three fewer missed parcels in C2 and 16 more in D2 (out of 26,650); on K1 one or two more trailers after P in C1, C2 and D2. The rule stays on in the agentic preset (decided 12 December, after these numbers). The switch `DSR4_refuse` turns it off.

## SLR8 · Load refuses a new trip when the parcel's fallback is no worse

*Request.* A parcel cannot make its trailer and no backup trip of its freight group can take it, so Sorting asks Load for any other trip that stops at its station.

*Today's answer (switch off).* Any trip that stops there on time, has room and can still load it by its limit.

*Refusal rule (`SLR8_refuse`).* Load takes the trip k′ unless

    T_k′ + W_OV · [k′'s door floor is full]  ≥  F_i      or      P_k′ − P_orig,i > 1,440 min

- T_k′: when k′ delivers the parcel at its station (P_k′ plus the drive time);
- F_i: when the parcel reaches its station if it misses its trailer at its cut-off and rides its fallback trip (D5's rule);
- P_orig,i: the planned departure of the parcel's first trip ("more than a day late" guard).

*Answer.* yes / partly / no per trailer, destination and minute; accepted answers carry the parcel-minutes saved against the fallback, refusals carry the comparison.

*KPIs.* R (a trip Load gives counts as a re-routed parcel, K4), M, D, O.

*What it does in the ten cases.* It refuses no parcel. Every trip SLR8 offers is already on time, has room counted from all its planned parcels, and can be loaded by its limit, so the fallback trip is never better. The rule is kept because it states when a refusal would pay off; the counts are in the logs.

## SIR1 · Inbound keeps a helper crew when sending it home would make parcels miss

*Request.* The loop reaches its soft cap (90% of 500 parcels), so Sorting asks Inbound to slow the unloading. The only way to slow it is to send the helper crews (I3) back to their own bays.

*Today's answer (switch off).* Every helper crew goes home.

*Refusal rule (`SIR1_refuse`).* For each helper crew h at the bay of truck j, with n_j parcels still in the truck (unloaded at u = 15 a minute alone, 1.8 × u with the helper), Inbound keeps the helper if

    Σ_i∈miss (F_i − T_i)  >  W_OV · n_j · (1 − 1/1.8)

- miss: the parcels in j for a trailer k whose cut-off c_k they reach only with the helper (spread evenly over the rest of the unload, as in Inbound's report);
- T_i: their delivery on k; F_i: their fallback (D5's rule);
- the right side: the helper's extra parcels on the full loop, two extra laps each.

*Answer.* yes (all helpers home), partly (some kept), no (all kept, or no helper active), with each helper's valuation.

*KPIs.* U (keeps the loop below the level at which unloading pauses, K3), M, H, O.

*What it does in the ten cases.* SIR1 is never sent: in the agentic runs the loop peaks at 275 to 413 of 500 parcels (kpi.json, K3) and never reaches its soft cap of 450. A test run with the cap lowered (`loop_soft_cap_share` 0.4, C2) sent SIR1 15 times; every helper's valuation showed no parcel would miss, so every crew went home. The setting `loop_soft_cap_share` in `code/settings.py` makes this test repeatable.
