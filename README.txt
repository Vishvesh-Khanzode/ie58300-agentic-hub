Agentic Sorting Hub - consolidated project (X-legs hub)
=======================================================
Layout: the X-legs hub is given (two inbound arms NW/SE with 2 bays each, a sorting loop, two outbound arms NE/SW with 3 bays each, 25 / 50 / 75 m from the loop, the bay floor beside each trailer; two missed-parcel staging boxes west and east of the loop). The study does not compare layouts.

Run
    python hub.py                 everything with NO scenario selected (case BASE = the baseline hub, outputs/BASE/), then the live dashboard opens
    python hub.py --case C1       Inbound delay: C1 normal (20% of trailers late, mean 20 min), C2 routine variation (30% late, mean 45 min)  ->  outputs/<case>/
    python hub.py --case BC1      Bay closure: random closures of inbound bays (12% of the 8 days) and outbound bays (9%), one of each at a time, never together  ->  outputs/BC1/
                                  (--closure-seed N draws another set of closures; default 583)
    python hub.py --case D1       Demand variation: the destination mix on the inbound trailers differs from the plan, every trailer keeps its load and arrival
                                  (D1 normal: 20% of 2-hour periods, 100-200 parcels moved; D2 routine: 35%, 200-400; D3 severe: 50%, 300-600)  ->  outputs/<case>/
                                  (--demand-seed N draws another set of changes; default 583)
    python hub.py --case R1       Road closure: a road between two stations is closed for 2 hours, known before the day; a trailer that would drive it cannot reach
                                  the stops after it (R1: 1 closure on 1 day of days 1-6; R2: 2 closures a day on 3 days of days 1-6; R3: 2 closures a day, every day)  ->  outputs/<case>/
                                  (--road-seed N draws another set of closures; default 583)
    python hub.py --no-open       same, without opening the browser
    python hub.py --no-lifo       parcels are loaded as they arrive instead of last stop first
    python hub.py --no-alternates Sorting never re-routes: every parcel stays on the trip the plan chose (the comparison run)
    python hub.py --no-staging    no staging boxes: parcels left behind need a backup truck (the comparison run)
    python hub.py --early-full    comparison run (version-2 rule): a full trailer leaves as soon as it is loaded, even before P
    python hub.py --replan        re-make inputs/truck_plan.xlsx first (about 14 minutes)
    python load_planning.py alternates --plan inputs/truck_plan.xlsx --due-xlsx inputs/due_times.xlsx
                                  re-make only the alternates of the plan (about 1 minute; no new solve: trips, doors, P, L, U stay), then dispatch.py again.
                                  --alt-rule old gives back the version-2 list exactly (see "Alternates" below)
  Switches (values are unchanged by default):  --U 10  --floor-capacity 600  --floor-rate 10  --load-rate 12  --alt-laps 3  --days N  --out folder  --delay-seed 583  --demand-seed 583  --closure-seed 583  --road-seed 583
  Comparison switches for the operating procedures (see OPERATING_PROCEDURES.txt): --no-backpressure  --no-stage-overflow  --loop-capacity N (test only)  --no-reassign

