"""Numeric electromagnetic performance engine.

Everything derives from the REAL generated copper geometry + the analytic
air-gap field model:

* Back-EMF / torque: Lorentz (BLv) integration. Only radial current
  components produce torque with an axial field:
      dlambda/dtheta_m  =  sum_pieces  B(r, theta, theta_r) * r * dr_signed
  Signs come from the current-flow ordering of every path and the field's
  sign under each pole -- winding factor, coil polarity and all harmonics
  emerge naturally instead of being assumed.
* Torque with balanced sinusoidal q-axis currents:
      T(theta_r) = sum_ph  i_ph(theta_r) * dlambda_ph/dtheta_m(theta_r)
  (power balance:  sum e*i = T*omega).
* Resistance from exact trace lengths / widths / copper thickness.
* Trace eddy loss: thin-strip transverse-field approximation
      p_v = sigma * (n*omega_e)^2 * B_n^2 * w^2 / 24   [W/m^3]
  valid for trace width << skin depth (documented limitation).
* Inductance: Mohan current-sheet approximation on an equivalent circular
  spiral (estimate only, +-40 %; PCB stators are air-core and low-L).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .geometry import Layout, PHASES
from .magnetics import GapField
from .spec import Spec

MU0 = 4e-7 * math.pi
RHO_CU_20 = 1.724e-8      # ohm m
ALPHA_CU = 0.00393        # 1/K
VIA_R_OHM = 0.0003


def rho_cu(temp_c: float) -> float:
    return RHO_CU_20 * (1.0 + ALPHA_CU * (temp_c - 20.0))


@dataclass
class Pieces:
    """Vectorised copper discretisation (SI units)."""
    r: np.ndarray          # radius of piece midpoint [m]
    theta: np.ndarray      # angle of midpoint [rad]
    dr: np.ndarray         # signed radial extent along current flow [m]
    length: np.ndarray     # piece length [m]
    width: np.ndarray      # trace width [m]
    phase_idx: np.ndarray  # 0,1,2 for A,B,C ; -1 for non-phase copper
    path_idx: np.ndarray = None   # parallel-path index of coil copper; -1


def _coil_index(node: str) -> int:
    """Coil index from node names like 'A.c7.L2', else -1."""
    if ".c" not in node:
        return -1
    try:
        return int(node.split(".c")[1].split(".")[0])
    except (ValueError, IndexError):
        return -1


def discretize(layout: Layout, ds_mm: float = 0.75) -> Pieces:
    rs, ths, drs, lens, ws, phs, pth = [], [], [], [], [], [], []
    block = layout.design.coils // layout.design.parallel_paths
    for it in layout.items:
        if it.kind != "trace" or len(it.path) < 2:
            continue
        pi = PHASES.index(it.phase) if it.phase in PHASES else -1
        ci = _coil_index(it.node)
        path_id = (ci // block) if ci >= 0 else -1
        pts = np.asarray(it.path, dtype=float)
        seg_v = np.diff(pts, axis=0)
        seg_len = np.hypot(seg_v[:, 0], seg_v[:, 1])
        for k in range(len(seg_len)):
            L = seg_len[k]
            if L < 1e-9:
                continue
            n = max(1, int(math.ceil(L / ds_mm)))
            fr = np.linspace(0, 1, n + 1)
            xs = pts[k, 0] + fr * seg_v[k, 0]
            ys = pts[k, 1] + fr * seg_v[k, 1]
            rr = np.hypot(xs, ys)
            xm = 0.5 * (xs[:-1] + xs[1:])
            ym = 0.5 * (ys[:-1] + ys[1:])
            rs.append(np.hypot(xm, ym) * 1e-3)
            ths.append(np.arctan2(ym, xm))
            drs.append(np.diff(rr) * 1e-3)
            lens.append(np.full(n, L / n * 1e-3))
            ws.append(np.full(n, it.width * 1e-3))
            phs.append(np.full(n, pi, dtype=int))
            pth.append(np.full(n, path_id, dtype=int))
    return Pieces(r=np.concatenate(rs), theta=np.concatenate(ths),
                  dr=np.concatenate(drs), length=np.concatenate(lens),
                  width=np.concatenate(ws), phase_idx=np.concatenate(phs),
                  path_idx=np.concatenate(pth))


# --------------------------------------------------------------------------

@dataclass
class MotorModel:
    spec: Spec
    layout: Layout
    gap: GapField
    pieces: Pieces = None
    n_rotor_steps: int = 180
    _lam: Optional[np.ndarray] = None     # (3, n_steps) dlambda/dtheta_m
    _rotor_angles: Optional[np.ndarray] = None
    fundamentals: List[Tuple[float, float]] = field(default_factory=list)

    def __post_init__(self):
        if self.pieces is None:
            self.pieces = discretize(self.layout)
        self._compute_lambda_prime()

    # -- EMF/torque integrals ------------------------------------------------
    def _compute_lambda_prime(self) -> None:
        pp = self.gap.pole_pairs
        period = 2 * math.pi / pp
        th_r = np.linspace(0.0, period, self.n_rotor_steps, endpoint=False)
        p = self.pieces
        mask = (p.r >= self.gap.r_in_m) & (p.r <= self.gap.r_out_m)
        w_int = p.r * p.dr * mask                       # weight per piece
        lam = np.zeros((3, len(th_r)))
        # theta_e matrix in chunks to bound memory
        for ph in range(3):
            sel = p.phase_idx == ph
            if not sel.any():
                continue
            th_p = p.theta[sel][:, None]
            wp = w_int[sel][:, None]
            acc = np.zeros((sel.sum(), len(th_r)))
            for bn, n in zip(self.gap.harmonics, self.gap.harmonic_orders()):
                acc += bn * np.cos(n * pp * (th_p - th_r[None, :]))
            lam[ph] = (acc * wp).sum(axis=0)
        # n parallel paths: terminal flux linkage = chain total / n
        # (each path sees 1/n of the coils; paths verified EMF-identical)
        lam /= self.layout.design.parallel_paths
        self._lam = lam
        self._rotor_angles = th_r
        # fundamental (amplitude, phase) of each lambda'
        self.fundamentals = []
        for ph in range(3):
            c = 2 * np.mean(lam[ph] * np.cos(pp * th_r))
            s = 2 * np.mean(lam[ph] * np.sin(pp * th_r))
            self.fundamentals.append((math.hypot(c, s), math.atan2(s, c)))

    def path_emf_balance(self) -> float:
        """Max relative deviation of the fundamental EMF between parallel
        paths of the same phase (circulating-current risk indicator)."""
        n_par = self.layout.design.parallel_paths
        if n_par == 1:
            return 0.0
        pp = self.gap.pole_pairs
        th_r = self._rotor_angles
        p = self.pieces
        mask = (p.r >= self.gap.r_in_m) & (p.r <= self.gap.r_out_m)
        w_int = p.r * p.dr * mask
        worst = 0.0
        for ph in range(3):
            amps = []
            for g in range(n_par):
                sel = (p.phase_idx == ph) & (p.path_idx == g)
                if not sel.any():
                    continue
                th_p = p.theta[sel][:, None]
                wp = w_int[sel][:, None]
                acc = np.zeros((int(sel.sum()), len(th_r)))
                for bn, n in zip(self.gap.harmonics,
                                 self.gap.harmonic_orders()):
                    acc += bn * np.cos(n * pp * (th_p - th_r[None, :]))
                lam_g = (acc * wp).sum(axis=0)
                c = 2 * np.mean(lam_g * np.cos(pp * th_r))
                s = 2 * np.mean(lam_g * np.sin(pp * th_r))
                amps.append(math.hypot(c, s))
            if len(amps) > 1:
                worst = max(worst, (max(amps) - min(amps)) / max(amps))
        return worst

    def balance_report(self) -> Tuple[float, float]:
        amps = [f[0] for f in self.fundamentals]
        mag_err = (max(amps) - min(amps)) / max(amps)
        phs = sorted(f[1] % (2 * math.pi) for f in self.fundamentals)
        gaps = [phs[1] - phs[0], phs[2] - phs[1],
                2 * math.pi - phs[2] + phs[0]]
        ang_err = max(abs(g - 2 * math.pi / 3) for g in gaps)
        return mag_err, ang_err

    def kt_sin(self, i_pk: float = 1.0) -> Tuple[float, float]:
        """(mean torque per A_pk with q-axis sinusoidal currents,
        peak-to-peak ripple fraction)."""
        pp = self.gap.pole_pairs
        th_r = self._rotor_angles
        t = np.zeros_like(th_r)
        for ph in range(3):
            amp, phase = self.fundamentals[ph]
            i_ph = i_pk * np.cos(pp * th_r - phase)
            t += i_ph * self._lam[ph]
        t_mean = float(np.mean(t))
        ripple = float((np.max(t) - np.min(t)) / abs(t_mean)) if t_mean else 0.0
        return t_mean / i_pk, ripple

    # per-phase EMF amplitude constant: e_pk = lambda'_1 * omega_mech
    @property
    def lambda1(self) -> float:
        return float(np.mean([f[0] for f in self.fundamentals]))

    def ke_phase_pk(self) -> float:
        """V_pk per (rad/s mech) per phase."""
        return self.lambda1

    # -- resistance / inductance ----------------------------------------------
    def resistance_phase(self, temp_c: float = 25.0) -> float:
        t_cu = self.spec.fab.copper_thickness_m
        rho = rho_cu(temp_c)
        tot = 0.0
        counts = 0
        for ph_i, ph in enumerate(PHASES):
            r_ph = 0.0
            for it in self.layout.items:
                if it.phase == ph and it.kind == "trace":
                    r_ph += (it.length() * 1e-3) * rho / (it.width * 1e-3 * t_cu)
            n_vias = sum(1 for v in self.layout.vias
                         if any(n.startswith(ph) for n in v.nodes))
            r_ph += n_vias * VIA_R_OHM
            tot += r_ph
            counts += 1
        # summed copper = n_par chains in series; terminal R = chain/n_par
        return tot / counts / self.layout.design.parallel_paths ** 2

    def inductance_phase(self) -> float:
        dp = self.layout.design
        n_c = self.layout.turns_per_layer * self.layout.layers
        import math as m
        half_ang = dp.coil_fill * m.pi / dp.coils
        area_out = half_ang * (dp.r_coil_out_mm ** 2 - dp.r_coil_in_mm ** 2)
        d_out = 2 * m.sqrt(area_out / m.pi) * 1e-3
        depth = 2 * self.layout.turns_per_layer * (dp.trace_w_mm + dp.space_mm)
        d_in = max(d_out - 2 * depth * 1e-3, 0.1 * d_out)
        d_avg = 0.5 * (d_out + d_in)
        rho_f = (d_out - d_in) / (d_out + d_in)
        c1, c2, c3, c4 = 1.00, 2.46, 0.00, 0.20
        l_coil = MU0 * n_c ** 2 * d_avg * c1 / 2 * (
            m.log(c2 / max(rho_f, 1e-3)) + c3 * rho_f + c4 * rho_f ** 2)
        n_par = self.layout.design.parallel_paths
        return l_coil * (self.layout.design.coils // 3) / n_par ** 2

    # -- losses ---------------------------------------------------------------
    def eddy_loss(self, speed_rpm: float, temp_c: float = 60.0) -> float:
        p = self.pieces
        omega_m = speed_rpm * 2 * math.pi / 60
        pp = self.gap.pole_pairs
        sigma = 1.0 / rho_cu(temp_c)
        t_cu = self.spec.fab.copper_thickness_m
        mask = (p.r >= self.gap.r_in_m) & (p.r <= self.gap.r_out_m)
        vol = p.width * t_cu * p.length * mask
        total = 0.0
        for bn, n in zip(self.gap.harmonics, self.gap.harmonic_orders()):
            w_e = n * pp * omega_m
            total += float(np.sum(sigma * w_e ** 2 * bn ** 2 *
                                  p.width ** 2 / 24.0 * vol))
        return total

    def copper_loss(self, i_pk: float, temp_c: float) -> float:
        i_rms = i_pk / math.sqrt(2)
        return 3 * i_rms ** 2 * self.resistance_phase(temp_c)

    def board_area_m2(self) -> float:
        b = self.layout.board
        return math.pi * ((b.r_out * 1e-3) ** 2 - (b.r_bore * 1e-3) ** 2)

    # -- operating point -------------------------------------------------------
    def solve_op_point(self, torque_nm: float, speed_rpm: float) -> "OpPoint":
        req = self.spec.requirements
        kt, ripple = self.kt_sin()
        i_pk = torque_nm / kt
        omega_m = speed_rpm * 2 * math.pi / 60
        omega_e = omega_m * self.gap.pole_pairs
        lam = self.lambda1 / self.gap.pole_pairs   # flux linkage amplitude
        l_ph = self.inductance_phase()
        h = req.cooling_w_m2k
        area2 = 2 * self.board_area_m2()

        # iterate board temperature
        t_board = req.ambient_c + 20.0
        for _ in range(12):
            r_ph = self.resistance_phase(t_board)
            p_cu = 3 * (i_pk / math.sqrt(2)) ** 2 * r_ph
            p_eddy = self.eddy_loss(speed_rpm, t_board)
            t_new = req.ambient_c + (p_cu + p_eddy) / (h * area2)
            if abs(t_new - t_board) < 0.1:
                t_board = t_new
                break
            t_board = 0.5 * t_board + 0.5 * t_new

        vq = r_ph * i_pk + omega_e * lam
        vd = -omega_e * l_ph * i_pk
        v_ph_pk = math.hypot(vq, vd)
        v_avail = 0.95 * req.vdc / math.sqrt(3)
        p_out = torque_nm * omega_m
        p_mech = req.mech_loss_frac * p_out
        p_in = p_out + p_cu + p_eddy + p_mech
        # current density on coil traces (per parallel path)
        dp = self.layout.design
        j_rms = (i_pk / dp.parallel_paths / math.sqrt(2)) / (
            dp.trace_w_mm * self.spec.fab.copper_thickness_m * 1e3)  # A/mm2
        return OpPoint(
            torque_nm=torque_nm, speed_rpm=speed_rpm, i_pk=i_pk,
            i_rms=i_pk / math.sqrt(2), kt=kt, ripple=ripple,
            r_phase_ohm=r_ph, l_phase_h=l_ph, v_phase_pk=v_ph_pk,
            v_available_pk=v_avail, voltage_ok=v_ph_pk <= v_avail,
            p_out_w=p_out, p_cu_w=p_cu, p_eddy_w=p_eddy, p_mech_w=p_mech,
            efficiency=p_out / p_in if p_in > 0 else 0.0,
            board_temp_c=t_board,
            temp_ok=t_board <= req.max_temp_c,
            j_rms_a_mm2=j_rms)

    def torque_speed_envelope(self, n_pts: int = 30,
                              rpm_max: Optional[float] = None
                              ) -> List[Tuple[float, float]]:
        req = self.spec.requirements
        kt, _ = self.kt_sin()
        lam = self.lambda1 / self.gap.pole_pairs
        l_ph = self.inductance_phase()
        r_ph = self.resistance_phase(80.0)
        v = 0.95 * req.vdc / math.sqrt(3)
        if rpm_max is None:
            rpm_max = 1.6 * req.speed_rpm
        i_cap = req.i_max_a
        if i_cap is None:
            dp = self.layout.design
            i_cap = 10.0 * math.sqrt(2) * dp.parallel_paths * (
                dp.trace_w_mm * self.spec.fab.copper_thickness_m * 1e3)
        out = []
        for rpm in np.linspace(rpm_max / n_pts, rpm_max, n_pts):
            w_e = rpm * 2 * math.pi / 60 * self.gap.pole_pairs
            a = r_ph ** 2 + (w_e * l_ph) ** 2
            b = 2 * r_ph * w_e * lam
            c = (w_e * lam) ** 2 - v ** 2
            disc = b * b - 4 * a * c
            i_v = max(0.0, (-b + math.sqrt(disc)) / (2 * a)) if disc > 0 else 0.0
            out.append((float(rpm), kt * min(i_v, i_cap)))
        return out


@dataclass
class OpPoint:
    torque_nm: float
    speed_rpm: float
    i_pk: float
    i_rms: float
    kt: float
    ripple: float
    r_phase_ohm: float
    l_phase_h: float
    v_phase_pk: float
    v_available_pk: float
    voltage_ok: bool
    p_out_w: float
    p_cu_w: float
    p_eddy_w: float
    p_mech_w: float
    efficiency: float
    board_temp_c: float
    temp_ok: bool
    j_rms_a_mm2: float

    @property
    def feasible(self) -> bool:
        return self.voltage_ok and self.temp_ok
