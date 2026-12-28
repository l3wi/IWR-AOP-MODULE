"""Feed extracted drop from the nominal 1-V PDN into a reduced positive-RC network.
Fixed 1 V on FB600.2. This is NOT a PMIC model. Sweep durations and compare two max steps."""

import csv
import gzip
import itertools
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

values = {
    x.get("ref"): x.findtext("value")
    for x in ET.parse("netlist.xml").findall("./components/comp")
}
groups = [
    (5.8, ["C313", "C341", "C622"]),
    (42, ["C312", "C620", "C624"]),
    (0.9, [f"C{n}" for n in [314, 315, 316, 317, 318, 319, 342, 343, 344]]),
]
for nominal, refs in groups:
    assert (
        abs(
            sum(
                float(values[x][:-2]) * {"uF": 1, "nF": 0.001}[values[x][-2:]]
                for x in refs
            )
            - nominal
        )
        < 1e-6
    )
with open("terminal.csv") as terminals:
    data = {
        q["pin"]: float(q["drop_from_feedback_mV"]) / 2.5
        for q in csv.DictReader(terminals)
        if q["net"] == "1V0_R" and float(q["A"]) == 2.5
    }
print([(p, values[p.split(".")[0]]) for p in sorted(data) if p.startswith("C")])
# With remote feedback, TP605 and C624 can sit ABOVE nominal. Anchor the
# ladder to the post-bead pad and charge no credit for DC compensation.
r = np.diff([data["FB600.2"], data["TP605.1"], data["C624.1"], data["U300.H16"]])
print("R segments mOhm", r)
assert (r > 0).all()


def run(a, d, c, dt, folder):
    s = f"""1V0_R | three-section RC from 20 C sheet solve | uncompensated FB600.2
Videal fb600 0 1
R1 fb600 tp605 {r[0]:.10f}m
R2 tp605 mid {r[1]:.10f}m
R3 mid ball {r[2]:.10f}m
Rct tp605 ct 5m
Ct ct 0 {5.8 * c}u
Rcm mid cm 2m
Cm cm 0 {42 * c}u
Rcb ball cb 5m
Cb cb 0 {0.9 * c}u
Iload ball 0 PULSE(0.1 {a} 2u 1u 1u {d}u 100u)
.control
set wr_singlescale
set numdgt=12
tran {dt}n {d + 14}u 0 {dt}n
wrdata pulse.dat v(tp605) v(mid) v(ball)
echo END_OK
quit
.endc
.end
"""
    (folder / "pulse.cir").write_text(s)
    z = subprocess.run(
        ["ngspice", "-n", "-b", "pulse.cir"],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=True,
    ).stdout
    assert "END_OK" in z and not re.search(
        "error|aborted|singular|failed|timestep too small", z, re.IGNORECASE
    ), z
    rawlog.write(s + "\n" + z + "\n")
    tr = np.loadtxt(folder / "pulse.dat")
    assert np.isfinite(tr).all() and tr[-1, 0] > (d + 13.999) * 1e-6
    if (a, d, c, dt) == (2.5, 40, 1, 2.5):
        Path("example.cir").write_text(s)
        np.savetxt(
            "example.csv.gz",
            tr,
            delimiter=",",
            header="s,TP605_V,C624_V,H16_V",
            comments="",
        )
    assert abs(tr[0, 3] - (1 - 0.1 * sum(r) / 1000)) < 2e-6
    if d == 40:
        assert abs(tr[:, 3].min() - (1 - a * sum(r) / 1000)) < 3e-6
    return np.array(
        [*tr[:, 1:].min(axis=0), np.diff(tr[:, 0])[tr[:-1, 3] < 0.95].sum() * 1e6]
    )


with (
    tempfile.TemporaryDirectory() as d,
    open("pulse.csv", "w") as f,
    gzip.open("ngspice.log.gz", "wt") as rawlog,
):
    w = csv.writer(f)
    w.writerow(
        [
            "peak_A",
            "plateau_us",
            "cap_fraction",
            "tp605_min_V",
            "c624_min_V",
            "h16_min_V",
            "below_950_us",
            "max_stepdiff_uV",
            "below_diff_ns",
        ]
    )
    for a, t, c in itertools.product([1, 1.5, 2, 2.5], [0.25, 1, 5, 40], [0.5, 1]):
        m, n = [run(a, t, c, s, Path(d)) for s in (5, 2.5)]
        assert n[2] >= 0.95 and max(abs(m - n)[:3]) < 3e-6
        w.writerow([a, t, c, *n, 1e6 * max(abs(m - n)[:3]), 1e3 * abs(m[-1] - n[-1])])
