# data/

The inputs every run reads. Nothing in this folder is changed by a run.

| File | What it holds | How it was made |
|---|---|---|
| `inbound_assignment.xlsx` | The inbound week: 1,668 trucks over 7 days, the parcels on each truck by destination type, arrival times, and the plan links (Plan_Link, Truck_Priority sheets) | `code/inbound.py` (inbound model), then `code/make_plan_inputs.py --links-only` |
| `due_times.xlsx` | Due time of every freight group (destination x ready hour) at its station | `code/load_planning.py due` |
| `truck_plan.xlsx` | The outbound plan: 155 trips a day (1,097 outbound trailers over the week), their stops, planned departure P, latest safe departure L, limit U, door and dock time, and which parcels each trailer takes | `code/load_planning.py plan`, then `code/dispatch.py` (doors and dispatch windows) |
| `due_output/` | Charts and a copy of the due times from the due-time step | `code/load_planning.py due` |
| `*.png` | Charts of the inbound demand (per period, per day, type mix, arrival schedule) and the door plan | `code/inbound.py`, `code/dispatch.py` |

**Re-making the plan is optional.** `python code/hub.py --replan` re-makes `truck_plan.xlsx` from the inbound file (about 14 minutes; needs `scipy` and `highspy`). Every result in `outputs/` was made with the files as they are here.

**Seeds of the cases.** The cases change the week in a fixed, repeatable way. The seeds are command-line options of `code/hub.py`, all 583 by default: `--delay-seed` (inbound delays, C1 and C2), `--closure-seed` (bay closures, BC1), `--demand-seed` (demand spikes, D1 to D3), `--road-seed` (road closures, R1 to R3). The order of parcels inside a truck uses `--seed` (default 1). The same seeds give the same late trucks, closures and spikes in both workflows. Each run writes the seeds it used to `settings_used.json` in its output folder.
