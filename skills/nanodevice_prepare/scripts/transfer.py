"""Step 3b: place the graphene pieces from the transfer stage's recording instead of the plan, and check
other flakes' placements against it.

The transfer stage's camera looks down through the stamp onto the chip. Its recorder keeps a frame every
few seconds (f_HHMMSS_mmm_<tag>.jpg) and the stage state about once a second (status.csv: time, X, Y, Z,
T, ...). For every graphene press (the deepest point of one stamp-down) two frames are used:
- contact frame (deepest Z): the stamp's lowest flake (the anchor, default the top hBN) is sharp. Its
  outline in the full-stack photo (from fit.py) is fitted to that frame's edges: camera px <-> photo px.
- pre-press frame (the last frame of that approach with the stage at rest, the same X, Y, T and
  Z >= deepest + pre_gap_um):
  the chip is sharp: the graphene and the dark dot where each cut ends (dots: median over the
  approach's last 8 frames at rest).
The graphene's catalog outline is fitted once, in the first pre-press frame inside fit_box. Each cut is
the bright line leaving its dot; the cuts split the outline into parts. The chip's motion between presses
comes from the dots (rigid). At each press, the part not picked up before that lies most under the anchor
is that press's piece; it goes into the photo through that press's contact fit.

Usage: python transfer.py --params <device>/klayoutclaw/data/params.json [--list]
--list prints the recording's presses (deepest point of each stamp-down) to match with the narration.
prepare.transfer (paths relative to the device folder; skipped if absent):
 {"watch": "<recording folder>", "anchor": "top_hBN", "cam_um_per_px": 0.29, "cam_rot_deg": 0,
  "graphene": {"gds": "ingredients/Gr001a.gds", "layer": [1, 0], "fit_box": [x0, y0, x1, y1],
               "presses": ["<hh:mm:ss>", "<hh:mm:ss>", "<hh:mm:ss>"],
               "dots": [[[x, y], [x, y]], [[x, y], [x, y]], [[x, y], [x, y]]]},
  "check": {"graphite": "<hh:mm:ss>"}}
- presses: one time per piece, in pickup order, near the deepest point (the narration's times will do).
- dots: per press, the approximate camera px of each cut's end dot in that press's pre-press frame,
  same cut order in every press (--list writes the pre-press frames to work/prepare/ to read them from).
- fit_box: camera px of the first pre-press frame where the graphene is clear (not under the stamp).
- check: roles whose placement is measured in that press's contact frame (offset reported, nothing moved).
Writes data/prepare/graphene.json (pieces in photo px; the plan's version is kept as graphene_plan.json),
data/prepare/transfer.json and work/prepare/transfer_*.png.
"""
import csv
import itertools
import json
import os
import re
import shutil
import sys
from pathlib import Path

import cv2
import klayout.db as db
import numpy as np
from scipy.optimize import minimize

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prep_lib import Prep, args, flake_contours, record  # noqa: E402

CATALOG_UM_PER_PX = 0.06173      # nominal pixel size of the catalog pictures (graphene.py PLAN_UM_PER_PX)
DARK = 4.5                       # graphene: (G + R) at least this much below the local substrate


# ---- geometry: similarity maps are 2x3 matrices in y-down px ----
def sim(th_deg, s, tx, ty):
    c, d = np.cos(np.radians(th_deg)) * s, np.sin(np.radians(th_deg)) * s
    return np.array([[c, -d, tx], [d, c, ty]])


def apply(M, P):
    return np.asarray(P, float) @ M[:, :2].T + M[:, 2]


def inv(M):
    return np.linalg.inv(np.vstack([M, [0, 0, 1]]))[:2]


def rot_deg(M):
    return float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))


