---
name: nanodevice_pads
description: Write the big pads (2/1, large beam current) of a six-piece dual-gated graphene device after nanodevice_electrodes. One big axis-aligned rectangle per electrode, in two opposite groups on the strip's two sides (columns left and right, or rows below and above, along the chip axis nearest the arms), with a trapezoidal tentacle reaching in to the electrode's tail.
---

# nanodevice_pads -- big pads of a six-piece stack

Status: in development (2026-11-17). Pads, tentacles and checks 1-4 exist.

User (2026-11-17): not many requirements on the big pads. They must be big, good polygons,
rectangular, spread around the stack, and connect to the tails of the electrodes through
trapezoidal tentacles coming out of each pad.

**Rule (user, 2026-12-01): the pads sandwich the device from two opposite sides** instead of
circling it: "the point of us requiring the pads to be on the two sides of the device is because
the chip holder for wire bonding only has pins on the sides", and "if the strip is horizontal then
the pads [have] to be above and below the strip". So the pads form two opposite groups on the
strip's two sides along the chip axis nearest the arms' direction x' (the pad axis): a left and a
right column for a near-vertical strip, a row below and a row above for a near-horizontal one
(the chip can be mounted either way round in the holder). With many arms the groups get long and
move out as far as the set rules need ("have the pads extend a wider region"). `--layout ring`
keeps the old circle for a device where the user asks for it. nanodevice_electrodes puts its
tails in two matching columns (`--tails sides`). Frames (user, 2026-12-01): "electrodes should use
the strip frame and the pads should use the absolute frame of the chip: the former is for
connecting the hallbar whereas the latter is for wirebonding." So each whole strip-frame tail
column goes to one pad group (GDS left/right or below/above). Stick to simple shapes. The fine electrodes
are thin (about 1 um), so dirt on them can break the contact: keep them short and let the
tentacles bridge the distance (the electrode skill puts the tails as close as the flakes
allow).

Same design principle as `nanodevice_topgate`: every part is a set expression, every rule a
set relation.

## Inputs and scope

Arguments can also come from `data/params.json` `args` (block `pads/<script>`); effective arguments
and choices go to `data/record.json`. See nanodevice_topgate, "Params and run record".

All in the device folder's `klayoutclaw/`:
- `result.gds` with the electrodes 2/0 from `nanodevice_electrodes` (GDS paths; the last
  point of each is its tail) and the channel 5/0 (its centre is the pads' centre).
- `data/prepared.gds` (flakes) and `data/params.json` (local frame and flake layers only;
  its old `layers.pads` [2,0], `layers.electrodes` and `pads`/`routing` blocks are ignored:
  here 2/0 = electrodes, 2/1 = big pads).

Writes only 2/1 (pads and tentacles as separate shapes); rerunning is safe. Python: on Linux plain `python3` (`docs/device_skills_linux.md`); on the Mac the
`instrMCPdev` conda env; run the procedure under `bash -c` (zsh does not split `$A`).

## Set rules

Pads Bₖ and tentacles Kₖ (2/1), leads Lₖ (2/0) with tails tₖ, F = bounding box of the flakes:
- Bₖ is an axis-aligned rectangle (GDS frame), both sides ≥ 60 um (big)
- Kₖ is a trapezoid; tₖ ∈ Kₖ; Kₖ ∩ Bₖ ≠ ∅; Kₖ ∩ Bⱼ = ∅ (j ≠ k)
- (Bₖ ∪ Kₖ) ∩ Lⱼ = ∅ for j ≠ k (each pad connects to exactly its own lead)
- Bₖ, Bⱼ 20 um apart; Kₖ 20 um from Kⱼ and Bⱼ (j ≠ k)
- sides layout: pad axis = the chip axis (GDS x or y) nearest the arms' direction x'; the tails'
  two strip-frame columns (sign of x' from the channel centre) go to the two opposite pad groups,
  the one with the smaller mean coordinate along the pad axis to the negative side (left / below),
  the other to the positive side (right / above); in each group the pads are in their tails' order
  along the other chip axis (tentacles do not cross)
- (Bₖ ∪ Kₖ) ∩ (F grown by 20 um, corners cut) = ∅ (clear of the stack;
  cut corners keep about 20 um from F at the corners too, not 20 × √2)
Numbers are Claude's choices.

## Glossary

Definitions given by the user, in the user's terms. Keep it up to date. Earlier terms are in
the `nanodevice_topgate`, `nanodevice_contacts` and `nanodevice_electrodes` glossaries.

| Term | Definition | Layer |
|---|---|---|
| big pads | big, rectangular, simple pads in two opposite groups on the stack's two sides (columns left and right, or rows below and above: the wire-bonding chip holder has pins on two sides only), large beam current; each connects to the tail of an electrode through a tentacle | 2/1 |
| tentacle | trapezoid coming out of a big pad, wide at the pad, narrow at the electrode's tail, making contact with the electrode | 2/1 |
| tail (of an electrode) | the outer end of an electrode, where its tentacle connects | last point of each 2/0 path |

## Procedure

```
cd <device>/klayoutclaw
P=<python>; S=<KlayoutClaw>/skills/nanodevice_pads/scripts; A="--flakes data/prepared.gds --params data/params.json --writes result.gds"
$P $S/pads.py $A
$P $S/check.py $A
for s in topgate contacts electrodes; do $P <KlayoutClaw>/skills/nanodevice_$s/scripts/check.py $A; done   # earlier layers unchanged
```
Rerun after every `nanodevice_electrodes` run (the tails move).

**Pads and tentacles** (2/1), `pads.py`.
- pad (`--layout sides`, default): `--size` 120 um square; pad axis = the chip axis nearest the
  arms' direction x' (GDS x: left and right columns; GDS y: rows below and above). The tails of
  each strip-frame tail column (x' < 0 or > 0 from the channel centre) go together to one pad
  group, the one with the smaller mean coordinate along the pad axis to the negative side, the
  other to the positive side; each group holds its pads in their tails' order along the other
  chip axis, `--gap` apart, centred on the channel centre along that axis; inner edges at
  centre ∓ r along the pad axis, pads running outward along it.
- pad (`--layout ring`): with u = unit(t − channel centre), its inner edge centred at
  m = centre + u·r, running outward along the axis nearest u;
- tentacle: trapezoid with both parallel sides across that axis, `--base` 40 um wide on
  the pad's inner edge (2 um inside the pad), `--tip` 4 um wide at the tail end; its centre
  line runs from the base centre through the tail and `--into` 5 um past it, so the fine
  lead overlaps the tentacle by about 5 um.
- r: the smallest from (the tails' farthest distance from the centre along the pad axis, or the tail radius for the ring,
  + `--reach` 20 um) upward in 5 um steps for which all set rules hold. Slanted tentacles need room:
  with 36 pads (16 arms per side) the columns start ~1.6 mm from the channel.

## Checks

1. pads are boxes with sides ≥ 60 um; tentacles are trapezoids.
2. one tentacle per lead holds its tail and joins exactly one pad; each pad has one
   tentacle; pads and tentacles touch no other lead.
3. pads 20 um apart; tentacles 20 um from other tentacles and pads.
4. pads and tentacles 20 um clear of the flakes' bounding box.

A worked example on a real device is kept with the device data, not in this repo. The user's hand-drawn reference pads are larger hand-drawn polygons, not
rectangles.
