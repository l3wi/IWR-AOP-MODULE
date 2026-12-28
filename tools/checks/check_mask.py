"""Extra solder-mask regression for IWR-AOP-MODULE's KiCad 10 photoplots.

Usage: python3 check_mask.py Gerbers.zip  # or the plot directory
Needs check_cam.py in this directory. The web test measures between disjoint
openings, including via apertures. A solder jumper and apertures intentionally
merged with in-pad vias are single openings. It cannot test the internal shape
or registration of an opening after CAM processing. Distances in millimetres.
"""

import sys
import zipfile
from pathlib import Path

import shapely as sh
from check_cam import decode


def examine(tag, mask, copper):
    # The aperture primitives are points, line segments and polygons with a
    # constant radial expansion. d(A+r, B+s) = max(0, d(A,B) - r - s).
    # Group overlapping primitives before testing inter-opening web width.
    label = list(range(len(mask)))
    groups = {}

    def root(i):
        while label[i] != i:
            i = label[i]
        return i

    tree = sh.STRtree([m.shape for m in mask])
    biggest = max(m.radius for m in mask)
    near = []
    for i, a in enumerate(mask):
        for j in tree.query(
            a.shape, predicate="dwithin", distance=a.radius + biggest + 1
        ):
            if j <= i:
                continue
            b = mask[j]
            gap = round(a.shape.distance(b.shape) - a.radius - b.radius, 6)
            if gap <= 0:
                label[root(j)] = root(i)
            else:
                near.append((gap, i, j))
    gap, i, j = min((d, i, j) for d, i, j in near if root(i) != root(j))
    print(
        tag,
        "minimum web",
        gap,
        "at",
        mask[i].name,
        mask[i].shape.centroid,
        "and",
        mask[j].name,
        mask[j].shape.centroid,
    )
    failed = gap < 0.1

    # Infer opening net(s) exclusively from overlapping pad and via flashes.
    # The intentional JP300 solder link spans two distinct nominal nets.
    flashes = [c for c in copper if c.kind in ("pad", "via")]
    tree = sh.STRtree([c.shape for c in flashes])
    biggest = max(c.radius for c in flashes)
    for i, a in enumerate(mask):
        nets = groups.setdefault(root(i), set())
        for j in tree.query(
            a.shape, predicate="dwithin", distance=a.radius + biggest + 0.000001
        ):
            b = flashes[j]
            if a.shape.distance(b.shape) <= a.radius + b.radius + 1e-7:
                nets.add(b.net)
    for i, nets in groups.items():
        if len(nets) > 1:
            print(tag, "multi-net opening", mask[i].name, sorted(nets))
            if mask[i].name != "JP300":
                failed = True
    for kind in ["track", "zone"]:
        values = []
        other = [t for t in copper if t.kind == kind]
        biggest = max(t.radius for t in other)
        tree = sh.STRtree([t.shape for t in other])
        for i, a in enumerate(mask):
            for j in tree.query(
                a.shape, predicate="dwithin", distance=a.radius + biggest + 1
            ):
                b = other[j]
                if b.net in groups[root(i)]:
                    continue
                values.append(
                    (round(a.shape.distance(b.shape) - a.radius - b.radius, 6), i, j)
                )
        gap, i, j = min(values)
        print(
            tag,
            "minimum opening to other-net",
            kind,
            gap,
            "at",
            mask[i].name,
            mask[i].shape.centroid,
            other[j].net,
        )
        if gap < 0.09:
            failed = True
    return failed


def main(path):
    if path.is_dir():
        files = {x.name: x.read_bytes() for x in path.iterdir() if x.is_file()}
    else:
        with zipfile.ZipFile(path) as z:
            files = {x: z.read(x) for x in z.namelist()}

    def layer(suffix):
        (value,) = (data for name, data in files.items() if name.endswith(suffix))
        return list(decode(value.decode()))

    front = examine("front", layer(".gts"), layer(".gtl"))
    back = examine("back", layer(".gbs"), layer(".gbl"))
    return int(front or back)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
