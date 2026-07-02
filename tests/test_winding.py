import math

import pytest

from statorforge.winding import COMBOS, make_plan, phase_balance, validate_combo

# textbook winding factors for 3-phase fractional-slot concentrated windings
KNOWN_KW = {
    (6, 8): 0.866,
    (9, 12): 0.866,
    (12, 16): 0.866,
    (9, 10): 0.945,
    (9, 8): 0.945,
    (12, 10): 0.933,
    (12, 14): 0.933,
}


@pytest.mark.parametrize("combo,expected", sorted(KNOWN_KW.items()))
def test_winding_factor_matches_literature(combo, expected):
    plan = make_plan(*combo)
    assert plan.winding_factor == pytest.approx(expected, abs=0.005)


@pytest.mark.parametrize("combo", COMBOS)
def test_all_combos_balanced(combo):
    plan = make_plan(*combo)
    mag_err, ang_err = phase_balance(plan)
    assert mag_err < 1e-6
    assert ang_err < 1e-6
    counts = [0, 0, 0]
    for ph, sgn in plan.layout:
        counts[ph] += 1
        assert sgn in (-1, 1)
    assert counts == [combo[0] // 3] * 3


def test_bad_combos_rejected():
    with pytest.raises(ValueError):
        validate_combo(6, 6)       # coils == poles
    with pytest.raises(ValueError):
        validate_combo(7, 8)       # not multiple of 3
    with pytest.raises(ValueError):
        validate_combo(6, 7)       # odd poles
