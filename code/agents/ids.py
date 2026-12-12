"""
ids.py  -  the names the agents use: functions, decisions, messages and requests
=================================================================================
Messages  <From><To>M<n>  (numbered per sender): information one agent sends to another; no answer is expected.
Requests  <From><To>R<n>  (numbered across all agents): an ask for a decision the receiver owns; the receiver ACCEPTS or DECLINES it.
Decisions I1..I3, S1..S4, L1..L4, D1..D6: what each agent decides on its own.
I = Inbound, S = Sorting, L = Load Planning, D = Dispatch.
"""
AGENTS = {"I": "Inbound", "S": "Sorting", "L": "Load", "D": "Dispatch"}

MSG = {
    "ISM1": ("I", "S", "Demand per period"),
    "ISM2": ("I", "S", "Unloading speed per bay"),
    "ILM3": ("I", "L", "Delayed truck"),
    "ILM4": ("I", "L", "Parcel mix"),
    "IDM5": ("I", "D", "Inbound bay availability"),
    "IDM6": ("I", "D", "Delayed truck"),
    "IDM7": ("I", "D", "Parcel mix"),
    "IDM8": ("I", "D", "Yard hold time"),
    "IDM9": ("I", "D", "Inbound arm assigned"),
    "SIM1": ("S", "I", "Loop capacity"),
    "SIM2": ("S", "I", "Arm buffer"),
    "SLM3": ("S", "L", "Live load per trailer"),
    "SDM4": ("S", "D", "Floor level per bay"),
    "SDM5": ("S", "D", "Expected cycle time incl. recirculation"),
    "LIM1": ("L", "I", "Parcel-route assignment with slack"),
    "LIM2": ("L", "I", "Route closure"),
    "LSM3": ("L", "S", "Primary / alternate routes"),
    "LSM4": ("L", "S", "Order to sort"),
    "LSM5": ("L", "S", "Parcel mix"),
    "LSM6": ("L", "S", "Pick order of missed parcels + destination truck"),
    "LDM7": ("L", "D", "Load plan"),
    "LDM8": ("L", "D", "Routes"),
    "LDM9": ("L", "D", "Due times"),
    "DIM1": ("D", "I", "Dispatch schedule"),
    "DIM2": ("D", "I", "Outbound bay availability"),
    "DSM3": ("D", "S", "Floor full: recirculate up to 2 laps"),
    "DSM4": ("D", "S", "Arm-bay assignment"),
    "DSM5": ("D", "S", "Dispatch plan"),
    "DSM9": ("D", "S", "U - 15 reached: send to alternate"),
    "DLM6": ("D", "L", "Missed parcels data"),
    "DLM7": ("D", "L", "Bay availability"),
    "DLM8": ("D", "L", "Truck buffer: spare space on each trailer"),
}
REQ = {
    "SIR1": ("S", "I", "Slow or pause unloading: loop capacity full"),
    "IDR2": ("I", "D", "Move trailer to a door on the arm where most of its parcels come in"),
    "SDR3": ("S", "D", "Dock trailer early: 40% of its parcels are sorted"),
    "DSR4": ("D", "S", "Send the stragglers holding up a load stage to an alternate"),
    "DIR5": ("D", "I", "Start inbound trailer sooner: it feeds an at-risk trailer"),
    "LIR6": ("L", "I", "Start inbound trailer sooner: its trip is near cut-off"),
    "LDR7": ("L", "D", "Hold trailer k, or take n missed parcels"),
    "SLR8": ("S", "L", "No feasible alternate left: assign a new trip"),
}
DEC = {
    "I1": ("I", "Truck release order (Prio: the baseline rule, same as conventional)"),
    "I2": ("I", "Hold in yard (inactive: Prio is the baseline rule)"),
    "I3": ("I", "Unloading speed (crew help)"),
    "S1": ("S", "Primary / alternate trip"),
    "S2": ("S", "Recirculate when floor full"),
    "S3": ("S", "Loop admission"),
    "S4": ("S", "Admission of missed parcels"),
    "L1": ("L", "Primary / alternate route per freight group"),
    "L2": ("L", "Change route (stops in trip)"),
    "L3": ("L", "Missed-parcel pick-up order"),
    "L4": ("L", "Planning buffer"),
    "D1": ("D", "Pull / delay dock time"),
    "D2": ("D", "Arm-bay assignment"),
    "D3": ("D", "Hold trailer"),
    "D4": ("D", "Loading speed (loader help)"),
    "D5": ("D", "When to take missed parcels"),
    "D6": ("D", "Ignore LIFO and move ahead"),
}
assert len(MSG) == 32 and len(REQ) == 8 and len(DEC) == 17
