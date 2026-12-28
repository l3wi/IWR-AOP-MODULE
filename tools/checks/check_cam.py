"""Read back this board's metric KiCad 10 X2 files and separate PTH drill file.

Usage: python3 check_cam.py Gerbers.zip   # or the plot directory
Requires Shapely 2.x and NumPy. All reported distances are in mm. This is a
focused geometry regression check. It does not model CAM compensation or
manufacturing tolerances. The drill coordinates come from Excellon (1 um
rounding), not the CAD board. Detail strings show Gerber X and negated Y.
"""

import math
import re
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shapely as sh
from shapely.affinity import rotate, translate


@dataclass
class Item:
    kind: str
    shape: object
    radius: float
    net: str
    name: str


def flash(shape, values, custom, xy):
    if shape == "C":
        return sh.Point(xy), values[0] / 2
    if shape == "R":
        w, h = values
        poly = sh.box(-w / 2, -h / 2, w / 2, h / 2)
        r = 0
    elif shape == "O":
        w, h = values
        r = min(w, h) / 2
        poly = sh.LineString([(r - w / 2, r - h / 2), (w / 2 - r, h / 2 - r)])
    elif shape == "RoundRect":
        assert values[-1] == 0 and len(values) == 10
        r = values[0]
        poly = sh.Polygon(np.array(values[1:-1]).reshape(-1, 2))
    else:
        assert shape.startswith("FreePoly")
        poly = rotate(custom[shape], values[0], origin=(0, 0))
        r = 0
    return translate(poly, *xy), r


def decode(text):
    """KiCad's 4.6 X2 subset used in this design, with no negative draws."""
    assert "%FSLAX46Y46*%" in text and "%MOMM*%" in text
    assert not re.search(r"G0[23]\*|%LPC|%SR|%LM|%LR|%LS", text)
    custom = {}
    for name, size, xy in re.findall(
        r"%AM(FreePoly\d+)\*\s*4,1,(\d+),([^*]+),\$1\*%", text
    ):
        pts = np.array([float(t) for t in xy.split(",")]).reshape(-1, 2)
        assert len(pts) == int(size) + 1
        custom[name] = sh.Polygon(pts)
    apertures = {}
    function = name = net = ""
    region = last = None
    for line in text.splitlines():
        if line.startswith("%TA.AperFunction,"):
            function = line.split(",")[1].split("*")[0]
        if line.startswith("%TO.P,"):
            name = ".".join(line[6:-2].split(",")[:2])
        if line.startswith("%TO.C,"):
            name = line[6:-2]
        if line.startswith("%TO.N,"):
            net = line[6:-2]
        if line == "%TD*%":
            function = name = net = ""
        m = re.fullmatch(r"%ADD(\d+)(\w+),([\d.X-]+)\*%", line)
        if m:
            apertures[m[1]] = (m[2], list(map(float, m[3].split("X"))), function)
        m = re.fullmatch(r"D(\d+)\*", line)
        if m:
            shape, values, purpose = apertures[m[1]]
        if line == "G36*":
            assert region is None
            region = []
        if line == "G37*":
            assert len(region) >= 4 and region[0] == region[-1]
            # KiCad connects hole contours with opposite, retraced edges.
            yield Item("zone", sh.Polygon(region).buffer(0), 0, net, name)
            region = last = None
        if not line.startswith("X"):
            continue
        m = re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([123])\*", line)
        assert m, line
        xy = (int(m[1]) / 1e6, int(m[2]) / 1e6)
        if region is not None:
            assert m[3] == ("1" if region else "2")
            region.append(xy)
        elif m[3] == "1":
            assert shape == "C"
            yield Item("track", sh.LineString([last, xy]), values[0] / 2, net, name)
        elif m[3] == "3":
            kind = "via" if purpose == "ViaPad" else "pad"
            yield Item(kind, *flash(shape, values, custom, xy), net, name)
        last = xy
    assert region is None


