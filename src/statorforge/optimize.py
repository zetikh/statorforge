"""Two-stage design-space search.

Stage 1: scan a discrete grid of (slot/pole combo, layers, trace width,
inner/outer coil radii) with the fast analytic model; keep feasible
candidates ranked by an efficiency-first score.

Stage 2: fully generate the top candidates (real geometry), run the numeric
physics engine + DRC, and return the best VERIFIED design.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from . import analytic
from .geometry import (Layout, build_layout, inner_radius_floor_mm,
                       outer_band_budget_mm)
from .magnetics import gap_field
from .physics import MotorModel, OpPoint
from .spec import DesignParams, Spec
from .winding import COMBOS

# PCB traces tolerate far higher current density than bundled wire thanks to
# their surface/volume ratio (IPC-2152: ~3 A for a 1 mm 2 oz external trace
# at 10 C rise = 43 A/mm^2). This is a sanity cap only -- the binding
# constraint is the explicit thermal model.
J_RMS_LIMIT = 35.0        # A/mm^2, sinusoidal rms on coil traces
TRACE_W_CHOICES = [0.2, 0.25, 0.3, 0.4, 0.5, 0.7, 1.0, 1.4]
R_IN_FRACTIONS = [0.42, 0.50, 0.58]


@dataclass
class Candidate:
    dp: DesignParams
    score: float
    eta_proxy: float
    quick: analytic.QuickPerf


@dataclass
class OptResult:
    layout: Layout
    model: MotorModel
    op: OpPoint
    dp: DesignParams
    candidates_tried: int
    stage1_table: List[Candidate] = field(default_factory=list)
    rejected_reason: str = ""


def _stage1(spec: Spec) -> List[Candidate]:
    req, env, fab = spec.requirements, spec.envelope, spec.fab
    floor = inner_radius_floor_mm(env, fab)
    cands: List[Candidate] = []
    layer_opts = [n for n in (2, 4, 6, 8) if n <= fab.layers]
    for (q, p) in COMBOS:
        for layers in layer_opts:
            for w in [x for x in TRACE_W_CHOICES if x >= fab.min_trace_mm]:
                dp0 = DesignParams(poles=p, coils=q, layers=layers,
                                   trace_w_mm=w,
                                   space_mm=max(fab.min_space_mm, 0.15),
                                   r_coil_in_mm=0, r_coil_out_mm=1)
                budget = outer_band_budget_mm(dp0, fab)
                r_co = env.stator_od_mm / 2 - budget
                if r_co < floor + 6:
                    continue
                for f_in in R_IN_FRACTIONS:
                    r_ci = max(f_in * r_co, floor)
                    if r_co - r_ci < 4 * (w + dp0.space_mm):
                        continue
                    dp_base = copy.deepcopy(dp0)
                    dp_base.r_coil_in_mm = round(r_ci, 2)
                    dp_base.r_coil_out_mm = round(r_co, 2)
                    gap = gap_field(spec.magnets, env, fab, p,
                                    r_ci - 1.0, r_co + 1.0)
                    n_max = analytic.turns_fit_estimate(dp_base, fab)
                    if n_max < 2:
                        continue
                    from .winding import valid_parallel_counts
                    tried = set()
                    found = False
                    # prefer max turns & few paths (best efficiency, least
                    # complexity); descend until the voltage window fits
                    for n_par in valid_parallel_counts(q, p):
                        for frac in (1.0, 0.7, 0.5, 0.35, 0.25):
                            n = max(2, int(round(frac * n_max)))
                            if (n, n_par) in tried:
                                continue
                            tried.add((n, n_par))
                            dp = copy.deepcopy(dp_base)
                            dp.turns_per_layer = n
                            dp.parallel_paths = n_par
                            qp = analytic.quick_perf(dp, gap, fab,
                                                     req.torque_nm,
                                                     req.speed_rpm, req.vdc)
                            if qp.feasible_v:
                                found = True
                                break
                        if found:
                            break
                    if not found:
                        continue
                    if qp.n_turns < 2 or not qp.feasible_v:
                        continue
                    if qp.j_rms > J_RMS_LIMIT:
                        continue
                    if req.i_max_a and qp.i_pk > req.i_max_a:
                        continue
                    # quick thermal sanity (coil band only, both sides)
                    area = 2 * math.pi * ((r_co * 1e-3) ** 2 -
                                          (r_ci * 1e-3) ** 2)
                    dt = qp.p_cu / max(req.cooling_w_m2k * area, 1e-9)
                    if req.ambient_c + dt > req.max_temp_c + 15:
                        continue
                    p_out = req.torque_nm * req.speed_rpm * 2 * math.pi / 60
                    eta_proxy = p_out / (p_out + qp.p_cu)
                    score = (eta_proxy
                             - 0.010 * (layers / 2 - 1)          # cost: layers
                             - 0.004 * (q / 3)                   # cost: coils
                             - 0.02 * (dt / 40))                 # thermal margin
                    cands.append(Candidate(dp=dp, score=score,
                                           eta_proxy=eta_proxy, quick=qp))
    cands.sort(key=lambda c: -c.score)
    return cands


def optimize(spec: Spec, top_k: int = 4, verbose: bool = False
             ) -> OptResult:
    from .drc import run_drc
    req, env, fab = spec.requirements, spec.envelope, spec.fab
    cands = _stage1(spec)
    if not cands:
        raise RuntimeError(
            "no feasible design found in stage-1 search; relax the spec "
            "(more diameter/layers/voltage or less torque)")
    errors = []
    best: Optional[Tuple[float, OptResult]] = None
    for cand in cands[:top_k]:
        s2 = copy.deepcopy(spec)
        s2.design = cand.dp
        try:
            layout = build_layout(s2)
            gap = gap_field(s2.magnets, env, fab, cand.dp.poles,
                            cand.dp.r_coil_in_mm - 1.0,
                            cand.dp.r_coil_out_mm + 1.0)
            model = MotorModel(spec=s2, layout=layout, gap=gap)
            op = model.solve_op_point(req.torque_nm, req.speed_rpm)
            viol = run_drc(layout, s2.design.space_mm, fab.edge_clearance_mm)
            if viol:
                errors.append(f"{cand.dp.coils}c/{cand.dp.poles}p: "
                              f"{len(viol)} DRC violations")
                continue
            if not op.feasible:
                errors.append(f"{cand.dp.coils}c/{cand.dp.poles}p: "
                              f"infeasible op point (V ok={op.voltage_ok}, "
                              f"T ok={op.temp_ok})")
                continue
            if best is None or op.efficiency > best[0]:
                best = (op.efficiency,
                        OptResult(layout=layout, model=model, op=op,
                                  dp=cand.dp, candidates_tried=len(cands),
                                  stage1_table=cands[:12]))
        except Exception as e:  # geometry failures -> try next candidate
            errors.append(f"{cand.dp.coils}c/{cand.dp.poles}p: {e}")
            continue
    if best is None:
        raise RuntimeError("stage-2 verification rejected all candidates: "
                           + "; ".join(errors[:6]))
    res = best[1]
    res.rejected_reason = "; ".join(errors[:6])
    return res


def evaluate_forced(spec: Spec) -> OptResult:
    """Evaluate a user-forced spec.design without searching."""
    from .drc import run_drc
    req, env, fab = spec.requirements, spec.envelope, spec.fab
    layout = build_layout(spec)
    dp = spec.design
    gap = gap_field(spec.magnets, env, fab, dp.poles,
                    dp.r_coil_in_mm - 1.0, dp.r_coil_out_mm + 1.0)
    model = MotorModel(spec=spec, layout=layout, gap=gap)
    op = model.solve_op_point(req.torque_nm, req.speed_rpm)
    return OptResult(layout=layout, model=model, op=op, dp=dp,
                     candidates_tried=1)