def rigid_from_points(A, B):
    """Rotation + shift (no scale) taking points A onto B (least squares)."""
    A, B = np.asarray(A, float), np.asarray(B, float)
    a, b = A - A.mean(0), B - B.mean(0)
    th = np.arctan2((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum(), (a * b).sum())
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    return np.hstack([R, (B.mean(0) - R @ A.mean(0))[:, None]])


def region(P):
    return db.Region(db.Polygon([db.Point(int(round(x * 1000)), int(round(y * 1000))) for x, y in P]))


def polys(r):
    return [np.array([[q.x / 1000, q.y / 1000] for q in p.each_point_hull()]) for p in r.each()]


def area(r):
    return r.area() / 1e6


def split_by_lines(P, lines, big=5000.0):
    """Parts of polygon P cut by infinite lines (point, unit direction): list of polygons, biggest piece each."""
    R = region(P)
    halves = []
    for p, u in lines:
        n = np.array([-u[1], u[0]])
        a, b = p - u * big, p + u * big
        halves.append((region([a, b, b + n * big, a + n * big]), region([a, b, b - n * big, a - n * big])))
    parts = []
    for combo in itertools.product(*halves):
        r = R.dup()
        for h in combo:
            r &= h
        ps = polys(r)
        if ps:
            parts.append(max(ps, key=lambda q: abs(cv2.contourArea(q.astype(np.float32)))))
    return [q for q in parts if abs(cv2.contourArea(q.astype(np.float32))) > 50]


def pick(parts, taken, target):
    """Index of the part (not in taken) that overlaps target most, and the fraction of it inside target."""
    T = region(target)
    best = max((i for i in range(len(parts)) if i not in taken), key=lambda i: area(region(parts[i]) & T))
    return best, area(region(parts[best]) & T) / area(region(parts[best]))


# ---- recording ----
def hms(s):
    h, m, x = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(x)


class Recording:
    def __init__(self, folder):
        self.dir = Path(folder)
        rows = list(csv.DictReader(open(self.dir / "status.csv")))
        if not rows:
            sys.exit("%s/status.csv is empty" % folder)
        self.t = np.array([hms(r["time"]) for r in rows])
        self.s = {k: np.array([float(r[k]) for r in rows]) for k in "XYZT"}
        self.moving = np.array([r.get("moving", "0000").strip("0") != "" for r in rows])
        fr = []
        for f in self.dir.glob("f_*.jpg"):
            m = re.match(r"f_(\d\d)(\d\d)(\d\d)_(\d\d\d)", f.name)
            if m:
                fr.append((int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000, f))
        self.frames = sorted(fr)
        self.ft = np.array([t for t, _ in self.frames])

    def at_rest(self, t):
        """No axis moving in the status rows just before and after t."""
        i = int(np.searchsorted(self.t, t))
        return not self.moving[max(i - 1, 0):i + 1].any()

    def state(self, t):
        i = int(np.argmin(abs(self.t - t)))
        return {k: v[i] for k, v in self.s.items()}

    def press(self, time_str, window=60.0):
        """Deepest point near time_str; its contact frame and the pre-press frame of the same approach."""
        t0 = hms(time_str)
        idx = np.nonzero(abs(self.t - t0) <= window)[0]
        if not len(idx):
            sys.exit("no status rows near %s" % time_str)
        i = idx[np.argmin(self.s["Z"][idx])]
        td, deep = self.t[i], {k: v[i] for k, v in self.s.items()}
        moved = np.nonzero((self.t < td) & ((abs(self.s["X"] - deep["X"]) > 0.05) | (abs(self.s["Y"] - deep["Y"]) > 0.05)
                                            | (abs(self.s["T"] - deep["T"]) > 1e-3)))[0]
        t_start = self.t[moved[-1]] if len(moved) else -1.0
        contact = self.frames[int(np.argmin(abs(self.ft - td)))][1]
        pre = [f for t, f in self.frames if t_start < t < td and self.state(t)["Z"] >= deep["Z"] + self.pre_gap and self.at_rest(t)]
        if not pre:
            sys.exit("press %s: no frame of this approach at rest with Z >= %.2f um" % (time_str, deep["Z"] + self.pre_gap))
        return dict(time=time_str, deepest_t=float(td), deepest=deep, contact=contact, pre=pre[-1], pre_all=pre[-8:])

    def list_presses(self, depth=10.0, window=30.0):
        Z, out = self.s["Z"], []
        for i in range(len(Z)):
            near = abs(self.t - self.t[i]) <= window
            if Z[i] <= Z[near].min() and Z[i] < Z.min() + depth and (not out or self.t[i] - out[-1][0] > window):
                out.append((self.t[i], i))
        return out


def read(f):
    im = cv2.imread(str(f))
    if im is None:
        sys.exit("cannot read %s" % f)
    return im


# ---- image measurements ----
def grad(im, sigma=1.5):
    g = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), sigma)
    return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def densify(P, step):
    P = np.asarray(P, float)
    out = []
    for a, b in zip(P, np.roll(P, -1, 0)):
        n = max(int(np.hypot(*(b - a)) / step), 1)
        out += [a + (b - a) * i / n for i in range(n)]
    return np.array(out)


