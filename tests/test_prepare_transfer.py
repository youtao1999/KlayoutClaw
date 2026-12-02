"""nanodevice_prepare transfer: the geometry that turns a cut graphene strip into pickup pieces (rigid chip
motion from the cut-end dots, splitting the strip at the cuts, choosing the part under the stamp's flake)."""
import os
import sys

import numpy as np
import pytest

pytest.importorskip("cv2")
pytest.importorskip("klayout.db")
pytest.importorskip("scipy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "nanodevice_prepare", "scripts"))
from transfer import apply, area, inv, pick, region, rigid_from_points, rot_deg, sim, split_by_lines  # noqa: E402

STRIP = np.array([[0, 0], [30, 0], [30, 150], [0, 150]], float)          # px, a strip along +y
CUTS = [(np.array([-5.0, 50.0]), np.array([1.0, 0.0])), (np.array([-5.0, 100.0]), np.array([1.0, 0.0]))]


def test_rigid_from_points_recovers_motion():
    A = np.array([[10.0, 20.0], [200.0, 140.0]])
    M = sim(-1.9, 1.0, 35.0, -120.0)
    R = rigid_from_points(A, apply(M, A))
    assert abs(rot_deg(R) + 1.9) < 1e-9
    assert np.allclose(apply(R, [[0, 0], [500, 300]]), apply(M, [[0, 0], [500, 300]]))
    assert np.allclose(apply(inv(M), apply(M, A)), A)


def test_split_by_two_cuts_gives_three_parts():
    parts = split_by_lines(STRIP, CUTS)
    assert sorted(round(area(region(q))) for q in parts) == [1500, 1500, 1500]


def test_pick_takes_the_untaken_part_under_the_flake():
    parts = split_by_lines(STRIP, CUTS)
    flake = np.array([[-10, 40], [40, 40], [40, 160], [-10, 160]], float)   # covers the two upper parts
    first, frac = pick(parts, [], flake)
    assert frac > 0.99
    second, _ = pick(parts, [first], flake)
    assert second != first
    lows = [i for i in range(3) if region(parts[i]).bbox().top <= 50000]   # y <= 50 px (region in 1/1000 px)
    assert first not in lows and second not in lows
