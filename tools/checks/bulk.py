"""Rev 1.1 SYS_5V bulk sensitivity model. Python 3.9+ and ngspice 42.
Run from any directory. First argument optionally names a KiCad XML netlist.
Outputs go to the working directory. See docs/validation.md for assumptions.
"""

import csv
import gzip
import itertools
import math
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

root = Path.cwd()
f = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "netlist.xml"
tree = ET.parse(f)
pins = {
    (n.get("ref"), n.get("pin")): net.get("name")
    for net in tree.findall("./nets/net")
    for n in net.findall("node")
}
parts = {c.get("ref"): c for c in tree.findall("./components/comp")}


def uf(ref):
    value = parts[ref].findtext("value").split()[0]
    return float(value[:-2]) * {"uF": 1, "nF": 0.001}[value[-2:]]


def capacitance(*names):
    return round(
        sum(
            uf(ref)
            for (ref, pad), net in pins.items()
            if pad == "1"
            and ref.startswith("C")
            and net in names
            and pins[ref, "2"] == "GND"
        ),
        6,
    )


assert pins["C630", "1"] == "SYS_5V" and pins["C630", "2"] == "GND"
assert parts["C630"].findtext('fields/field[@name="MPN"]') == "T55D337M010C0009"
assert parts["C630"].findtext('fields/field[@name="LCSC"]') == "C2158728"
bulk = uf("C630")
cer = round(capacitance("SYS_5V") - bulk, 6)
rails = [
    (3.3, capacitance("3V3_R"), 0),
    (1.2, capacitance("1V2_R"), 0),
    (1.0, capacitance("1V0_RAW", "1V0_R"), 0),
    (1.8, capacitance("1V8_RAW", "1V8_R"), 1000),
]
assert (cer, bulk) == (88.1, 330.0)
assert [c for v, c, delay in rails] == [42.5, 33.1, 70.7, 66.3], rails
print("Input MLCC uF, polymer uF, output (V,uF,off_delay_us)", cer, bulk, rails)


# Circuits use s, V, A, W. Python computes time coordinates in us.
def input_network(mlcc, poly, vin):
    result = f"""Rev 1.1 bulk capacitor screen
.options reltol=1e-6 abstol=1e-11 vntol=1e-8 method=gear maxord=2
Rcer sys cm 0.005
Ccer cm 0 {mlcc:.9g}u IC={vin}
"""
    if poly:
        result += f"""Rpol sys cp 0.015
Cpol cp 0 {poly:.9g}u IC={vin}
"""
    return result


