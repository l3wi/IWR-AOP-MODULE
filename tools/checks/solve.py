"""2D DC sheet FEM with vertical via resistances, KiCad saved copper.
Run under Python 3.12 / KiCad 10 SWIG + scipy numpy triangle shapely matplotlib."""

import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pcbnew as k
import scipy.sparse as sp
import shapely as sh
import triangle
from scipy.sparse.linalg import spsolve

mpl.use("Agg")
import itertools

import matplotlib.pyplot as plt
from matplotlib.tri import Triangulation

root = Path.cwd()
board = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else Path(__file__).resolve().parents[2] / "IWR-AOP-MODULE.kicad_pcb"
)
b = k.LoadBoard(str(board.resolve()))
# nominal stack, copper centre heights in mm, thicknesses mm; resistivity ohm mm
layers = [0, 4, 6, 8, 10, 2]
z = np.array([0, 0.12625, 0.24375, 1.30125, 1.41875, 1.545])
rho = 1.724e-5


def vec(p):
    return p.x / 1e6, p.y / 1e6


def chain(c):
    return [vec(c.CPoint(i)) for i in range(c.PointCount())]


def polys(p):
    for m in range(p.OutlineCount()):
        shape = sh.Polygon(
            chain(p.COutline(m)), [chain(p.CHole(m, h)) for h in range(p.HoleCount(m))]
        )
        yield shape.buffer(0)


def extract(net):
    shapes = defaultdict(list)
    taps = {}
    vias = []

    def add(obj, l):
        p = k.SHAPE_POLY_SET()
        obj.TransformShapeToPolygon(p, l, 0, 1000, k.ERROR_INSIDE)
        shapes[l].extend(polys(p))

    for f in b.GetFootprints():
        for a in f.Pads():
            if a.GetNetname() != net:
                continue
            l = f.GetLayer()
            for layer in layers:
                if a.IsOnLayer(layer):
                    add(a, layer)
            if net == "GND" and (
                f.GetReference() not in ["U600", "U300"]
                or (f.GetReference() == "U600" and a.GetNumber() == "3")
            ):
                continue
            taps[f.GetReference() + "." + a.GetNumber()] = (l, vec(a.GetCenter()))
    for tr in b.GetTracks():
        if tr.GetNetname() != net:
            continue
        if isinstance(tr, k.PCB_VIA):
            xy = vec(tr.GetPosition())
            vias.append((xy, tr.GetDrill() / 1e6))
            for l in layers:
                if tr.IsOnLayer(l):
                    shapes[l].append(
                        sh.Point(xy).buffer(tr.GetWidth(l) / 2e6, quad_segs=12)
                    )
        else:
            add(tr, tr.GetLayer())
    for zone in b.Zones():
        if zone.GetNetname() != net:
            continue
        for l in zone.GetLayerSet().Seq():
            shapes[l].extend(polys(zone.GetFilledPolysList(l)))
    return (
        {
            l: sh.union_all(s, grid_size=0.0001).simplify(0.001)
            for l, s in shapes.items()
        },
        taps,
        vias,
    )


def mesh(poly, area):
    vv = []
    edges = []
    holes = []
    for r in [poly.exterior] + list(poly.interiors):
        n = len(vv)
        vv.extend(list(r.coords)[:-1])
        edges.extend((i, i + 1 if i + 1 < len(vv) else n) for i in range(n, len(vv)))
        if n:
            holes.append(sh.Polygon(r).representative_point().coords[0])
    data = {"vertices": vv, "segments": edges}
    if holes:
        data["holes"] = holes
    res = triangle.triangulate(data, f"pq26a{area:.7f}Q")
    return res["vertices"], res["triangles"]


