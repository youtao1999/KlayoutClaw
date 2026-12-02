"""Big pads (2/1): one rectangle per electrode tail, each with a trapezoidal tentacle out to its tail.

Each lead on 2/0 ends at a tail t (nanodevice_electrodes).
--layout sides (default; rule, user 2026-12-01: the pads sandwich the device from two opposite sides
instead of circling it, because the wire-bonding chip holder has pins on two sides only): two
opposite groups of pads on the strip's two sides, along the chip axis nearest the arms' direction x'
(pad axis): a near-vertical strip gets a left and a right column (pad axis GDS x), a near-horizontal
one a row below and a row above (pad axis GDS y). The tails are grouped by the strip-frame tail column
they belong to (sign of their local x' from the channel centre); the group with the smaller mean
coordinate along the pad axis goes to the negative side (left / below), the other to the positive
side (user, 2026-12-01: the leads use the strip frame, for connecting the Hall bar; the pads the
chip's absolute frame, for wire bonding). In each group the pads follow their tails' order along the
other chip axis (so tentacles do not cross), --gap apart, centred on the channel centre along that
axis. The pads' inner edges are at centre -/+ r along the pad axis; each pad runs outward along it.
--layout ring: u = unit(t − channel centre); the pad's inner edge is centred at m = centre + u·r and
the pad runs outward along the axis nearest u.
- tentacle: trapezoid with both parallel sides across the pad's axis: --base wide on the pad's inner
  edge (--overlap inside the pad), --tip wide at the tail end; its centre line runs from the base
  centre through the tail and on --into past it (along the axis), so the tail lies inside it and
  the fine lead overlaps it.
r: the smallest from the tails' reach + --reach upward in --step steps for which pads keep --gap from
each other, tentacles keep --gap from each other and from other pads, and nothing touches another
lead or comes within --clear of the flakes.

Usage: python pads.py --flakes prepared.gds --params params.json --writes result.gds [--layout sides|ring]
                      [--size 120] [--base 40] [--tip 4] [--into 5] [--overlap 2] [--reach 20]
                      [--step 5] [--gap 20] [--clear 20] [--leads 2/0] [--layer 2/1]
"""
import argparse
import math
import os
import sys

import klayout.db as db

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "nanodevice_topgate", "scripts"))
from tg_lib import Design, layer, load_params, parse, read_layer, record  # noqa: E402

FLAKES = ["top_top_hbn", "top_graphite", "top_hbn", "graphene", "bottom_hbn", "graphite"]

ap = argparse.ArgumentParser()
ap.add_argument("--flakes", required=True)
ap.add_argument("--params", required=True)
ap.add_argument("--writes", required=True)
ap.add_argument("--layout", choices=("sides", "ring"), default="sides", help="pads in two opposite groups, left/right columns or below/above rows (default), or around the stack")
ap.add_argument("--size", type=float, default=120.0, help="um, pad side")
ap.add_argument("--base", type=float, default=40.0, help="um, tentacle width at the pad")
ap.add_argument("--tip", type=float, default=4.0, help="um, tentacle width at the tail")
ap.add_argument("--into", type=float, default=5.0, help="um, tentacle tip past the tail (overlap with the fine lead)")
ap.add_argument("--overlap", type=float, default=2.0, help="um, tentacle base inside the pad")
ap.add_argument("--reach", type=float, default=20.0, help="um, shortest tentacle")
ap.add_argument("--step", type=float, default=5.0)
ap.add_argument("--gap", type=float, default=20.0, help="um between pads, and between tentacles")
ap.add_argument("--clear", type=float, default=20.0, help="um, pads and tentacles stay this far from the flakes' bounding box")
ap.add_argument("--leads", default="2/0")
ap.add_argument("--layer", default="2/1")
a = parse(ap, "pads/pads")

P = load_params(a.params)
D = Design(a.flakes, P)
ch, dbu = read_layer(a.writes, "5/0")
cx1, cy1, cx2, cy2 = D.local_bbox(next(ch.each()))
cc = D.T * db.DPoint((cx1 + cx2) / 2, (cy1 + cy2) / 2)          # channel centre, GDS um
flakes = db.Region()
for k in FLAKES:
    flakes += read_layer(a.flakes, "%d/%d" % tuple(P["layers"][k]))[0]
# grown with its corners cut (sizing mode 1): about --clear from F in every direction, as the
# electrodes' tail circle is; square corners reach --clear x sqrt 2 and can hold a tentacle tip
keep_out = db.Region(flakes.bbox()).sized(D.um(a.clear), 1)

ly = db.Layout()
ly.read(a.writes)
paths = [s.dpath for s in ly.top_cell().shapes(ly.layer(*layer(a.leads))).each() if s.is_path()]
if not paths:
    sys.exit("no lead paths on %s: run nanodevice_electrodes first" % a.leads)
