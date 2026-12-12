"""Checks of the hub dashboard and the KPI page of one run (needs: pip install playwright; playwright install chromium).
    python planning_tools/check_dashboards.py outputs/C1 [outputs/C2 ...]
Hub dashboard:     window.hubDash.check() must return four zeros (parcel counts, left behind, loaded counts, load order).
KPI page:          opens without errors and shows the six KPI charts; the totals on it equal the Summary sheet (late departures, rerouted, missed, outstanding, overflow).
Exit code 1 if anything differs."""
import json
import sys
from pathlib import Path
import pandas as pd
from playwright.sync_api import sync_playwright


def main(folders):
    bad_total = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        for f in folders:
            d = Path(f).resolve(); errs = []
            pg = b.new_page(viewport={"width": 1400, "height": 900})
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto((d / "hub_dashboard.html").as_uri()); pg.wait_for_function("window.hubDash !== undefined", timeout=120000)
            pg.evaluate("window.hubDash.pause()")
            chk = pg.evaluate("window.hubDash.check()")
            ok_hub = all(v == 0 for v in chk.values())
            # KPI page: opens, shows the six charts with this case selected, and its totals equal the Summary sheet
            kp = d.parent / "kpi_dashboard.html" if (d.parent / "kpi_dashboard.html").exists() else d / "kpi_dashboard.html"
            kerr = []; pg.on("pageerror", lambda e: kerr.append(str(e)))
            pg.goto(kp.as_uri() + "#" + d.name); pg.wait_for_timeout(800)
            n_ch = pg.eval_on_selector_all("section.chart", "e=>e.length"); on = pg.eval_on_selector_all(".scen .chip.on", "e=>e.map(x=>x.textContent)")
            k = json.loads((d / "kpi.json").read_text()); sm = pd.read_excel(d / "hub_results.xlsx", sheet_name="Summary", header=None).iloc[:, :2]
            g = lambda key: float(sm[sm[0].astype(str).str.contains(key, regex=False)].iloc[0, 1])
            ties = (sum(k["k1"]["late"]) == g("Trailers held past planned") and sum(k["k4"]["rerouted"]) == g("Parcels Sorting re-routed") and sum(k["k5"]["missed"]) == g("Parcel misses over the whole")
                    and k["k5"]["outstanding"] == g("STILL OUTSTANDING") and (not k["k6"]["staging"] or sum(k["k6"]["overflow"]) == g("OVERFLOW: both boxes")))
            ok_kpi = n_ch == 6 and any(x.startswith(d.name) or (d.name == "BASE" and x == "No scenario") for x in on) and ties and not kerr
            ok = ok_hub and not errs and ok_kpi
            bad_total += 0 if ok else 1
            print(f"{d.name}: hub replay {chk}  |  page errors: {errs[:2]}  |  KPI page: {n_ch} charts, selected {on}, totals = Summary: {ties}, errors {kerr[:2]}  ->  {'OK' if ok else 'MISMATCH'}")
            pg.close()
        b.close()
    return 1 if bad_total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["outputs/C1"]))
