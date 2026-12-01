---
name: nanodevice_prepare
description: First step of the six-piece device design. Place every flake of a finished stack in chip coordinates and write the device folder's klayoutclaw/data/prepared.gds, which nanodevice_topgate and the later skills read. Aligns the full-stack photo to the chip template's fine markers, fits each flake's catalog GDS (or picture) into the photo over all rotations, and places the invisible graphene pieces from the transfer stage's recording of the pickups (or, without one, from the stack plan through the flake that picked them up).
---

# nanodevice_prepare -- flakes in chip coordinates

Status: in development (2026-11-19). Align, fit, graphene and prepared exist; tested on one real
device (rebuilt its prepared.gds from params alone).

## Why

The design skills work on `data/prepared.gds`: the chip template plus every flake outline in chip
coordinates (um). The photo shows the stack, the catalog has each flake's outline (GDS from the
single-flake picture), the stack plan (`design.gds`, stack_design's blueprint) shows where the
graphene went. This skill joins them.

Monolayer graphene is invisible in the full-stack photo. The transfer stage's recording shows where it
went: just before each pickup the camera sees the graphene and its cuts on the chip, and at contact it
sees the stamp's lowest flake sharply. Without a recording the graphene comes from the plan, placed
relative to the flake that picked it up (the top hBN); on the first device the real pieces sat 4-6 um
from the plan's. The plan is not what happened: the operator may turn a flake during stacking (one
device had its bottom hBN turned 180 deg). So:
- fit every visible flake over **all** rotations, never in a window taken from the plan;
- read the device's deviation note (what happened during stacking and how it differs from the plan)
  before trusting the plan for anything but the graphene; if there is none, ask the operator.

## Inputs

`<device>/klayoutclaw/data/params.json`, block `prepare` (paths relative to the device folder):

```json
"prepare": {
 "photo": "photos/full_stack_raw.png", "template": "Template.gds",
 "field_center_um": [2500, 2500], "rotation_hint_deg": 0, "um_per_px": 0.06173,
 "marker_layer": [19, 0], "marker_pitch_um": 50, "region_px": [1150, 600, 2700, 2200],
 "flakes": {
  "top_top_hBN": {"gds": "ingredients/BN003a.gds", "layer": [20, 0]},
  "top_graphite": {"gds": "ingredients/Gt001a.gds", "layer": [30, 0]},
  "top_hBN": {"gds": "ingredients/BN001a.gds", "layer": [20, 0]},
  "bottom_hBN": {"gds": "ingredients/BN002a.gds", "layer": [20, 0]},
  "graphite": {"image": "ingredients/bottom_graphite_cut.png"}
 },
 "graphene": {"design": "design.gds", "picked_by": "top_hBN", "picked_by_layer": [40, 0],
              "pieces_layer": [2, 0], "compare": {"bottom_hBN": [50, 0]}},
 "transfer": {"watch": "watch_<yyyymmdd>_<hhmmss>", "anchor": "top_hBN", "cam_um_per_px": 0.29,
              "graphene": {"gds": "ingredients/Gr001a.gds", "layer": [1, 0], "fit_box": [250, 0, 650, 200],
                           "presses": ["13:36:01", "13:46:30", "14:00:14"],
                           "dots": [[[497, 177], [298, 300]], [[523, 300], [327, 430]], [[553, 437], [360, 572]]]},
              "check": {"graphite": "15:05:12"}},
 "deviations": "operator's note: what happened during stacking, how it differs from the plan"
}
```

- `field_center_um` and `rotation_hint_deg` (0 or 180): the chip's fine-marker fields are identical,
  so the field and the 0/180 choice come from the operator.
- A flake is one of: a catalog GDS layer (`gds`, `layer`: 20/0 hBN, 30/0 graphite outline; the
  GDS frame is the picture in um, layer 0/0), a picture with a transparent background (`image`, e.g.
  a cut piece cropped in PowerPoint), or a polygon already in photo px (`polygon_px`, traced by hand).
  Optional `scale` (default 1: the same 50x camera) and `rot_range` [lo, hi] (only to pin a rotation
  the operator confirmed after an ambiguous fit).
- `transfer` (optional): the transfer stage's recording folder (frames `f_HHMMSS_mmm_*.jpg` +
  `status.csv`), one time per graphene press in pickup order (the operator's narration), and per press
  the approximate camera px of each cut's end dot in that press's pre-press frame (`transfer.py --list`
  writes those frames to `work/prepare/`). `fit_box`: where the graphene is clear in the first pre-press
  frame. `check`: placed flakes to measure against a press's contact frame (e.g. the bottom graphite at
  its own pickup); nothing is moved.
- Roles: `top_top_hBN` 16/0, `top_graphite` 14/0, `top_hBN` 10/0, `bottom_hBN` 12/0, `graphite`
  (bottom graphite) 13/0; graphene pieces 11/1, 11/2, ... and their union 11/0.

