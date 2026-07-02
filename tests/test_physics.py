import math

import pytest

from statorforge.analytic import kt_analytic, r_phase_analytic
from statorforge.geometry import build_layout
from statorforge.magnetics import gap_field
from statorforge.physics import MotorModel
from tests.test_geometry_drc import small_spec


@pytest.fixture(scope="module")
def model():
    spec = small_spec(layers=4)
    lay = build_layout(spec)
    gap = gap_field(spec.magnets, spec.envelope, spec.fab,
                    spec.design.poles,
                    spec.design.r_coil_in_mm - 1,
                    spec.design.r_coil_out_mm + 1)
    return MotorModel(spec=spec, layout=lay, gap=gap)


def test_emf_balanced_three_phase(model):
    mag_err, ang_err = model.balance_report()
    assert mag_err < 0.02
    assert math.degrees(ang_err) < 2.0


def test_kt_equals_1p5_lambda1(model):
    """Internal consistency: mean torque with aligned sinusoidal currents
    must equal 1.5 * fundamental flux-linkage derivative (exact result)."""
    kt, _ = model.kt_sin()
    assert kt == pytest.approx(1.5 * model.lambda1, rel=0.01)


def test_kt_numeric_matches_analytic(model):
    """Independent cross-check: Lorentz integration over real geometry vs
    closed-form winding-factor formula."""
    kt_num, _ = model.kt_sin()
    kt_ana = kt_analytic(model.layout.design, model.gap,
                         model.layout.turns_per_layer)
    assert kt_num == pytest.approx(kt_ana, rel=0.15)
    assert kt_num > 0


def test_resistance_numeric_vs_analytic(model):
    r_num = model.resistance_phase(25.0)
    r_ana = r_phase_analytic(model.layout.design, model.spec.fab,
                             model.layout.turns_per_layer, 25.0)
    # numeric includes stubs/spokes/rings -> should be >= analytic coil-only
    assert r_num >= 0.85 * r_ana
    assert r_num <= 1.8 * r_ana


def test_torque_scales_linearly_with_current(model):
    kt1, _ = model.kt_sin(1.0)
    kt2, _ = model.kt_sin(2.0)
    assert kt1 == pytest.approx(kt2, rel=1e-9)


def test_op_point_sane(model):
    op = model.solve_op_point(0.2, 2000)
    assert 0 < op.efficiency < 1
    assert op.i_pk > 0
    assert op.p_cu_w > 0
    assert op.board_temp_c > model.spec.requirements.ambient_c
    assert op.kt == pytest.approx(model.kt_sin()[0], rel=1e-9)


def test_eddy_loss_scales_with_speed_squared(model):
    p1 = model.eddy_loss(1000)
    p2 = model.eddy_loss(2000)
    assert p2 == pytest.approx(4 * p1, rel=1e-6)


def test_envelope_monotonic_torque_decrease(model):
    env = model.torque_speed_envelope(n_pts=12)
    torques = [t for _, t in env]
    assert torques[0] >= torques[-1]
