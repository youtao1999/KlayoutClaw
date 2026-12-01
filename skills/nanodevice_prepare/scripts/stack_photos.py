"""Register the in-process stacking photos into the full-stack photo's frame and combine the sharp parts of
each stacking step.

During stacking the half-made stack sits on the curved PDMS stamp, so each step is photographed as a focus
series (usually 3 photos): each photo is sharp in a different part. This script
1. registers every photo to the next one in the list (the full-stack photo last): a coarse search over
   rotation and shift (normalised cross-correlation of gradient images), then ECC refinement (rigid);
   the chain gives each photo's map into the full-stack photo;
2. per step, warps its photos into the full-stack frame and merges them, each pixel taken mostly from the
   photo that is sharpest there (local Laplacian energy);
3. draws the sharp edges of every step on the full-stack photo, one colour per step.

Usage: python3 stack_photos.py --dir <device>/photos --ref <full-stack> --steps <a>,<b>,<c> <d> <e>,<f>,<g> ... \
           --out <device>/klayoutclaw/work/photo_stack [--region x0 y0 x1 y1] [--labels "top-top hBN" ...]
--steps: one entry per stacking step, in stacking order; photos of one step (a focus series) joined by commas.
--region: crop of the full-stack frame for the outputs (px), default the whole photo.
Outputs in --out: step<k>.png (sharp composite of each step in the full-stack frame), edges.png (sharp edges
of every step on the full-stack photo), montage.png, transforms.json (2x3 matrix photo px -> full-stack px,
score per link). Raw photos are only read.
"""
import argparse
import json
import os

import cv2
import numpy as np

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--dir", required=True)
ap.add_argument("--ref", required=True, help="full-stack photo (file stem), the frame of every output")
ap.add_argument("--steps", nargs="+", required=True)
ap.add_argument("--labels", nargs="*", default=[])
ap.add_argument("--out", required=True)
ap.add_argument("--region", type=int, nargs=4)
ap.add_argument("--max-rot", type=float, default=4.0, help="deg searched around 0 for each link")
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)

steps = [s.split(",") for s in a.steps]
order = [n for s in steps for n in s] + [a.ref]
path = lambda n: os.path.join(a.dir, n + ".png")
A3 = lambda M: np.vstack([M, [0, 0, 1]])


def grad(im, f):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), (0, 0), 1.0)
    m = cv2.GaussianBlur(np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)), (0, 0), 1.5)
    return m / (np.percentile(m, 99.5) + 1e-9)


def register(A, B):
    """Rigid 2x3 matrix (rotation + shift) mapping photo A px -> photo B px, and the score of the last stage.
    shortcut: no scale (the lab camera and the through-PDMS photos measured 1.00 +- 0.01); add it if a setup needs it."""
    f = 0.125
    ga, gb = grad(A, f), grad(B, f)
    h, w = gb.shape
    best = None
    for th in np.arange(-a.max_rot, a.max_rot + 1e-9, 0.5):
        R = cv2.getRotationMatrix2D((w / 2, h / 2), th, 1.0)
        t = cv2.warpAffine(ga, R, (w, h))[h // 4:3 * h // 4, w // 4:3 * w // 4]
        _, sc, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gb, t, cv2.TM_CCOEFF_NORMED))
        if best is None or sc > best[0]:
            R[:, 2] += [loc[0] - w // 4, loc[1] - h // 4]
            best = (sc, R)
    M = best[1].copy()
    M[:, 2] /= f                                          # full-resolution matrix
    score, how = best[0], "coarse"
    for f in (0.25, 0.5):
        ga, gb = grad(A, f), grad(B, f)
        W = M.copy()
        W[:, 2] *= f
        try:
            sc, W = cv2.findTransformECC(ga, gb, W.astype(np.float32), cv2.MOTION_EUCLIDEAN,
                                         (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6), None, 5)
        except cv2.error:
            break
        W = W.astype(float)
        W[:, 2] /= f
        rot = np.degrees(np.arctan2(W[1, 0], W[0, 0]) - np.arctan2(M[1, 0], M[0, 0]))
        if np.hypot(*(W[:, 2] - M[:, 2])) > 6 / f or abs(rot) > 1.0:
            break                                          # refinement ran away: keep the previous estimate
        M, score, how = W, float(sc), "ecc"
    return M, float(score), how


# chain: every photo to the next; compose into the reference frame
links, Ms = {}, {a.ref: np.eye(3)}
imgs = {}
load = lambda n: imgs.setdefault(n, cv2.imread(path(n)))
for n, nxt in zip(order[-2::-1], order[:0:-1]):           # walk back from the reference
    M, sc, how = register(load(n), load(nxt))
    Ms[n] = Ms[nxt] @ A3(M)
    links[n] = dict(to=nxt, stage=how, score=round(sc, 4), rot_deg=round(float(np.degrees(np.arctan2(M[1, 0], M[0, 0]))), 3),
                    shift_px=np.round(M[:, 2], 2).tolist())
    print("%s -> %s  %s %.3f  rot %.2f deg  shift %s" % (n, nxt, how, sc, links[n]["rot_deg"], np.round(M[:, 2], 1)))
    imgs.pop(nxt, None) if nxt != a.ref else None
json.dump(dict(ref=a.ref, steps=steps, photo_to_ref={n: Ms[n][:2].round(6).tolist() for n in order}, links=links),
          open(os.path.join(a.out, "transforms.json"), "w"), indent=1)

ref = cv2.imread(path(a.ref))
H, W = ref.shape[:2]
x0, y0, x1, y1 = a.region or (0, 0, W, H)
C = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], float)      # ref px -> crop px
size = (x1 - x0, y1 - y0)