leads = [db.Region(p.to_itype(dbu).polygon()) for p in paths]
tails = [list(p.each_point())[-1] for p in paths]
rt = max(t.distance(cc) for t in tails)
pitch = a.size + a.gap
xd = D.T * db.DVector(1, 0)                                      # the arms' direction x' on the chip
pad_x = abs(xd.x) >= abs(xd.y)                                   # sides: pad axis GDS x (columns), else GDS y (rows)
along = lambda p: p.x if pad_x else p.y
across = lambda p: p.y if pad_x else p.x
column = {}                                                      # sides: tail index -> (side, pad centre across the pad axis)
mean = lambda g: sum(along(tails[i]) for i in g) / len(g)
groups = [g for g in ([i for i, t in enumerate(tails) if ((D.Ti * t).x < (cx1 + cx2) / 2) == w] for w in (True, False)) if g]
groups.sort(key=mean)
sides = (-1, 1) if len(groups) == 2 else (-1 if mean(groups[0]) < along(cc) else 1,)
for side, g in zip(sides, groups):
    mine = sorted(g, key=lambda i: -across(tails[i]))
    for k, i in enumerate(mine):
        column[i] = (side, across(cc) + (len(mine) - 1) * pitch / 2 - k * pitch)


def parts(i, r):
    """Pad (DBox) and tentacle (DPolygon) for tail i with the pad's inner edge at distance r."""
    t = tails[i]
    if a.layout == "sides":
        side, w = column[i]
        if pad_x:
            m, u = db.DPoint(cc.x + side * r, w), db.DVector(side, 0)
        else:
            m, u = db.DPoint(w, cc.y + side * r), db.DVector(0, side)
    else:
        u = (t - cc) * (1.0 / t.distance(cc))
        m = cc + u * r
    h = a.size / 2
    if abs(u.x) >= abs(u.y):                                     # runs along x
        sx = 1 if u.x > 0 else -1
        pad = db.DBox(m.x, m.y - h, m.x + sx * a.size, m.y + h)
        bx = m.x + sx * a.overlap
        k = a.into / abs(bx - t.x)                               # tip on the line base -> tail, --into past the tail
        tx, ty = t.x + (t.x - bx) * k, t.y + (t.y - m.y) * k
        pts = [(bx, m.y - a.base / 2), (bx, m.y + a.base / 2), (tx, ty + a.tip / 2), (tx, ty - a.tip / 2)]
    else:                                                        # runs along y
        sy = 1 if u.y > 0 else -1
        pad = db.DBox(m.x - h, m.y, m.x + h, m.y + sy * a.size)
        by = m.y + sy * a.overlap
        k = a.into / abs(by - t.y)
        tx, ty = t.x + (t.x - m.x) * k, t.y + (t.y - by) * k
        pts = [(m.x - a.base / 2, by), (m.x + a.base / 2, by), (tx + a.tip / 2, ty), (tx - a.tip / 2, ty)]
    return pad, db.DPolygon([db.DPoint(x, y) for x, y in pts])


def ok(ps):
    R = lambda s: db.Region(s.to_itype(dbu))
    pads, tents = [R(p) for p, _ in ps], [R(t) for _, t in ps]
    g = D.um(a.gap)
    for i in range(len(ps)):
        mine = pads[i] + tents[i]
        if not (mine & keep_out).is_empty():
            return False
        for j in range(len(ps)):
            if j == i:
                continue
            if not (mine & leads[j]).is_empty():
                return False
            if j < i and not (pads[i].sized(g) & pads[j]).is_empty():
                return False
            if not (tents[i].sized(g) & (tents[j] + pads[j])).is_empty():
                return False
    return True


r0 = (max(abs(along(t) - along(cc)) for t in tails) if a.layout == "sides" else rt) + a.reach
r = r0
while r < r0 + 3000 and not ok([parts(i, r) for i in range(len(tails))]):
    r += a.step
if r >= r0 + 3000:
    sys.exit("no pad distance fits: lower --size/--base/--gap")
ps = [parts(i, r) for i in range(len(tails))]
sh = ly.top_cell().shapes(ly.layer(*layer(a.layer)))
sh.clear()
for pad, tent in ps:
    sh.insert(pad.to_itype(dbu))
    sh.insert(tent.to_itype(dbu))
opt = db.SaveLayoutOptions()
opt.format = "GDS2"
opt.gds2_max_vertex_count = 4000  # every GDS record < 32 kB: result.gds goes to the EBL software
ly.write(a.writes + ".part", opt)
os.replace(a.writes + ".part", a.writes)
for t, (pad, tent) in zip(tails, ps):
    along_x = pad_x if a.layout == "sides" else abs((t - cc).x) >= abs((t - cc).y)
    print("tail (%.1f, %.1f): pad (%.1f, %.1f; %.1f, %.1f), tentacle %.1f um along %s"
          % (t.x, t.y, pad.left, pad.bottom, pad.right, pad.top,
             tent.bbox().width() if along_x else tent.bbox().height(), "x" if along_x else "y"))
record(a.params, "pads/pads", layout=a.layout, pads=len(ps), inner_edge_distance=r, tail_radius=round(rt, 3))
print("%d pads %.0f x %.0f um (%s), inner edges at %.0f um from the channel centre (tails at %.0f um), tentacles %.0f -> %.0f um wide -> %s"
      % (len(ps), a.size, a.size, "ring" if a.layout == "ring" else "left and right columns" if pad_x else "rows below and above", r, rt, a.base, a.tip, a.layer))