def solve(net, geom, src, I, setV, low, area, plot=False):
    shapes, taps, vias = geom
    vpoints = {}
    spot = {}
    pieces = []
    offset = 0
    rows = []
    cols = []
    vals = []
    # Number all surface nodes. Collapse points within via radii into equipotential caps.
    for l, shape in shapes.items():
        for poly in sh.get_parts(shape):
            if poly.area < 0.0001:
                continue
            xy, t = mesh(poly, area)
            sh.prepare(poly)
            vi = np.arange(len(xy)) + offset
            for j, (pos, drill) in enumerate(vias):
                if not poly.covers(sh.Point(pos)):
                    continue
                sub = np.flatnonzero(
                    (np.abs(xy[:, 0] - pos[0]) <= 0.55)
                    & (np.abs(xy[:, 1] - pos[1]) <= 0.55)
                )
                d = np.linalg.norm(xy[sub] - pos, axis=1)
                ix = sub[d.argmin()]
                vi[sub[d < drill / 2]] = vi[ix]
                vpoints[j, l] = vi[ix]
            for pin, (lay, pos) in taps.items():
                if lay != l or poly.distance(sh.Point(pos)) > 0.001:
                    continue
                d = np.linalg.norm(xy - pos, axis=1)
                spot[pin] = np.unique(vi[d <= max(0.105, d.min() + 0.000001)])
            offset += len(xy)
            pieces.append((l, xy, t, vi))
            # Linear triangle stiffness using physical distances mm, conductance in S.
            e = xy[t[:, [1, 2, 0]]] - xy[t[:, [2, 0, 1]]]
            twice = np.abs(e[:, 0, 0] * e[:, 1, 1] - e[:, 0, 1] * e[:, 1, 0])
            assert twice.min() > 0
            g = (0.035 if l in (0, 2) else 0.0175) / rho
            K = g * np.einsum("ijk,ilk->ijl", e, e) / (2 * twice[:, None, None])
            rows.append(np.repeat(vi[t], 3, axis=1).ravel())
            cols.append(np.tile(vi[t], (1, 3)).ravel())
            vals.append(K.ravel())
    for j, (pos, drill) in enumerate(vias):
        use = [(i, vpoints[j, l]) for i, l in enumerate(layers) if (j, l) in vpoints]
        assert len(use) >= 2
        for (a, i), (d, h) in itertools.pairwise(use):
            g = math.pi * drill * 0.020 / (rho * (z[d] - z[a]))
            rows.append([i, i, h, h])
            cols.append([i, h, i, h])
            vals.append([g, -g, -g, g])
    A = sp.coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(offset, offset),
    ).tocsr()
    assert not set(taps) - set(spot), set(taps) - set(spot)
    loads = [pin for pin in taps if pin.startswith("U300.")]
    if net != "GND":
        (sense,) = [pin for pin in taps if pin.startswith("U600.")]
    _, labels = sp.csgraph.connected_components(A, directed=False)
    assert all(np.all(labels[i] == labels[spot[src][0]]) for i in spot.values()), (
        "isolated terminal"
    )
    use = labels == labels[spot[src][0]]
    if net == "GND":
        use[spot[src][0]] = False
    else:
        use[spot[src]] = False
    J = np.zeros(offset)
    for p in loads:
        J[spot[p]] -= I / len(loads) / len(spot[p])
    if net == "GND":
        J = -J
        for pin, amp in [("U600.11", 1.05), ("U600.24", 3.35)]:
            J[spot[pin]] -= amp / len(spot[pin])
        assert abs(J.sum()) < 1e-7
    V = np.zeros(offset)
    V[use] = spsolve(A[use, :][:, use], J[use])
    if net == "GND":
        assert np.isfinite(V).all() and np.max(np.abs(A @ V - J)) < 1e-6
        ref = np.mean([np.mean(V[spot["U600." + n]]) for n in ["4", "17", "27"]])
        return {p: V[idx].mean() - ref for p, idx in spot.items()}
    assert np.all(np.isfinite(V)) and abs((A @ V)[spot[src]].sum() - I) < 1e-6
    senseV = np.mean(V[spot[sense]])
    V += setV - senseV
    val = {p: V[idx].mean() for p, idx in spot.items()}
    pins = [val[p] for p in loads]
    worst = min(pins)
    r = (setV - worst) / I
    print(
        net,
        area,
        use.sum(),
        len(vias),
        len(pins),
        round(r * 1e3, 4),
        "mOhm",
        [
            (p, round(v, 5))
            for p, v in sorted(val.items())
            if p[:1] in "TUF" or p == src
        ],
        flush=True,
    )
    if plot and net == "1V0_R":
        fig, ax = plt.subplots(1, 1, figsize=(10, 4.8), layout="constrained")
        for l, pos, t, vi in sorted(pieces, key=lambda x: x[0] in (8,)):
            q = ax.tripcolor(
                Triangulation(*pos.T, t),
                1000 * (setV - V[vi]),
                shading="gouraud",
                cmap="inferno",
                vmin=-25,
                vmax=np.ceil(1000 * (setV - worst) / 10) * 10,
            )
        for p, (dx, dy) in {
            "U600.1": (-3, 2),
            "FB600.2": (-1, -1),
            "TP605.1": (-0.4, 3.7),
            "U300.G18": (3, -3.5),
            "C624.1": (-4, -4),
        }.items():
            x, y = taps[p][1]
            ax.annotate(
                p + f"   {val[p]:.3f} V",
                (x, y),
                (x + dx, y + dy),
                ha="center",
                fontsize=10,
                color="#16304a",
                arrowprops={"arrowstyle": "->", "color": "#4c7088"},
            )
        ax.set(
            xlim=(143, 178),
            ylim=(119, 104),
            aspect="equal",
            xlabel="X / mm",
            ylabel="Y / mm",
        )
        fig.colorbar(q, ax=ax, shrink=0.80, label="Drop relative to FB_B2 / mV")
        for s in ax.spines.values():
            s.set_color("#b4c6d3")
        fig.savefig(root / "rail-map.png", dpi=180)
        plt.close(fig)
    return [
        net,
        area,
        use.sum(),
        I,
        setV,
        low,
        r * 1e3,
        worst,
        max(pins),
        min(pins) - 0.02 * setV,
        (val[src] - worst) / I * 1e3,
    ], val