Python: `python3` with klayout, numpy, scipy, opencv, gdstk (Linux: `docs/device_skills_linux.md`).

## Procedure

```
P=<device>/klayoutclaw/data/params.json; S=<KlayoutClaw>/skills/nanodevice_prepare/scripts
python3 $S/align.py --params $P       # 1 marker alignment -> data/gds_warp_px.npy (+ gate)
python3 $S/fit.py --params $P         # 2 every visible flake, all rotations -> data/prepare/<role>.json
python3 $S/graphene.py --params $P    # 3 graphene pieces from the plan -> data/prepare/graphene.json
python3 $S/transfer.py --params $P    # 3b pieces from the transfer recording (if prepare.transfer) -> graphene.json
python3 $S/prepared.py --params $P    # 4 data/traces.json + data/prepared.gds
```

1. **Align.** `fine_marker_align.py`: marker response map, lattice from blob pairs, hypothesis
   search, per-site refinement. The search keeps only windows around the marker lattice (flakes light
   up the response as much as the markers), anchors on the blob with the most neighbours at the marker
   pitch, and picks which site is which by matching each site's coded square pattern. Gate: at least 4
   sites, mean residual < 0.3 um, pixel size within 2 % of `um_per_px`. Review
   `work/prepare/markers.png`: the template squares (green) must sit on every marker.
2. **Fit.** Each flake's outline is fitted rigidly to the photo's edges (place_stack's sweep and edge
   refine) over all rotations in 45 deg windows. The best fit and the best one at least 90 deg away
   are reported; if the alternative's cost is within 15 % of the best, the script warns: compare
   `work/prepare/fit_<role>.png` (best green, alternative magenta), ask the operator, pin `rot_range`.
3. **Graphene.** The plan's last step cell (`S<n>_...`, or `cell`) is mapped onto the photo by fitting
   its outline of the `picked_by` flake to that flake's fit (IoU, all rotations); the pieces follow,
   clipped to that flake. Other plan layers listed in `compare` are reported for information only: a
   low IoU means the stack deviated from the plan there or that fit is wrong. Review
   `work/prepare/graphene.png` (active region in white).
   **3b. Transfer recording** (`transfer.py`, skipped without `prepare.transfer`). Per press: the
   contact frame (deepest Z) and the last pre-press frame of that approach (stage at rest, same X, Y, T; Z at least
   `pre_gap_um`, default 1.3, above the deepest). The anchor's outline from step 2 is edge-fitted in
   each contact frame (camera px <-> photo px; no mirror, ~0.29 um/px). The graphene's catalog outline is
   fitted in the first pre-press frame inside `fit_box`, the cuts (bright lines leaving the dots) split it
   into parts, the dots give the chip's motion between presses, and each press takes the untaken part
   most under the anchor. The plan's pieces are kept as `graphene_plan.json` and compared (IoU). Prints
   each piece's twist from the previous one. Review `work/prepare/transfer_press<k>.png` (piece red,
   anchor yellow, parts white, dots green) and `transfer_photo.png`. With `check`, a placed flake further
   than 1 um or 1 deg from where the recording shows it is flagged.
   Seen on the first device: chip features outside the contact area appear shifted by up to ~1.5 um in
   contact frames (the stamp's tilted surface near the front), so the chip is taken from the pre-press
   frame; under the contact it agrees with the pre-press frame within ~0.4 um.
4. **Prepared.** Contours of every fitted flake and the pieces go to `data/traces.json`;
   `make_prepared.py` maps them through the alignment into the template (template layers that collide
   with the flake layers move to 1xx/0). Review `work/prepare/all.png`.

Then continue with nanodevice_topgate. The fits, the plan mapping and the alignment quality are added to
`data/record.json` (nanodevice_topgate, "Params and run record").

## Limits

- A flake whose edges are mostly hidden under others is fitted only to a few degrees; the graphene
  placed through it inherits that (about 2 um on the first device). Check the overlay.
- Through-PDMS photos (stamp) are magnified (~6 %) and blurred: use them only as a check, with `scale`.
- Without a transfer recording the plan is the only source for the graphene.
- The recorder's frames are 1000x750 JPEG every 5 s (~0.29 um/px): pieces are good to about 1 um. A
  full-resolution frame saved at each press's start and deepest point would make them better.
- The cut-end dots are what tracks the chip between presses: keep marking each cut's end.

## Stacking photos (focus series on the stamp)

`stack_photos.py` registers the in-process photos (3 per step, each sharp in a different part of the
curved stamp) into the full-stack photo's frame and merges each step's sharp parts. Use it when a flake
is unclear in the full-stack photo: fit its catalog shape in the step that picked it up.
```
python3 $S/stack_photos.py --dir <device>/photos --ref <full-stack photo> --steps 0424,0425,0426 0427 ... \
    --labels "top-top hBN" "top graphite" ... --region x0 y0 x1 y1 --out <device>/klayoutclaw/work/photo_stack
```