def sharpness(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(g, (0, 0), 1.0), cv2.CV_32F)), (0, 0), 12)


COLS = [(255, 255, 0), (255, 0, 255), (0, 255, 255), (0, 128, 255), (0, 255, 0), (255, 128, 0), (128, 128, 255),
        (255, 255, 255), (0, 0, 255), (128, 255, 128)]
edges = ref[y0:y1, x0:x1].copy()
tiles = []
for k, s in enumerate(steps, 1):
    acc, wsum, smax = 0, 0, 0
    for n in s:
        T = (C @ Ms[n])[:2]
        im = cv2.warpAffine(cv2.imread(path(n)), T, size, flags=cv2.INTER_LINEAR)
        valid = cv2.warpAffine(np.ones(cv2.imread(path(n)).shape[:2], np.float32), T, size) > 0.5
        sh = sharpness(im) * valid
        wgt = (sh + 1e-6) ** 4 * valid
        acc = acc + im.astype(np.float32) * wgt[..., None]
        wsum = wsum + wgt
        smax = np.maximum(smax, sh)
    comp = (acc / np.maximum(wsum, 1e-12)[..., None]).clip(0, 255).astype(np.uint8)
    label = a.labels[k - 1] if k <= len(a.labels) else "+".join(s)
    cv2.imwrite(os.path.join(a.out, "step%d.png" % k), comp)
    # sharp edges of this step: Canny on the composite where the step is in focus
    g = cv2.GaussianBlur(cv2.cvtColor(comp, cv2.COLOR_BGR2GRAY), (0, 0), 2.0)
    e = cv2.Canny(g, 8, 20) > 0
    e &= smax > 0.5 * np.percentile(smax[smax > 0], 90)
    col = COLS[(k - 1) % len(COLS)]
    edges[cv2.dilate(e.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = col
    t = cv2.resize(comp, None, fx=0.4, fy=0.4)
    cv2.putText(t, "%d %s" % (k, label), (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 3)
    cv2.putText(t, "%d %s" % (k, label), (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
    tiles.append(t)
    print("step %d (%s): %s" % (k, label, ", ".join(s)))
for k, s in enumerate(steps, 1):                          # legend
    label = a.labels[k - 1] if k <= len(a.labels) else "+".join(s)
    cv2.putText(edges, "%d %s" % (k, label), (15, 40 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 5)
    cv2.putText(edges, "%d %s" % (k, label), (15, 40 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.1, COLS[(k - 1) % len(COLS)], 2)
cv2.imwrite(os.path.join(a.out, "edges.png"), edges)
cols = 3
tiles += [np.zeros_like(tiles[0])] * (-len(tiles) % cols)
cv2.imwrite(os.path.join(a.out, "montage.png"),
            np.vstack([np.hstack(tiles[r * cols:(r + 1) * cols]) for r in range(len(tiles) // cols)]))
print("outputs in %s" % a.out)