if __name__ == "__main__":
    with open(root / "sweep.csv", "w") as f, open(root / "terminal.csv", "w") as ft:
        w = csv.writer(f)
        wt = csv.writer(ft)
        w.writerow(
            [
                "net",
                "maxTriangle_mm2",
                "unknowns",
                "A",
                "Vset",
                "Vmin_spec",
                "Rworst_mOhm",
                "Vworst",
                "Vbest",
                "Vworst_neg2pct",
                "source_to_load_mOhm",
            ]
        )
        wt.writerow(
            ["net", "A", "pin", "layer", "x_mm", "y_mm", "Vdc", "drop_from_feedback_mV"]
        )
        for net, src, amps, v, low in [
            ("1V0_R", "FB600.2", [2.5, 2.0, 1.0, 0.5], 1, 0.95),
            ("1V2_R", "L601.2", [1], 1.2, 1.14),
            ("1V8_R", "FB601.2", [0.85], 1.8, 1.71),
            ("3V3_R", "L600.2", [0.05], 3.3, 3.13),
        ]:
            geom = extract(net)
            for area in [0.008, 0.002, 0.0005]:
                result, val = solve(
                    net, geom, src, amps[0], v, low, area, area == 0.0005
                )
                w.writerow(result)
                f.flush()
            if result[9] < low:
                raise SystemExit(net + " below limit at -2% setpoint")
            for load in amps:
                for p, (l, (x, y)) in sorted(geom[1].items()):
                    drop = (v - val[p]) * load / amps[0]
                    wt.writerow(
                        [net, load, p, b.GetLayerName(l), x, y, v - drop, drop * 1000]
                    )