def edge_score(G, pts):
    X = pts.astype(np.float32)
    return float(cv2.remap(G, X[:, 0].copy(), X[:, 1].copy(), cv2.INTER_LINEAR, borderValue=0).mean())


def fit_anchor(im, outline, M0, search_px, search_deg, free_scale=True):
    """Similarity photo px -> camera px maximising the edge strength along the anchor's outline: grid over
    rotation and shift around M0 (scale fixed), then Nelder-Mead (scale free)."""
    G = grad(im)
    P = densify(outline, 2.0)
    c = P.mean(0)
    s0, th0 = np.hypot(*M0[:, 0]), rot_deg(M0)
    c0 = apply(M0, c[None])[0]

    def M_of(q):
        M = sim(q[0], s0 * np.exp(q[1]), 0, 0)
        M[:, 2] = c0 + q[2:4] - apply(M, c[None])[0]
        return M
    grid = [(edge_score(G, apply(M_of((th, 0, dx, dy)), P)), (th, 0.0, dx, dy))
            for th in np.arange(th0 - search_deg, th0 + search_deg + 1e-9, 0.5)
            for dx in np.arange(-search_px, search_px + 1e-9, 4) for dy in np.arange(-search_px, search_px + 1e-9, 4)]
    q = np.array(max(grid, key=lambda r: r[0])[1])
    st = np.array([0.5, 0.01 if free_scale else 0.0, 2.0, 2.0])
    keep = [0, 1, 2, 3] if free_scale else [0, 2, 3]

    def f(x):
        y = q.copy()
        y[keep] = x
        return -edge_score(G, apply(M_of(y), P))
    x0 = q[keep]
    r = minimize(f, x0, method="Nelder-Mead", options=dict(
        initial_simplex=np.vstack([x0] + [x0 + np.eye(len(keep))[i] * st[keep][i] for i in range(len(keep))]),
        xatol=1e-4, fatol=1e-6, maxiter=4000))
    y = q.copy()
    y[keep] = r.x
    return M_of(y), -r.fun


def dark_mask(im, box):
    """Graphene-dark pixels inside box: (G + R) below the substrate (background fitted without the dark pixels)."""
    c = im[..., 1].astype(np.float32) + im[..., 2]
    m = np.zeros(c.shape, bool)
    for _ in range(3):
        w = (~m).astype(np.float32)
        bg = cv2.GaussianBlur(c * w, (0, 0), 45) / np.maximum(cv2.GaussianBlur(w, (0, 0), 45), 1e-3)
        m = cv2.GaussianBlur(c - bg, (0, 0), 1.5) < -DARK
    valid = np.zeros(c.shape, bool)
    x0, y0, x1, y1 = box
    valid[y0:y1, x0:x1] = True
    m = cv2.morphologyEx((m & valid).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return m.astype(bool), valid


def render(P, hw):
    m = np.zeros(hw, np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(P) * 4).astype(np.int32)], 1, shift=2)
    return m


def fit_outline(P, mask, valid, s):
    """Rigid placement (fixed scale s) of outline P maximising its overlap with mask inside valid: every
    rotation and shift by correlation, then Nelder-Mead on IoU."""
    H, W = mask.shape
    pad = 1000
    img = np.zeros((H + 2 * pad, W + 2 * pad), np.float32)
    img[pad:pad + H, pad:pad + W] = (2 * mask.astype(np.float32) - 1) * valid
    best = None
    for th in np.arange(0, 360, 1.0):
        Q = apply(sim(th, s, 0, 0), P)
        q0 = Q.min(0) - 2
        t = render(Q - q0, (int(np.ceil((Q - q0)[:, 1].max())) + 3, int(np.ceil((Q - q0)[:, 0].max())) + 3)).astype(np.float32)
        _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, t, cv2.TM_CCORR))
        if best is None or mx > best[0]:
            best = (mx, th, loc[0] - pad - q0[0], loc[1] - pad - q0[1])

    def iou(q):
        r = render(apply(sim(q[0], s, q[1], q[2]), P), (H, W)).astype(bool) & valid
        return (r & mask).sum() / max((r | mask).sum(), 1)
    x0 = np.array(best[1:])
    r = minimize(lambda q: -iou(q), x0, method="Nelder-Mead", options=dict(
        initial_simplex=np.vstack([x0, x0 + [1, 0, 0], x0 + [0, 3, 0], x0 + [0, 0, 3]]), xatol=1e-3, fatol=1e-6))
    return sim(r.x[0], s, r.x[1], r.x[2]), -r.fun


