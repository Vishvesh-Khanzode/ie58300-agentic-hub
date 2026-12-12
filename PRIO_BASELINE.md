# hub final baseline - prio: Prio is the Inbound baseline rule (copy of hub_final_baseline_demand_spikes, 2026-12-07)

Copy of `HUB\hub_final_baseline_demand_spikes\hub`; the teammate's folder is unchanged. Every changed line is marked `PRIO_HOOK`.
Same hook as `HUB\hub v final - prio`, but **Prio is now the default** and FCFS is the comparison option.

## What changed
- `hub.py`: `--inbound-rule {prio,fcfs}`, default **prio** -> `outputs\<case>\`; `--inbound-rule fcfs` -> `outputs_fcfs\<case>\`. Passes the Prio key to sorting.
- `inbound.py`: `BayConfig.rule` / `plan_path`; `simulate_bays` switches on the rule. FCFS-order check skipped under Prio.
- `sorting.py`: `try_start_key` (rec S-6): a freed inbound bay takes the yard trailer with the lowest Prio key.
- `inbound_prio.py`: added. Key = (needed-by score in 5-min bands, load stage, arrival, id). Needed-by = U - 15 of the planned outbound trailer (truck_plan.xlsx Replay_Groups), so the old ready times in inputs\inbound_assignment.xlsx are not used by Prio.
  New: the D-case extra trailers (ids `...-Xjj`, not in the plan) get the score of the planned groups of the same period and destination.
- `planning_tools\run_all_rules.py` (all cases, both rules) and `planning_tools\compare_rules.py` (-> `outputs\prio_vs_fcfs.csv`).
- Team's original FCFS outputs kept in `outputs_team_fcfs_original\`. FCFS here reproduces them exactly (all 10 kpi.json identical).

## Run
```
cd "C:\Users\menka\Desktop\DEMHS\HUB\hub final baseline - prio\hub"
python hub.py --case C2                       # Prio (baseline)  -> outputs\C2\
python hub.py --case C2 --inbound-rule fcfs   # FCFS (comparison) -> outputs_fcfs\C2\
python planning_tools\compare_rules.py        # table of both
```
Browser: double-click `outputs\kpi_dashboard.html` (Prio, all cases) or `outputs_fcfs\kpi_dashboard.html`; one case: `outputs\<case>\hub_dashboard.html`.

Checks: all pass for both rules except "Assign at arrival: rules reproduce the plan on the planned counts" in D1-D3, which is False in the team's FCFS run too (not caused by Prio).
