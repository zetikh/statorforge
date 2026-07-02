"""Fast closed-form sizing formulas.

Used (a) by the optimizer to scan thousands of candidates cheaply and
(b) as an INDEPENDENT cross-check of the numeric Lorentz integration.

Derivation of the torque constant (see docs/theory.md):
a full-pitch turn whose radial sides span [r_i, r_o] linking the fundamental
field B1 has flux-linkage derivative peak per mech. radian
    dlambda/dtheta|_pk = B1 * (r_o^2 - r_i^2)
For a winding of N_ph series turns per phase with winding factor kw and
balanced sinusoidal q-axis currents of peak I:
    T = (3/2) * kw * N_ph * B1 * (r_o^2 - r_i^2) * I
Here each spiral turn k has its own radial span (turns nest inward), so we
sum spans per turn instead of multiplying by a single (r_o^2 - r_i^2).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .magnetics import GapField
from .spec import DesignParams, FabLimits
from .winding import make_plan


def turn_spans_mm(dp: DesignParams, n_turns: int):
    """Radial span [r_ik, r_ok] of each turn centerline (mm)."""
    w, s = dp.trace_w_mm, dp.space_mm
    spans = []
    for k in range(n_turns):
        d = w / 2 + k * (w + s)
        r_i = dp.r_coil_in_mm + d
        r_o = dp.r_coil_out_mm - d
        if r_o <= r_i:
            break
        spans.append((r_i, r_o))
    return spans


def turns_fit_estimate(dp: DesignParams, fab: FabLimits) -> int:
    w, s = dp.trace_w_mm, dp.space_mm
    half_ang = dp.coil_fill * math.pi / dp.coils
    radial_depth = (dp.r_coil_out_mm - dp.r_coil_in_mm) / 2
    angular_halfwidth = dp.r_coil_in_mm * math.sin(half_ang)
    cavity = fab.via_pad_mm / 2 + s + w
    room = min(radial_depth, angular_halfwidth) - cavity
    return max(0, int(room // (w + s)))


def kt_analytic(dp: DesignParams, gap: GapField, n_turns: int) -> float:
    """Nm per A_pk, balanced sinusoidal currents."""
    plan = make_plan(dp.coils, dp.poles)
    kw = plan.winding_factor
    b1 = gap.b_fundamental()
    coils_per_phase = dp.coils // 3
    s_sum = 0.0
    for (r_i, r_o) in turn_spans_mm(dp, n_turns):
        r_i_m = max(r_i * 1e-3, gap.r_in_m)
        r_o_m = min(r_o * 1e-3, gap.r_out_m)
        if r_o_m > r_i_m:
            s_sum += r_o_m ** 2 - r_i_m ** 2
    return (1.5 * kw * b1 * coils_per_phase * dp.layers * s_sum
            / dp.parallel_paths)


def r_phase_analytic(dp: DesignParams, fab: FabLimits, n_turns: int,
                     temp_c: float = 25.0) -> float:
    from .physics import rho_cu
    w = dp.trace_w_mm
    half_ang = dp.coil_fill * math.pi / dp.coils
    length_mm = 0.0
    for k, (r_i, r_o) in enumerate(turn_spans_mm(dp, n_turns)):
        d = w / 2 + k * (w + dp.space_mm)
        ha_o = max(half_ang - d / r_o, 0.05)
        ha_i = max(half_ang - d / r_i, 0.05)
        length_mm += 2 * (r_o - r_i) + 2 * ha_o * r_o + 2 * ha_i * r_i
    length_m = length_mm * 1e-3 * dp.layers * (dp.coils // 3)
    area = w * 1e-3 * fab.copper_thickness_m
    return rho_cu(temp_c) * length_m / area / dp.parallel_paths ** 2


@dataclass
class QuickPerf:
    kt: float
    r_phase: float
    n_turns: int
    i_pk: float
    p_cu: float
    v_needed_pk: float
    j_rms: float
    feasible_v: bool


def quick_perf(dp: DesignParams, gap: GapField, fab: FabLimits,
               torque_nm: float, speed_rpm: float, vdc: float,
               temp_c: float = 80.0) -> QuickPerf:
    n = dp.turns_per_layer or turns_fit_estimate(dp, fab)
    if n <= 0:
        return QuickPerf(0, 1e9, 0, 1e9, 1e9, 1e9, 1e9, False)
    kt = kt_analytic(dp, gap, n)
    if kt <= 0:
        return QuickPerf(0, 1e9, n, 1e9, 1e9, 1e9, 1e9, False)
    r = r_phase_analytic(dp, fab, n, temp_c)
    i_pk = torque_nm / kt
    i_rms = i_pk / math.sqrt(2)
    p_cu = 3 * i_rms ** 2 * r
    omega_m = speed_rpm * 2 * math.pi / 60
    e_pk = kt / 1.5 * omega_m   # = lambda'_1 * omega_m (per phase, aligned)
    v_needed = e_pk + i_pk * r  # inductance ignored at quick stage
    j = (i_rms / dp.parallel_paths) / (
        dp.trace_w_mm * fab.copper_thickness_m * 1e3)
    return QuickPerf(kt=kt, r_phase=r, n_turns=n, i_pk=i_pk, p_cu=p_cu,
                     v_needed_pk=v_needed, j_rms=j,
                     feasible_v=v_needed <= 0.95 * vdc / math.sqrt(3))