Timing (final conventional baseline)
    Hub time = planned time from an inbound trailer's arrival to its parcels loaded = 155 min (was 105; Slack_new, measured in the hub runs):
        wait for an inbound bay 40 (was 25) + unload 60 + conveyors and loop 5.4 (was 4.1; 2 extra laps) + load and close 45 (was 15) = 150.4, rounded up to 155.
    Customer due time = scheduled arrival + 155 + drive time + 180 min promise slack: every due time is exactly 50 min later than in version 2.
    PLAN:      the last parcel of a trip is planned at the door by P - 45 (PlanConfig.close); planned ready at the doors = arrival + 110.
    EXECUTION: Sorting sends a parcel to a trailer until U - 15 (SortingConfig.close_min); the trailer docks at P - 120.
    DISPATCH:  a trailer leaves at max(P, ready) and never after U = min(L, P + 30, next dock at its door - 10): it may be held at most 30 min.
               Every trailer leaves at or after P, full trailers too (professor's rule; version 2 let a full trailer leave early: --early-full).
    The due times, the truck plan (43 trips a day, design volume mean, planned limit 1,000), the alternates and the dispatch windows were re-made
    with these values (python hub.py --replan). Changes and results: FINAL_BASELINE.txt.

Alternates (baseline plan, made before the week)
    Every freight group (destination x ready hour) has its planned trip(s) and up to 2 alternates: other trips of the same schedule that stop at its destination.
    No new trips are made. Every one of the 135 groups has at least one alternate (version-2 rule on the version-2 plan: 40 of 136). Slots are filled best first:
        1 the version-2 alternates, unchanged (later trips, on time for the first parcel of the hour)            altN_type "on time"
        2 other trips on time for the first parcel of the hour, also ones leaving before the planned trip      altN_type "on time"
        3 trips on time for the last parcel of the hour (due + 60 min)                                          altN_type "on time, end of hour"
        4 only if a group has none of these: the trip that arrives earliest, marked late (27 groups)           altN_type "late"
    Live code is unchanged: Sorting only uses an alternate that reaches the stop by that inbound group's own due time (so type 3 only for the parcels it suits,
    type 4 never); assign at arrival uses the list in its order, then rolls. Results of all cases with the old and the new list: ALTERNATES_CHANGE.txt.

