"""Sensitivity to DC ground return. Distribute negative return at the two PGND pads."""

import csv

from solve import extract, root, solve

g = extract("GND")
with (root / "ground.csv").open("w") as f:
    w = csv.writer(f)
    w.writerow(["maxTriangle_mm2", "pin", "rise_mV"])
    for area in [0.04, 0.015, 0.006]:
        val = solve("GND", g, "U600.24", 4.4, 0, 0, area)
        for p, v in sorted(val.items()):
            w.writerow([area, p, 1000 * v])
        v = [1000 * y for x, y in val.items() if x.startswith("U300")]
        print(area, len(v), min(v), max(v), flush=True)
        f.flush()

with (root / "sweep.csv").open() as table:
    for row in csv.DictReader(table):
        if float(row["maxTriangle_mm2"]) != 0.0005:
            continue
        worst = float(row["Vworst_neg2pct"]) - max(v) / 1000
        print(row["net"], "at -2% with maximum DC ground rise", round(worst, 5), "V")
        if worst < float(row["Vmin_spec"]):
            raise SystemExit("Insufficient DC margin after return drop")
