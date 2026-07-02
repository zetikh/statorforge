import pytest

from statorforge.drc import check_connectivity, run_drc
from statorforge.geometry import build_layout
from statorforge.spec import (DesignParams, Envelope, FabLimits, Requirements,
                              Spec)


def small_spec(layers=4, coils=6, poles=8):
    return Spec(
        requirements=Requirements(torque_nm=0.2, speed_rpm=2000, vdc=24),
        envelope=Envelope(stator_od_mm=112.0, bore_d_mm=12.0),
        fab=FabLimits(layers=layers),
        design=DesignParams(poles=poles, coils=coils, layers=layers,
                            trace_w_mm=0.4, space_mm=0.2,
                            r_coil_in_mm=20.0, r_coil_out_mm=38.0),
        name="test_motor")


@pytest.mark.parametrize("layers", [2, 4, 6])
def test_layout_generates_and_is_drc_clean(layers):
    spec = small_spec(layers=layers)
    lay = build_layout(spec)
    assert lay.turns_per_layer >= 3
    # one spiral item per coil per layer (exclude interconnect spokes)
    import re
    spirals = [it for it in lay.items
               if re.fullmatch(r"[ABC]\.c\d+\.L\d+", it.node)]
    assert len(spirals) == 6 * layers
    violations = run_drc(lay, spec.design.space_mm,
                         spec.fab.edge_clearance_mm)
    assert violations == [], "\n".join(str(v) for v in violations[:20])
    ok, msg = check_connectivity(lay)
    assert ok, msg


def test_larger_combo_drc_clean():
    spec = small_spec(layers=4, coils=9, poles=12)
    spec.envelope.stator_od_mm = 120.0
    spec.design.poles, spec.design.coils = 12, 9
    spec.design.r_coil_out_mm = 46.0
    lay = build_layout(spec)
    violations = run_drc(lay, spec.design.space_mm,
                         spec.fab.edge_clearance_mm)
    assert violations == [], "\n".join(str(v) for v in violations[:20])


def test_board_fits_envelope():
    spec = small_spec()
    lay = build_layout(spec)
    assert 2 * lay.board.r_out <= spec.envelope.stator_od_mm + 1e-6


def test_forced_turns_respected():
    spec = small_spec()
    spec.design.turns_per_layer = 3
    lay = build_layout(spec)
    assert lay.turns_per_layer == 3