Folder
    hub.py              the hub: calls the four functions, writes hub_results.xlsx, the hub dashboard and kpi.json (the six KPIs of the run), and refreshes the KPI page
    inbound.py          INBOUND        arrival model (python inbound.py writes inbound_assignment.xlsx), yard queue, 4 inbound bays
    load_planning.py    LOAD PLANNING  due times, daily trip schedule, planned trip + alternates per freight group, reading the plan
    dispatch.py         DISPATCH       door per trip, dock / P / L / U, hold limit, when a trailer leaves
    sorting.py          SORTING        arm -> loop -> outbound arm -> bay floor -> trailer; LIFO load order, floor worker, loader
    dashboard/          hub_page.py + the hub dashboard template; kpi_page.py + the KPI page template (outputs/kpi_dashboard.html, one page for all the cases run)
    inputs/             inbound_assignment.xlsx, truck_plan.xlsx (made by inbound.py and by load_planning.py + dispatch.py)
    outputs/            everything the hub writes
    scenarios/          the precomputed scenarios (inbound_delay.py = the team's reference file, bay_closure.py = random bay closures, demand_mix.py = demand variation D1-D3, road_closure.py = road closures R1-R3, __init__.py = registry, buttons and how a case is applied)
    planning_tools/     scenarios.py, verify.py, build_inbound_week.py (helpers used while the plan was made; not needed to run the hub)
    archive/            the three files this folder replaced (inbound_model.py, bay_model.py, hub_model.py)

INBOUND BAYS - changeover (in the baseline)
    Four bays, one yard queue (first come, first served), U = 10 parcels/min per bay. After a trailer has unloaded all its parcels and left, its bay is blocked for a 10-minute
    CHANGEOVER (BayConfig.changeover_min in inbound.py); the next trailer cannot start there before unloading end + 10 min. The bay model is re-run every time the hub runs, so the
    hub always sees it. The hub dashboard shows it: the bay turns amber and hatched (card, door in the drawing, row on the trailer board, legend) with a countdown to when it is free.
    The truck plan (dock windows, P / L / U) was NOT rebuilt for this: inbound parcels now reach the hub later, so the plan has less slack.
    Bay_Summary in bay_assignment.xlsx shows busy hours, changeover hours and utilisation with and without changeover; Truck_Bay_Log has "bay_free_again_at".

DISASTER MANAGEMENT - always-on operating procedures (full text: OPERATING_PROCEDURES.txt)
    Active in every run, whatever the scenario. 1. A bay (inbound or outbound) is unavailable -> the trailer waits in the truck yard (a trailer already at the bay finishes; no new trailer starts in the closure window).
    2. The sorting loop / inbound arm is full -> unloading on that arm pauses until there is room. 3. Both missed-parcel staging boxes are full -> the parcel overflows into the box beside its arm
    (the box goes above 200 and the Summary counts it). 4. The parcels per inbound trailer and destination differ from the plan (demand variation) -> ASSIGN AT ARRIVAL: the plan's
    execution rules place them (planned trip, alternate 1, 2, roll; room 1,200); trips, doors, P, L, U and due times do not move.
    5. A road between two stations is closed (known before the day) -> ROAD CLOSED: a trailer that would drive it while it is closed cannot reach the stops after it;
    their parcels go to another trip of their freight group that avoids the road, arrives by the due time and has room, else they are left at the trailer's bay and go
    to the staging box (next day, same shift). The trailer still leaves at its time and serves the stops before the road; the plan does not move.
    The Summary shows what each procedure did in the run; the checks prove the run completes and every parcel is accounted for.

Where the two input files come from
    inbound_assignment.xlsx   python inbound.py --days 30 --seed 42 --out inputs   (the team's file is the 7-day cut of this, see planning_tools/build_inbound_week.py)
    truck_plan.xlsx           python load_planning.py due ... ; python load_planning.py plan ... ; python dispatch.py ...   (hub.py --replan does all three)
  The hub only READS these two files, so a normal run takes seconds.

SORTING - what it decides and what it optimises (baseline = Option A, rule-based; the agentic version will replace the rules, not the interfaces)
    Given to Sorting (decided elsewhere): the layout, belt speeds and capacities; the primary trip of every parcel and its alternates (Load Planning);
        the door of every trip, its dock / P / L / U and when a trailer leaves (Dispatch); the stops of each route, hence the load order (Load Planning); when parcels
        are released onto the arm (Inbound).
    Sorting decides, for every parcel, at the outbound junction:
        1. Primary trip or alternate trip. The parcel goes to its primary trip unless it cannot make it: it would reach the bay after the cut-off (U - 15 min), or the
           trailer's loader could not finish the work ahead of it by U (work ahead = parcels committed to this and the earlier load stages that are not loaded yet, at the loader speed),
           or the bay floor is full and its extra laps are used up. Then Sorting takes the other trips of its freight group (second planned trip, alternate 1, alternate 2),
           the first trailer of each that is still open, and keeps those that can still take it (cut-off, 1,200 capacity, due time, load stage still open, loader can finish by U).
           The earliest-departing one wins. At most 2 re-routes per parcel.
        2. Ride or go. The bay of the alternate trip is assigned once the previous trailer at that bay has left (its latest departure U). A parcel that is early rides the loop
           (up to 3 laps, --alt-laps) until the bay is assigned. Then it goes to that bay's trailer if the trailer is docked and its stop's turn has come, otherwise to the bay floor.
        3. Where it lands. Trailer or bay floor; floor full: up to 2 extra laps, then the overflow floor. If no alternate can take it, it stays on its primary trip (and may be left behind).
    Objective (in this order): minimise (1) parcels left behind (not loaded by U); (2) trailers held past P and how long (the delay Dispatch has to absorb);
        (3) the sorting effort it costs: parcels re-routed, extra laps, overflow-floor parcels, loop congestion.
    Subject to: loop capacity 200, floor capacity per bay (600, a placeholder), conveyor-to-floor speed 10 parcels/min per bay, loader (floor to trailer) 12 parcels/min per bay, staging box to loop 10 parcels/min, trailer capacity 1,200,
        every parcel delivered by its due time (alternates must still arrive in time), load order last stop first (LIFO).
    What it reports (hub_results.xlsx): Summary (re-routed parcels, left behind and why), Outbound_Trucks (rerouted_in / rerouted_out per trailer), Reroutes (from which trip to which).

    Missed-parcel staging (on by default): a parcel left behind (not loaded by U) is put in the staging box beside its outbound arm when its trailer leaves (instant transfer;
        west box next to the south-west arm, east box next to the north-east arm, 200 parcels each). Dispatch gives it the earliest trip of the plan that stops at its destination,
        departs on or after the start of the same shift on the next plan day and has room (planned load + staged <= 1,140), shift 1 misses choosing first, then shift 2, then 3.
        The box puts parcels on the loop at 10 parcels/min once that trailer has docked (shift 1 first); they go through Sorting like any parcel (re-routes, laps, floor), and if
        they are missed again they are staged again. If the box beside the arm is full the parcel goes to the other box; both boxes full or no trip with room means a backup truck (counted in the Summary). Because the model needs to know the staged
        parcels to compute the loop, it runs in passes until the same parcels are staged on the same trips (2 passes usually).
        Reports: Summary (MISSED-PARCEL STAGING block), Missed_Staging (per missed shift, trailer, destination: box, trip, times), Staging_Daily.
    Not changed: floor limit (600, soft overflow, existing re-route triggers), dock window 120 min, no re-planning of the trip schedule.

Changing one function: edit only its file (settings are in the first section of each file: Config, BayConfig, SortingConfig, the constants at the top of dispatch.py, PlanConfig).
Time convention in all files: minutes from 06:00 on day 1.

Dashboards: scenario buttons under the clock ("No scenario" = the baseline run; Inbound delay with C1 / C2; Bay closure with BC1; Demand variation with D1 / D2 / D3; Road closure with R1 / R2 / R3; each case opens its own run; with no scenario selected no case is highlighted below a lit "No scenario" button); the hub map has a TRUCK YARD box (top left) with the trailers waiting for a bay (late ones in red, closed bays and waiting outbound trailers when a closure is active);
inbound bays show Closed / Paused (loop full) / Changeover / Unloading;
in a D case an inbound trailer whose mix differs from the plan shows "mix A +21 · B -21" (inbound bay card, yard tooltip) and an outbound bay card shows
"Assigned at arrival: plan N -> now M parcels" when procedure 4 changed that trailer's load.
In an R case the legend lists the road closures, the clock line shows "road E-F closed until 19:00" while a road is closed, and the card of a trailer a closure hits says
"Road E-F closed: stop F cut from this trailer - N parcels wait on the floor for the staging box (next day)".

KPI page (outputs/kpi_dashboard.html, link "KPI page" on the hub dashboard; rebuild: python dashboard/kpi_page.py outputs): one page for all the cases run, with the same buttons (No scenario, Inbound delay C1/C2,
Bay closure BC1, Demand variation D1-D3, Road closure R1-R3); it shows the six KPIs of the selected case as charts, with the baseline (No scenario) as a marker beside every bar, and a table of all cases:
  1 late departures (trailers leaving after P, per day)   2 inbound hold time (minutes in the truck yard per trailer, per day of arrival)   3 unloading time delay (minutes unloading stood still because the loop was full, per day)
  4 rerouted parcels (per day)   5 missed parcels (per day; missed the bay / not loaded by U / stop cut by a closed road)   6 missed-parcel overflow (parcels into a full staging box, per shift, with the average per shift).
Definitions are in dashboard/kpi_page.py and under every chart. The indicators of the hub dashboard (parcels sorted so far, trailers at bays, parcels in staging boxes, waiting for the load order, ...) stay as they are.
There is no separate inbound-bays page: the hub dashboard shows the inbound bays, the yard and the closures.

Adding another scenario button: SOP_ADD_SCENARIO_PROMPT.txt (a prompt to paste to Claude together with the scenario files). Checks: planning_tools/check_dashboards.py, planning_tools/compare_cases.py.
