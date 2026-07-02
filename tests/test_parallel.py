import copy

import pytest

from statorforge.drc import check_connectivity, run_drc
from statorforge.geometry import build_layout
from statorforge.magnetics import gap_field
from statorforge.physics import MotorModel
from statorforge.winding import valid_parallel_counts
from tests.test_geometry_drc import small_spec


def test_valid_parallel_counts():
    # 12/10: antipodal symmetry -> 2 paths valid; 4 unequal phasors -> not
    assert valid_parallel_counts(12, 10) == [1, 2]
    # 12/16 (3:4 family, q0=3/4 base repeated 4x): 2 and 4 both valid
    assert valid_parallel_counts(12, 16) == [1, 2, 4]
    assert valid_parallel_counts(6, 8) == [1, 2]
    assert valid_parallel_counts(3, 4) == [1]


def _spec_par(n_par):
    spec = small_spec(layers=4, coils=12, poles=10)
    spec.envelope.stator_od_mm = 130.0
    spec.design.coils, spec.design.poles = 12, 10
    spec.design.r_coil_out_mm = 44.0
    spec.design.parallel_paths = n_par
    return spec


@pytest.fixture(scope="module")
def models():
    out = {}
    for n_par in (1, 2):
        spec = _spec_par(n_par)
        lay = build_layout(spec)
        gap = gap_field(spec.magnets, spec.envelope, spec.fab,
                        spec.design.poles, spec.design.r_coil_in_mm - 1,
                        spec.design.r_coil_out_mm + 1)
        out[n_par] = MotorModel(spec=spec, layout=lay, gap=gap)
    return out


def test_parallel_layout_drc_clean(models):
    for n_par, m in models.items():
        violations = run_drc(m.layout, m.layout.design.space_mm,
                             m.spec.fab.edge_clearance_mm)
        assert violations == [], (n_par,
                                  "\n".join(str(v) for v in violations[:10]))
        ok, msg = check_connectivity(m.layout)
        assert ok, msg


def test_path_emf_balance(models):
    assert models[2].path_emf_balance() < 0.01


def test_kt_halves_with_two_paths(models):
    kt1, _ = models[1].kt_sin()
    kt2, _ = models[2].kt_sin()
    assert kt2 == pytest.approx(kt1 / 2, rel=0.02)


def test_resistance_quarters_with_two_paths(models):
    r1 = models[1].resistance_phase(25.0)
    r2 = models[2].resistance_phase(25.0)
    assert r2 == pytest.approx(r1 / 4, rel=0.10)


def test_same_output_power_capability(models):
    """Same torque needs 2x current at 2x paths, but copper loss stays
    equal (same copper volume) -> same efficiency."""
    op1 = models[1].solve_op_point(0.15, 2000)
    op2 = models[2].solve_op_point(0.15, 2000)
    assert op2.i_pk == pytest.approx(2 * op1.i_pk, rel=0.02)
    assert op2.p_cu_w == pytest.approx(op1.p_cu_w, rel=0.05)
    assert op2.j_rms_a_mm2 == pytest.approx(op1.j_rms_a_mm2, rel=0.05)


def test_invalid_parallel_rejected():
    spec = _spec_par(4)     # 12/10 supports only 1 or 2
    with pytest.raises(ValueError):
        build_layout(spec)
