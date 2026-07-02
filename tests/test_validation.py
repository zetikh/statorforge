import numpy as np
import pytest

from statorforge.femm_export import femm_lua
from statorforge.spec import Envelope, FabLimits, MagnetSpec
from statorforge.validation import validate_field


@pytest.fixture(scope="module")
def fv():
    return validate_field(MagnetSpec(), Envelope(air_gap_mm=1.0),
                          FabLimits(board_thickness_mm=1.2),
                          poles=10, r_mean_mm=29.75)


def test_fd_solver_converges(fv):
    assert fv.converged


def test_fd_matches_analytic_fundamental(fv):
    """The FD solution (with fringing) must agree with the analytic model
    on the fundamental within 12 %."""
    assert abs(fv.dev_b1_pct) < 12.0


def test_fd_plateau_reasonable(fv):
    assert abs(fv.dev_plateau_pct) < 15.0
    assert 0.3 < fv.b_plateau_fd < 1.2


def test_fd_profile_alternates(fv):
    b = np.array(fv.profile_b_t)
    assert b.max() > 0.3 and b.min() < -0.3
    # one pole pair -> net flux ~ zero
    assert abs(b.mean()) < 0.05 * np.abs(b).max()


def test_fringing_grows_with_pole_count():
    """Physics sanity: shorter pole pitch relative to gap -> more fringing
    -> FD fundamental drops further below the analytic value."""
    dev = {}
    for poles in (8, 16):
        f = validate_field(MagnetSpec(), Envelope(air_gap_mm=1.0),
                           FabLimits(board_thickness_mm=1.2),
                           poles=poles, r_mean_mm=29.75)
        dev[poles] = f.dev_b1_pct
    assert dev[16] < dev[8]


def test_femm_script_structure():
    lua = femm_lua(MagnetSpec(), Envelope(), FabLimits(), 10, 30.0)
    assert lua.count("mi_setblockprop") == 1 + 2 + 8  # air + yokes + magnets
    assert 'mi_addmaterial("NdFeBSF"' in lua
    assert "mi_analyze()" in lua
    assert "mo_getb" in lua
    assert lua.count("mi_drawrectangle") == 1 + 2 + 8