def vias(text, flashes):
    assert "METRIC" in text and "G90" in text
    tools = dict(re.findall(r"ViaDrill\s+T(\d+)C([.\d]+)", text))
    seen = set()
    for line in text.splitlines():
        if re.fullmatch(r"T\d+", line):
            tool = line[1:]
        if not line.startswith("X") or tool not in tools:
            continue
        m = re.fullmatch(r"X(-?[.\d]+)Y(-?[.\d]+)", line)
        assert m, line
        hole = sh.Point(float(m[1]), float(m[2]))
        matches = [v for v in flashes if hole.distance(v.shape) <= 0.000708]
        assert len(matches) == 1
        (v,) = matches
        assert v.shape not in seen
        seen.add(v.shape)
        yield Item("hole", hole, float(tools[tool]) / 2, v.net, "")
    assert len(seen) == len(flashes) > 0


def screen(label, sources, targets, threshold):
    if not targets:
        return
    geos = [t.shape for t in targets]
    tree = sh.STRtree(geos)
    maxrad = max(t.radius for t in targets)
    worst = math.inf
    count = 0
    for src in sources:
        # Only nearby objects can set the minimum in this dense BGA area.
        idx = tree.query(
            src.shape, predicate="dwithin", distance=src.radius + maxrad + 2
        )
        for j in idx:
            t = targets[j]
            if label == "mask web":
                if src.shape.distance(t.shape) < 0.2:
                    # Via-in-pad aperture or the very same mask flash.
                    continue
            elif t.net == src.net:
                continue
            gap = round(src.shape.distance(t.shape) - src.radius - t.radius, 6)
            if threshold and gap < threshold:
                count += 1
            if gap < worst:
                worst = gap
                detail = (
                    f"{src.name or src.net} @ {src.shape.x:.6f},{-src.shape.y:.6f} "
                    f"to {t.kind} {t.name} [{t.net}]"
                )
    if worst < 2:
        result = f"{count} below {threshold:.3f}" if threshold else "information"
        print(f"{label:<22} {worst:.6f}   {result:<18} {detail}")
    return count


def main(path):
    if path.is_dir():
        files = {x.name: x.read_bytes() for x in path.iterdir() if x.is_file()}
    else:
        with zipfile.ZipFile(path) as z:
            files = {x: z.read(x) for x in z.namelist()}

    def read(suffix):
        (value,) = (data for name, data in files.items() if name.endswith(suffix))
        return value.decode()

    cu = {
        s: list(decode(read("." + s))) for s in ["gtl", "g1", "g2", "g3", "g4", "gbl"]
    }
    top = cu["gtl"]
    pads = [p for p in top if p.name.startswith("U300.")]
    flashes = [t for t in top if t.kind == "via"]
    holes = list(vias(read("-PTH.drl"), flashes))
    mask = list(decode(read(".gts")))
    front = {o.shape: o.radius for o in mask if o.name == "U300"}
    assert len(front) == len(pads) == 180
    openings = [Item("mask", p.shape, front[p.shape], p.net, p.name) for p in pads]
    assert all(p.radius == 0.2 and front[p.shape] == 0.25 for p in pads)
    vip = [(p, v) for v in flashes for p in pads if v.shape.distance(p.shape) < 0.2]
    assert all(p.net == v.net for p, v in vip)
    print(
        len(holes),
        "plated vias;",
        len(vip),
        "U300 vias in pad;",
        sum(p.shape != v.shape for p, v in vip),
        "off center;",
        Counter(round(v.radius * 2, 5) for p, v in vip),
        "diameters",
    )
    bad = 0
    for side, layer in cu.items():
        assert all(t.net for t in layer if t.kind != "pad")
        assert {(v.net, v.shape) for v in layer if v.kind == "via"} == {
            (v.net, v.shape) for v in flashes
        }
        print(side, dict(Counter(t.kind for t in layer)))
        for kind in ["track", "zone", "via", "pad"]:
            objs = [t for t in layer if t.kind == kind]
            # Published hole-to-track and inner-layer hole-to-copper limits.
            # Screen outer pours and other via lands at 0.20 mm as well.
            outerpad = kind == "pad" and side in ("gtl", "gbl")
            bad += (
                screen("drill to " + kind, holes, objs, None if outerpad else 0.20) or 0
            )
            if side == "gtl":
                bad += screen("U300 opening to " + kind, openings, objs, 0.09) or 0
    bad += screen("mask web", openings, mask, 0.10)
    print("Short clearance pairs:", bad)
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
