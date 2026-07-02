import numpy as np
import pytest

from statorforge.magnetics import gap_field
from statorforge.spec import Envelope, FabLimits, MagnetSpec


def _default_field(hot=False):
    return gap_field(MagnetSpec(), Envelope(), FabLimits(), poles=8,
                     r_in_mm=20.0, r_out_mm=50.0, hot=hot)


def test_gap_flux_density_hand_calc():
    # Br=1.30, l_mt = 6 mm, g_t = 2*1.0 + 1.0 = 3 mm, mu_r = 1.05
    # B_g = 1.30 * 6 / (6 + 1.05*3) = 0.8525 T
    gf = _default_field(hot=False)
    assert gf.b_g == pytest.approx(1.30 * 6 / (6 + 1.05 * 3), rel=1e-6)


def test_hot_field_weaker():
    assert _default_field(hot=True).b_g < _default_field(hot=False).b_g


def test_fundamental_amplitude():
    gf = _default_field()
    b1_expected = gf.b_g * (4 / np.pi) * np.sin(np.pi * 0.85 / 2)
    assert gf.b_fundamental() == pytest.approx(b1_expected, rel=1e-9)


def test_field_reconstructs_square_wave():
    gf = _default_field()
    # at a pole centre the harmonic sum should approach the plateau
    b_centre = gf.b_axial(np.array([0.035]), np.array([0.0]), 0.0)[0]
    assert abs(b_centre - gf.b_g) / gf.b_g < 0.20
    # zero outside the magnet annulus
    assert gf.b_axial(np.array([0.010]), np.array([0.0]), 0.0)[0] == 0.0
    assert gf.b_axial(np.array([0.060]), np.array([0.0]), 0.0)[0] == 0.0


def test_field_alternates_between_poles():
    gf = _default_field()
    r = np.array([0.035])
    pole_pitch = 2 * np.pi / 8
    b1 = gf.b_axial(r, np.array([0.0]), 0.0)[0]
    b2 = gf.b_axial(r, np.array([pole_pitch]), 0.0)[0]
    assert b1 * b2 < 0
    assert abs(abs(b1) - abs(b2)) < 1e-9
