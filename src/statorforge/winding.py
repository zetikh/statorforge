"""Concentrated-winding slot/pole combinatorics via the star-of-slots method.

Each stator "slot" here is one wedge coil. For coil i (i = 0..Q-1) centred at
mechanical angle 2*pi*i/Q, the EMF phasor sits at electrical angle
alpha_i = (p/2) * 2*pi*i/Q.  Coils are assigned to the phase axis (0, 120,
240 deg) nearest to alpha_i, with negative sign if the opposite axis is nearer.

Winding factor = distribution factor (phasor sum) x pitch factor
k_p = sin( (p/2) * pi / Q ) for a coil spanning one slot pitch.

Reference: Bianchi & Dai Pre, "Use of the star of slots in designing
fractional-slot single-layer synchronous motors", IEE Proc. 2006.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass
from typing import List, Tuple

#: Curated feasible (coils, poles) combinations for 3-phase PCB stators.
COMBOS: List[Tuple[int, int]] = [
    (3, 4), (6, 8), (9, 8), (9, 10), (9, 12),
    (12, 10), (12, 14), (12, 16), (15, 20), (18, 24),
]


@dataclass
class WindingPlan:
    coils: int
    poles: int
    #: per-coil (phase index 0..2, sign +1/-1), coil i centred at 2*pi*i/Q
    layout: List[Tuple[int, int]]
    winding_factor: float

    @property
    def coils_per_phase(self) -> int:
        return self.coils // 3

    @property
    def pole_pairs(self) -> int:
        return self.poles // 2


def validate_combo(q: int, p: int) -> None:
    if q % 3 != 0:
        raise ValueError(f"coil count {q} must be a multiple of 3 (3-phase)")
    if p % 2 != 0:
        raise ValueError(f"pole count {p} must be even")
    if q == p:
        raise ValueError("coils == poles produces zero net EMF")
    plan = make_plan(q, p, _validate=False)
    counts = [0, 0, 0]
    for ph, _ in plan.layout:
        counts[ph] += 1
    if counts != [q // 3] * 3:
        raise ValueError(f"combo {q}/{p} is unbalanced across phases: {counts}")
    if plan.winding_factor < 0.5:
        raise ValueError(f"combo {q}/{p} winding factor too low "
                         f"({plan.winding_factor:.3f})")


# 60-degree phase-belt map: electrical sector -> (phase index, sign).
# Sequence A, -C, B, -A, C, -B around the electrical circle. This is the
# canonical assignment and is provably balanced for feasible 3-phase FSCW
# slot/pole combinations.
_BELT = {0: (0, 1), 1: (2, -1), 2: (1, 1),
         3: (0, -1), 4: (2, 1), 5: (1, -1)}


def make_plan(q: int, p: int, _validate: bool = True) -> WindingPlan:
    if _validate:
        validate_combo(q, p)
    pp = p // 2
    layout: List[Tuple[int, int]] = []
    for i in range(q):
        alpha = (2 * math.pi * i / q * pp) % (2 * math.pi)
        # Belts must be CENTRED on the phase axes (0, 60, 120... deg), i.e.
        # sector k covers [60k - 30, 60k + 30) deg -- hence the +30 deg
        # shift. Boundaries on the axes themselves mis-assign combos whose
        # phasors land exactly between axes (e.g. 12/10, 12/14).
        sector = int((alpha + math.pi / 6 + 1e-9) // (math.pi / 3)) % 6
        layout.append(_BELT[sector])

    # distribution factor from the actual phasor sum of phase 0
    phasors = []
    for i, (ph, sgn) in enumerate(layout):
        if ph == 0:
            alpha = 2 * math.pi * i / q * pp
            phasors.append(sgn * cmath.exp(1j * alpha))
    n = len(phasors)
    kd = abs(sum(phasors)) / n if n else 0.0
    kp = abs(math.sin(pp * math.pi / q))
    return WindingPlan(coils=q, poles=p, layout=layout, winding_factor=kd * kp)


def valid_parallel_counts(q: int, p: int) -> List[int]:
    """Parallel path counts n for which splitting the coils into n
    contiguous angular blocks yields IDENTICAL complex EMF phasor sums per
    phase in every block (no circulating currents). Always includes 1."""
    plan = make_plan(q, p, _validate=False)
    pp = p // 2
    out = [1]
    for n in range(2, q // 3 + 1):
        if q % n or (q // 3) % n:
            continue
        block = q // n
        ok = True
        for phase in range(3):
            sums = []
            for g in range(n):
                s = 0j
                cnt = 0
                for i in range(g * block, (g + 1) * block):
                    ph, sgn = plan.layout[i]
                    if ph == phase:
                        s += sgn * cmath.exp(1j * (2 * math.pi * i / q * pp))
                        cnt += 1
                if cnt != q // 3 // n:
                    ok = False
                sums.append(s)
            if any(abs(s - sums[0]) > 1e-9 * max(abs(sums[0]), 1e-12)
                   for s in sums[1:]):
                ok = False
        if ok:
            out.append(n)
    return out


def phase_balance(plan: WindingPlan) -> Tuple[float, float]:
    """Return (max relative magnitude error, max angle error rad from 120 deg).

    Verifies the three phase phasor sums form a balanced set.
    """
    sums = []
    for phase in range(3):
        s = 0j
        for i, (ph, sgn) in enumerate(plan.layout):
            if ph == phase:
                alpha = 2 * math.pi * i / plan.coils * plan.pole_pairs
                s += sgn * cmath.exp(1j * alpha)
        sums.append(s)
    mags = [abs(s) for s in sums]
    mag_err = (max(mags) - min(mags)) / max(mags)
    angs = sorted(cmath.phase(s) % (2 * math.pi) for s in sums)
    gaps = [(angs[1] - angs[0]), (angs[2] - angs[1]),
            (2 * math.pi - angs[2] + angs[0])]
    ang_err = max(abs(g - 2 * math.pi / 3) for g in gaps)
    return mag_err, ang_err