def find_dot(im, p, r=12):
    """Centroid of the darkest blob within r px of p (a cut's end dot)."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = g - cv2.GaussianBlur(g, (0, 0), 10)
    x, y = int(round(p[0])), int(round(p[1]))
    w = cv2.GaussianBlur(g[y - r:y + r + 1, x - r:x + r + 1], (0, 0), 1.0)
    sel = w < w.min() * 0.5
    yy, xx = np.nonzero(sel)
    wt = -w[sel]
    return np.array([x - r + (xx * wt).sum() / wt.sum(), y - r + (yy * wt).sum() / wt.sum()]), float(w.min())


def cut_direction(im, dot, length=100):
    """Unit direction of the bright line leaving dot."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g - cv2.GaussianBlur(g, (0, 0), 4), (0, 0), 0.8)
    t = np.arange(4, length, 1.0)
    best = None
    for a in np.arange(0, 360, 0.25):
        u = np.array([np.cos(np.radians(a)), np.sin(np.radians(a))])
        X = (dot + t[:, None] * u).astype(np.float32)
        v = cv2.remap(g, X[:, 0].copy(), X[:, 1].copy(), cv2.INTER_LINEAR).mean()
        if best is None or v > best[0]:
            best = (v, u)
    return best[1]


def gds_outline(path, layer):
    L = db.Layout()
    L.read(str(path))
    r = db.Region(L.top_cell().begin_shapes_rec(L.layer(*layer))).merged()
    if r.is_empty():
        sys.exit("%s has nothing on layer %d/%d" % (path, *layer))
    big = max(r.each(), key=lambda p: p.area())
    return np.array([[q.x * L.dbu, -q.y * L.dbu] for q in big.each_point_hull()])     # um, y down


