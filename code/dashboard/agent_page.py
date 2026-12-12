"""
agent_page.py  -  the agent communication page (one page for all agentic cases)
===============================================================================
Every agentic run writes outputs/agentic/<case>/agents.json and agents.js (agents/policy.py). This page,
outputs/agent_communication.html, shows one case at a time: which agents talk to each other and how much, every request and its answer,
the decisions each agent took, the plan rounds, activity over time, and the full log with filters. The page embeds a small index of every case
and loads the log of the case on view from agentic/<case>/agents.js (a script file, so it also works when the page is opened from disk).
Rebuild it without a run:  python dashboard/agent_page.py outputs
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _brief(p: Path):
    if not p.exists():
        return None
    k = json.loads(p.read_text(encoding="utf-8"))
    s = lambda a: float(sum(a))
    arrived = max(1.0, s(k["k2"]["arrived"]))
    return {"late": s(k["k1"]["late"]), "holdMean": s(k["k2"]["wait_sum"]) / arrived, "paused": s(k["k3"]["paused_min"]),
            "rer": s(k["k4"]["rerouted"]), "missed": float(k["k5"].get("outstanding", 0)), "late1d": float(k["k5"].get("late1d", 0)), "ovAvg": float(k["k6"]["avg_overflow"]), "peak": int(k["k3"]["loop_peak"])}


# HUB_140K_AG 2026-12-09: "missed" above = K5 missed OUTSTANDING at the end of the run; late1d = parcels more than a day late.


def write_comm_page(root: Path, groups: list, template: str | None = None) -> Path | None:
    root = Path(root)
    sys.path.insert(0, str(HERE.parent))
    from agents.ids import AGENTS, DEC, MSG, REQ
    idx = {}
    files = {f.parent.name: f for f in sorted(root.glob("agentic/*/agents.js"))}
    files.update({f.parent.name: f for f in sorted(root.glob("agentic/*/agents.json"))})
    for _, f in sorted(files.items()):
        txt = f.read_text(encoding="utf-8")
        d = json.loads(txt if f.suffix == ".json" else txt[txt.index("]=") + 2:].rstrip().rstrip(";"))   # agents.js: window.AGENTS["C2"]={...};
        c = f.parent.name
        idx[c] = {"text": d.get("text", ""), "summary": {k: d["summary"][k] for k in ("links", "requests_table", "decisions_table", "messages", "n_items")},
                  "rounds": d.get("rounds", []), "kpi": {"conv": _brief(root / "conventional" / c / "kpi.json"), "ag": _brief(f.parent / "kpi.json")},
                  "hub": (root / "conventional" / c / "hub_data.js").exists()}                     # its conventional run is in the one hub dashboard
    if not idx:
        return None
    html = template if template is not None else (HERE / "agent_comm_template.html").read_text(encoding="utf-8")
    data = {"groups": groups, "cases": idx, "base": "BASE", "agents": AGENTS,
            "msg": {k: list(v) for k, v in MSG.items()}, "req": {k: list(v) for k, v in REQ.items()}, "dec": {k: list(v) for k, v in DEC.items()}}
    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n'
            + html.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":"))) + "\n</html>\n")
    path = root / "agent_communication.html"
    path.write_text(page, encoding="utf-8")
    return path


if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))
    import scenarios
    r = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "outputs")
    print(write_comm_page(r, scenarios.catalog()))
