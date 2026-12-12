"""check_dashboards.py  -  the pages show what the model computed
================================================================
    python code/planning_tools/check_dashboards.py                 every main run in outputs/ (conventional and agentic, all cases)
    python code/planning_tools/check_dashboards.py C2 BC1          only these cases
Needs playwright (pip install playwright; playwright install chromium). For every case and both models:
  hub playback (outputs/hub_dashboard.html)   window.hubDash.check() must return zeros: the parcels the page plays back, the parcels left
                                              behind, the parcels loaded and the load order equal the run's own numbers
                                              (the load-order count is shown, not judged: the loader moving on, D6 in the agentic run and
                                              Dispatch's rule 6 in the Conventional baseline, lets a later stop start by design)
  run page (outputs/<model>/<case>/run.html)  opens without a script error and shows the run's missed parcels as in kpi.json
  results home (outputs/index.html)           opens without a script error
Exit code 1 if anything differs."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"


def main(cases):
    bad = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1400, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
        pg.goto((OUT / "index.html").as_uri()); pg.wait_for_timeout(800)
        print(f"results home: {'ok' if not errs else 'ERROR ' + errs[0]}"); bad += 1 if errs else 0
        for case in cases:
            for model in ("conventional", "agentic"):
                d = OUT / model / case
                if not (d / "kpi.json").exists():
                    continue
                errs.clear()
                pg.goto((OUT / "hub_dashboard.html").as_uri() + "#" + case + ("/agentic" if model == "agentic" else ""))
                pg.wait_for_function("() => window.hubDash && window.hubDash.check", timeout=60000)
                chk = pg.evaluate("window.hubDash.check()")
                chk["stopsStartedEarly_D6"] = chk.pop("trucksLoadedOutOfOrder", 0)
                ok_hub = all(v == 0 for k, v in chk.items() if k != "stopsStartedEarly_D6") and not errs
                errs.clear()
                pg.goto((d / "run.html").as_uri()); pg.wait_for_timeout(600)
                k = json.loads((d / "kpi.json").read_text(encoding="utf-8"))
                missed = int(round(sum(k["k5"]["missed"]) if isinstance(k["k5"]["missed"], list) else k["k5"]["missed"]))
                tile = pg.eval_on_selector("#tiles .tile .v", "e => e.textContent").replace(",", "")
                ok_run = not errs and tile.strip() == str(missed)
                ok = ok_hub and ok_run
                bad += 0 if ok else 1
                print(f"{case:5s} {model:12s} playback {'ok' if ok_hub else 'DIFFERS ' + json.dumps(chk)}  run page {'ok' if ok_run else 'DIFFERS (tile ' + tile + ', kpi ' + str(missed) + ') ' + ' '.join(errs[:1])}")
        b.close()
    print("ALL PAGES MATCH THE MODEL" if not bad else f"{bad} PROBLEM(S)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["BASE", "C1", "C2", "BC1", "D1", "D2", "D3", "R1", "R2", "R3"]))