def main():
    a = args(__doc__, extra=[("--list", dict(action="store_true", help="print the presses and write their frames"))])
    p = Prep(a)
    c = p.c.get("transfer")
    if not c:
        print("no prepare.transfer: skipped (graphene from the plan)")
        return
    rec = Recording(p.path(c["watch"]))
    rec.pre_gap = c.get("pre_gap_um", 1.3)
    if a.list:
        for k, (t, i) in enumerate(rec.list_presses(), 1):
            ts = "%02d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60)
            pr = rec.press(ts, window=1.0)
            for tag in ("pre", "contact"):
                shutil.copyfile(pr[tag], p.work / ("transfer_list_%02d_%s.jpg" % (k, tag)))
            print("%2d %s Z %.2f X %.2f Y %.2f T %.2f  pre %s contact %s" % (k, ts, rec.s["Z"][i], rec.s["X"][i], rec.s["Y"][i],
                                                                         rec.s["T"][i], pr["pre"].name, pr["contact"].name))
        print("frames: %s/transfer_list_*.jpg" % p.work)
        return

    photo = p.photo()
    hw = photo.shape[:2]
    um_px = float(np.sqrt(abs(np.linalg.det(np.load(p.data / "gds_warp_px.npy")[:, :2]))))
    anchor = max((np.array(q, float) for q in flake_contours(p, c.get("anchor", "top_hBN"), hw)),
                 key=lambda q: cv2.contourArea(q.astype(np.float32)))
    s_guess = um_px / c["cam_um_per_px"]                                   # camera px per photo px
    cam = {}

    def contact_fit(pr, M_prev):
        im = read(pr["contact"])
        if M_prev is None:
            h, w = im.shape[:2]
            M0 = sim(c.get("cam_rot_deg", 0.0), s_guess, 0, 0)
            M0[:, 2] = np.array([w / 2, h / 2]) - apply(M0, anchor.mean(0)[None])[0]
            M, sc = fit_anchor(im, anchor, M0, 150, 6.0)
        else:
            M, sc = fit_anchor(im, anchor, M_prev, 24, 2.0)
        if abs(np.hypot(*M[:, 0]) / s_guess - 1) > 0.15:
            sys.exit("anchor fit in %s: scale %.3f um/px, far from cam_um_per_px %.3f; check the frame and the guess"
                     % (pr["contact"].name, um_px / np.hypot(*M[:, 0]), c["cam_um_per_px"]))
        return M, sc

    out = dict(watch=c["watch"], anchor=c.get("anchor", "top_hBN"), presses=[], checks={})
    g = c.get("graphene")
    if g:
        prs = [rec.press(t) for t in g["presses"]]
        if len(g["dots"]) != len(prs):
            sys.exit("graphene.dots needs one entry per press")
        M_prev = None
        for pr in prs:
            pr["M"], pr["edge"] = contact_fit(pr, M_prev)
            M_prev = pr["M"]
        pre1 = read(prs[0]["pre"])
        s_cam = np.hypot(*prs[0]["M"][:, 0])                               # camera px per photo px
        # camera px per catalog um: the catalog outlines are in nominal um (catalog px x CATALOG_UM_PER_PX) and the
        # catalog pictures come from the same 50x camera as the full-stack photo (1 catalog px = 1 photo px),
        # so the measured photo um/px must not be used here
        s_cat = 1.0 / (CATALOG_UM_PER_PX * (1.0 / s_cam))
        S = gds_outline(p.path(g["gds"]), tuple(g.get("layer", [1, 0])))
        mask, valid = dark_mask(pre1, g["fit_box"])
        F, f_iou = fit_outline(S, mask, valid, s_cat)
        strip = apply(F, S)
        dots = []
        for pr, ds in zip(prs, g["dots"]):                                # median over the approach's last frames at rest
            found = [[find_dot(read(f), d)[0] for d in ds] for f in pr["pre_all"]]
            dots.append(np.median(np.array(found), axis=0))
        lines = [(d, cut_direction(pre1, d)) for d in dots[0]]
        parts = split_by_lines(strip, lines)
        if len(parts) < len(prs):
            sys.exit("%d cuts split the graphene into %d parts, fewer than %d presses: check the dots and fit_box"
                     % (len(lines), len(parts), len(prs)))
        taken, pieces = [], []
        for k, (pr, ds) in enumerate(zip(prs, dots)):
            chip = rigid_from_points(dots[0], ds)
            i, frac = pick([apply(chip, q) for q in parts], taken, apply(pr["M"], anchor))
            taken.append(i)
            piece_cam = apply(chip, parts[i])
            pieces.append(apply(inv(pr["M"]), piece_cam).tolist())
            pr.update(chip=chip, part=i, under_anchor=frac, piece_cam=piece_cam)
        for k, pr in enumerate(prs):
            graphene_rot = rot_deg(pr["chip"]) - rot_deg(pr["M"])
            out["presses"].append(dict(
                time=pr["time"], pre=pr["pre"].name, contact=pr["contact"].name, anchor_edge=round(pr["edge"], 2),
                cam_um_per_px=round(um_px / np.hypot(*pr["M"][:, 0]), 4), cam_rot_deg=round(rot_deg(pr["M"]), 3),
                chip_rot_deg=round(rot_deg(pr["chip"]), 3), piece_part=pr["part"], piece_under_anchor=round(pr["under_anchor"], 3),
                twist_from_previous_deg=None if k == 0 else round(graphene_rot - out["presses"][-1]["_graphene_rot"], 3),
                _graphene_rot=graphene_rot))
            print("press %d %s: piece = part %d (%.0f %% under the %s), camera %.4f um/px, twist from previous %s"
                  % (k + 1, pr["time"], pr["part"], 100 * pr["under_anchor"], out["anchor"], out["presses"][-1]["cam_um_per_px"],
                     "-" if k == 0 else "%.2f deg" % out["presses"][-1]["twist_from_previous_deg"]))
        for q in out["presses"]:
            q.pop("_graphene_rot")
        out.update(strip_fit_iou=round(f_iou, 4), cut_lines=[[d.tolist(), u.tolist()] for d, u in lines])
        print("graphene outline fitted in %s: IoU %.3f inside fit_box; %d cuts, %d parts" % (prs[0]["pre"].name, f_iou, len(lines), len(parts)))
        if f_iou < 0.6:
            print("WARNING: graphene outline fits poorly (IoU %.3f): check transfer_press1.png and fit_box" % f_iou)

        old, plan = p.out / "graphene.json", p.out / "graphene_plan.json"
        if old.exists() and "cell" in json.loads(old.read_text()):        # the plan's version from graphene.py
            shutil.copyfile(old, plan)
        compare = {}
        if plan.exists():
            prev = json.loads(plan.read_text())
            for k, (q, r) in enumerate(zip(prev.get("pieces_px", []), pieces), 1):
                A, B = region(q), region(r)
                compare["piece_%d" % k] = round(area(A & B) / max(area(A | B), 1e-9), 3)
        out["plan_vs_recording_iou"] = compare
        p.save("graphene", dict(source="transfer recording %s (prepare/transfer.json)" % c["watch"], pieces_px=pieces))

        for k, pr in enumerate(prs, 1):                                    # review pictures
            tiles = []
            for f in (pr["pre"], pr["contact"]):
                im = read(f)
                cv2.polylines(im, [np.round(apply(pr["chip"], q) * 4).astype(np.int32) for q in parts], True, (255, 255, 255), 1, cv2.LINE_AA, 2)
                cv2.polylines(im, [np.round(apply(pr["M"], anchor) * 4).astype(np.int32)], True, (0, 255, 255), 1, cv2.LINE_AA, 2)
                cv2.polylines(im, [np.round(pr["piece_cam"] * 4).astype(np.int32)], True, (0, 0, 255), 2, cv2.LINE_AA, 2)
                for d in dots[k - 1]:
                    cv2.circle(im, tuple(int(v) for v in d), 6, (0, 255, 0), 1)
                cv2.putText(im, f.name, (10, 30), 0, 0.8, (255, 255, 255), 2)
                tiles.append(im)
            cv2.imwrite(str(p.work / ("transfer_press%d.png" % k)), np.hstack(tiles))
        ov = photo.copy()
        for q, col in zip(pieces, [(0, 0, 255), (0, 200, 0), (255, 128, 0), (255, 0, 255)] * 4):
            cv2.polylines(ov, [np.round(np.array(q)).astype(np.int32)], True, col, 3)
        x0, y0, x1, y1 = p.c.get("region_px", (0, 0, hw[1], hw[0]))
        cv2.imwrite(str(p.work / "transfer_photo.png"), ov[y0:y1, x0:x1])

    for role, t in c.get("check", {}).items():                             # placed flakes vs the recording
        pr = rec.press(t)
        M, _ = contact_fit(pr, None)
        im = read(pr["contact"])
        G = grad(im, 1.2)
        P = apply(M, densify(max(flake_contours(p, role, hw), key=lambda q: cv2.contourArea(np.float32(q))), 1.0))
        ctr = P.mean(0)

        def sc(q):
            R = sim(q[0], 1, 0, 0)[:, :2]
            return edge_score(G, (P - ctr) @ R.T + ctr + q[1:])
        q0 = max(((sc((t_, dx, dy)), (t_, dx, dy)) for t_ in np.arange(-3, 3.01, 0.5)
                  for dx in np.arange(-10, 10.1, 1) for dy in np.arange(-10, 10.1, 1)))[1]
        r = minimize(lambda q: -sc(q), q0, method="Nelder-Mead", options=dict(
            initial_simplex=np.array(q0) + np.vstack([[0, 0, 0], np.diag([0.5, 1, 1])]), xatol=1e-3, fatol=1e-6))
        shift_um = (apply(inv(M), (ctr + r.x[1:])[None]) - apply(inv(M), ctr[None]))[0] * um_px
        out["checks"][role] = dict(time=t, contact=pr["contact"].name, offset_um=np.round(shift_um, 2).tolist(),
                                   rot_deg=round(float(r.x[0]), 2))
        flag = "" if np.hypot(*shift_um) <= 1.0 and abs(r.x[0]) <= 1.0 else "  <- placement disagrees with the recording"
        print("check %s in %s: the recording puts it %.2f um (%s) and %.2f deg from its placement%s"
              % (role, pr["contact"].name, np.hypot(*shift_um), ", ".join("%.2f" % v for v in shift_um), r.x[0], flag))

    p.save("transfer", out)
    record(p.params, "prepare/transfer", **{k: v for k, v in out.items() if k in ("presses", "checks", "strip_fit_iou", "plan_vs_recording_iou")})
    print("review: %s/transfer_press<k>.png (pieces red, anchor yellow, parts white, dots green), transfer_photo.png" % p.work)


if __name__ == "__main__":
    main()