def simulate(deck, measure_names, example):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        if example:
            deck = deck.replace(
                "echo TEST_DONE",
                "set wr_singlescale\nset wr_vecnames\nwrdata trace.dat v(sys) v(cm) v(cp) drive\necho TEST_DONE",
            )
        (p / "input.cir").write_text(deck)
        r = subprocess.run(
            ["ngspice", "-n", "-b", "input.cir"],
            cwd=td,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        log = r.stdout + r.stderr
        if (
            r.returncode
            or re.search("error|fail|singular|abort|warning", log, re.IGNORECASE)
            or "TEST_DONE" not in log
        ):
            raise RuntimeError(deck + "\n" + log)
        vals = {
            n: float(re.search(r"(?m)^" + n + r"\s*=\s*([^\s]+)", log)[1])
            for n in measure_names
        }
        assert all(map(math.isfinite, vals.values()))
        if example:
            (root / (example + ".cir")).write_text(deck)
            with gzip.open(root / (example + ".dat.gz"), "wb") as out:
                out.write((p / "trace.dat").read_bytes())
        return vals, deck + "\n" + log + "\n"


def common(v, name, cm, cp, dt):
    return {
        "input_V": v,
        "range": "board" if v <= 5.10 else "stress",
        "corner": name,
        "mlcc_uF": round(cm, 6),
        "bulk_uF": round(cp, 6),
        "maxstep_us": dt,
    }


def startup(args):
    vin, (name, m, p), ramp, pmic, dt = args
    cm, cp = cer * m, bulk * p
    begin = 3.0 * ramp / vin
    deck = (
        input_network(cm, cp, 0)
        + f"""Vrise out 0 PWL(0 0 {ramp}u {vin})
Rpath out sys 0.057
Ipmic sys 0 PWL(0 0 {begin:.9f}u 0 {begin + 25:.9f}u {pmic})
.control
set numdgt=12
tran {dt}u 2600u 0 {dt}u
let drive=-i(vrise)
meas tran ipeak MAX drive
meas tran vend FIND v(sys) AT=2599u
echo TEST_DONE
quit
.endc
.end
"""
    )
    example = (
        "startup_example"
        if vin == 5.1 and name == "max_C" and ramp == 1700 and pmic and dt == 0.1
        else ""
    )
    out, log = simulate(deck, ["ipeak", "vend"], example)
    hand = (cm + cp) * vin / ramp + pmic
    assert abs(hand - out["ipeak"]) < 2e-4, (args, hand, out)
    assert abs(vin - 0.057 * pmic - out["vend"]) < 2e-5
    row = common(vin, name, cm, cp, dt)
    row.update(
        ramp_us=ramp,
        load_overlap_A=pmic,
        calc_A=round(hand, 8),
        or_peak_A=out["ipeak"],
        carrier_peak_A=out["ipeak"],
        usb_peak_A=round(out["ipeak"] + 0.019, 8),
        margin_3A_carrier=round(3 - out["ipeak"], 8),
        margin_2A5_or=round(2.5 - out["ipeak"], 8),
        margin_3A_usb=round(3 - 0.019 - out["ipeak"], 8),
        settled_sys_V=out["vend"],
    )
    return row, log


def shutdown(args):
    vin, (name, m, p, cscale, vscale), slope, recovery, dt = args
    cm, cp = cer * m, bulk * p
    deck = input_network(cm, cp, vin)
    energy = 0
    for i, (v, c, delay) in enumerate(rails):
        # Return P(t)=fraction*C*V(t)*|dV/dt| while the corresponding
        # output ramps down to 0.6 V. Smooth the two edges over 1 ns.
        v *= vscale
        c *= cscale
        start = 10 + delay
        end = start + (v - 0.6) * 1e3 / slope
        k = recovery * c * slope * 0.001
        energy += 0.5 * recovery * c * (v * v - 0.36)
        deck += f"Vp{i} p{i} 0 PWL(0 0 {start - 0.001}u 0 {start}u {v * k:.12g} {end:.9f}u {0.6 * k:.12g} {end + 0.001:.9f}u 0)\n"
    deck += (
        """Breturn 0 sys I=(v(p0)+v(p1)+v(p2)+v(p3))/max(v(sys),1)
.control
set numdgt=12
"""
        + f"""tran {dt}u 1600u 0 {dt}u uic
let watts=v(p0)+v(p1)+v(p2)+v(p3)
let drive=watts/v(sys)
meas tran ipeak MAX drive
meas tran peak MAX v(sys)
meas tran vend FIND v(sys) AT=1599u
meas tran energy INTEG watts
echo TEST_DONE
quit
.endc
.end
"""
    )
    example = (
        "shutdown_example"
        if vin == 5.1
        and name == "tolerance"
        and slope == 4.4
        and recovery == 1
        and dt == 0.1
        else ""
    )
    out, log = simulate(deck, ["ipeak", "peak", "vend", "energy"], example)
    ideal = math.sqrt(vin * vin + 2 * energy / (cm + cp))
    assert abs(energy - out["energy"] * 1e6) < 0.05, (args, out, energy)
    assert abs(ideal - out["vend"]) < 0.005, (args, out, ideal)
    row = common(vin, name, cm, cp, dt)
    row.update(
        out_C_factor=cscale,
        out_V_factor=vscale,
        slew_mV_us=slope,
        net_return_fraction=recovery,
        returned_uJ=round(energy, 8),
        model_uJ=round(out["energy"] * 1e6, 8),
        ideal_final_V=round(ideal, 8),
        returned_peak_A=out["ipeak"],
        sys_peak_V=out["peak"],
        sys_final_V=out["vend"],
        margin_to_5V5_V=round(5.5 - out["peak"], 8),
    )
    return row, log


def run(name, solver, axes, metric):
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(solver, itertools.product(*axes, [0.2, 0.1])))
    rows, logs = zip(*results)
    with gzip.open(root / (name + ".log.gz"), "wt") as z:
        z.writelines(logs)
    with (root / (name + ".csv")).open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    delta = max(abs(a[metric] - b[metric]) for a, b in zip(rows[::2], rows[1::2]))
    assert delta < 0.001, delta
    print(name, len(rows), "runs, max two-step difference", metric, delta)
    for tag in ["board", "stress"]:
        same = [r for r in rows[1::2] if r["range"] == tag and r["corner"] != "no_C630"]
        print(tag, "worst", max(same, key=lambda r: r[metric]))
    return rows[1::2]


volts = [4.75, 5.0, 5.1, 5.25, 5.5]
rise = run(
    "startup",
    startup,
    [
        volts,
        [("no_C630", 1, 0), ("nominal", 1, 1), ("max_C", 1.10, 1.20)],
        [1200, 1700, 2200],
        [0, 0.35],
    ],
    "or_peak_A",
)
fall = run(
    "shutdown",
    shutdown,
    [
        volts,
        [
            ("no_C630", 1, 0, 1, 1),
            ("nominal", 1, 1, 1, 1),
            ("tolerance", 0.5, 0.8, 1.1, 1.02),
            ("extra_loss", 0.5, 0.64, 1.1, 1.02),
        ],
        [3.23, 3.8, 4.4],
        [0.5, 1],
    ],
    "sys_peak_V",
)
for r in rise:
    if r["range"] == "board":
        assert min(3 - r["carrier_peak_A"], r["margin_2A5_or"], r["margin_3A_usb"]) > 0
for r in fall:
    if r["range"] == "board" and r["corner"] != "no_C630":
        assert r["sys_peak_V"] < 5.5
print(
    "Scenario checks passed. High-line controls and no-C630 cases are not release criteria."
)
for vin in volts:
    print(
        vin,
        "shutdown peaks with nominal, tolerance and additional polymer loss at 100% return",
        [
            max(
                r["sys_peak_V"]
                for r in fall
                if r["input_V"] == vin
                and r["corner"] == name
                and r["net_return_fraction"] == 1
            )
            for name in ["nominal", "tolerance", "extra_loss"]
        ],
    )
