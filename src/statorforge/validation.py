"""Built-in numerical validation of the air-gap field model.

Solves 2-D magnetostatics (vector potential A_z) on the classic linearised
slice of the axial-flux machine at the mean coil radius: the machine is
"unrolled" along the circumference, giving a periodic cartesian domain of
one pole pair. The stack (bottom to top):

    bottom yoke | bottom magnets | gap | board | gap | top magnets | top yoke

Finite differences, 5-point stencil with harmonic face reluctivities,
red-black SOR (vectorised numpy, no external solver). Magnets enter through
their equivalent current (curl M): -div(nu grad A) = (dM_y/dx).

This is an INDEPENDENT numerical check of the 1-D magnetic-circuit +
Fourier model in magnetics.py: it captures inter-pole fringing and finite
yoke permeability that the analytic model ignores. It is 2-D (neglects
radial-edge effects), so treat it as validation, not gospel; a FEMM script
for external 2-D FEA cross-checking can be produced by femm_export.py.

Reference: standard linearisation of axial-flux machines, e.g. Gieras,
Wang & Kamper, "Axial Flux Permanent Magnet Brushless Machines", ch. 3.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List

import numpy as np

from .magnetics import gap_field
from .spec import Envelope, FabLimits, MagnetSpec

MU0 = 4e-7 * math.pi
MU_R_IRON = 1000.0
YOKE_MM = 4.0


@dataclass
class FieldValidation:
    b_plateau_fd: float
    b1_fd: float
    b_plateau_analytic: float
    b1_analytic: float
    dev_plateau_pct: float
    dev_b1_pct: float
    converged: bool
    iterations: int
    grid: str
    profile_x_mm: List[float] = field(default_factory=list)
    profile_b_t: List[float] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "method": "2-D FD magnetostatics, linearised slice at mean "
                      "radius, one pole pair, periodic",
            "b_plateau_fd_t": round(self.b_plateau_fd, 4),
            "b_plateau_analytic_t": round(self.b_plateau_analytic, 4),
            "dev_plateau_pct": round(self.dev_plateau_pct, 2),
            "b1_fd_t": round(self.b1_fd, 4),
            "b1_analytic_t": round(self.b1_analytic, 4),
            "dev_b1_pct": round(self.dev_b1_pct, 2),
            "converged": self.converged,
            "grid": self.grid,
        }


def _sor(nu_cell: np.ndarray, src: np.ndarray, dx: float, dy: float,
         max_iter: int = 30000, tol: float = 1e-7):
    """Red-black SOR for -div(nu grad A) = src, periodic in x, A=0 outside
    top/bottom rows. All arrays (ny, nx), A at cell centres."""
    ny, nx = nu_cell.shape
    a = np.zeros((ny, nx))

    def face_h(n1, n2):  # harmonic mean
        return 2.0 * n1 * n2 / (n1 + n2)

    nu_w = face_h(nu_cell, np.roll(nu_cell, 1, axis=1))
    nu_e = face_h(nu_cell, np.roll(nu_cell, -1, axis=1))
    nu_s = np.empty_like(nu_cell)
    nu_n = np.empty_like(nu_cell)
    nu_s[1:, :] = face_h(nu_cell[1:, :], nu_cell[:-1, :])
    nu_n[:-1, :] = face_h(nu_cell[:-1, :], nu_cell[1:, :])
    nu_s[0, :] = nu_cell[0, :]      # ghost A=0 (Dirichlet)
    nu_n[-1, :] = nu_cell[-1, :]

    aw = nu_w / dx ** 2
    ae = nu_e / dx ** 2
    as_ = nu_s / dy ** 2
    an = nu_n / dy ** 2
    ap = aw + ae + as_ + an
    omega = 2.0 / (1.0 + math.sin(math.pi / max(nx, ny)))
    omega = min(omega, 1.95)

    jj, ii = np.meshgrid(np.arange(ny), np.arange(nx), indexing="ij")
    masks = [((jj + ii) % 2 == c) for c in (0, 1)]

    src_norm = float(np.abs(src).max()) or 1.0
    it = 0
    for it in range(1, max_iter + 1):
        for m in masks:
            a_e = np.roll(a, -1, axis=1)
            a_w = np.roll(a, 1, axis=1)
            a_n = np.zeros_like(a)
            a_s = np.zeros_like(a)
            a_n[:-1, :] = a[1:, :]
            a_s[1:, :] = a[:-1, :]
            gs = (aw * a_w + ae * a_e + as_ * a_s + an * a_n + src) / ap
            a[m] += omega * (gs[m] - a[m])
        if it % 200 == 0:
            a_e = np.roll(a, -1, axis=1)
            a_w = np.roll(a, 1, axis=1)
            a_n = np.zeros_like(a)
            a_s = np.zeros_like(a)
            a_n[:-1, :] = a[1:, :]
            a_s[1:, :] = a[:-1, :]
            res = ap * a - (aw * a_w + ae * a_e + as_ * a_s + an * a_n + src)
            if float(np.abs(res).max()) < tol * src_norm:
                return a, it, True
    return a, it, False


def validate_field(magnets: MagnetSpec, env: Envelope, fab: FabLimits,
                   poles: int, r_mean_mm: float,
                   nx: int = 192, cells_per_mm_y: float = 6.0
                   ) -> FieldValidation:
    pp = poles // 2
    tau_p = math.pi * r_mean_mm / pp          # pole pitch [mm] at r_mean
    width = 2.0 * tau_p                       # one pole pair
    l_m = magnets.thickness_mm
    g = env.air_gap_mm
    t_b = fab.board_thickness_mm

    layers_mm = [YOKE_MM, l_m, g, t_b, g, l_m, YOKE_MM]
    height = sum(layers_mm)
    dy = 1.0 / cells_per_mm_y
    ny = int(round(height / dy))
    dx = width / nx

    y_edges = np.cumsum([0] + layers_mm)
    yc = (np.arange(ny) + 0.5) * dy
    region = np.searchsorted(y_edges, yc, side="right") - 1  # 0..6 per row

    mu = np.full((ny, nx), 1.0)
    mu[region == 0, :] = MU_R_IRON
    mu[region == 6, :] = MU_R_IRON
    mu[region == 1, :] = magnets.mu_r
    mu[region == 5, :] = magnets.mu_r
    nu = 1.0 / (MU0 * mu)

    # magnetisation M_y (A/m): two poles, alternating, centred per pole,
    # covering alpha_p of each pitch; both rotors aid (N faces S).
    br = magnets.br_hot()
    m0 = br / MU0
    xc = (np.arange(nx) + 0.5) * dx
    m_col = np.zeros(nx)
    for k, sign in ((0, 1.0), (1, -1.0)):
        c = (k + 0.5) * tau_p
        half = magnets.pole_coverage * tau_p / 2
        inside = np.abs(((xc - c + width / 2) % width) - width / 2) <= half
        m_col[inside] = sign * m0
    m_y = np.zeros((ny, nx))
    m_y[region == 1, :] = m_col
    m_y[region == 5, :] = m_col          # same sign: fields aid through gap

    # src = dM_y/dx (central, periodic) -- SI: dx in metres
    src = (np.roll(m_y, -1, axis=1) - np.roll(m_y, 1, axis=1)) / (2 * dx * 1e-3)

    a, iters, ok = _sor(nu, src, dx * 1e-3, dy * 1e-3)

    # B_y at board mid-plane:  B_y = -dA/dx
    y_mid = y_edges[3] + t_b / 2
    j_mid = min(int(y_mid / dy), ny - 1)
    row = a[j_mid, :]
    b_y = -(np.roll(row, -1) - np.roll(row, 1)) / (2 * dx * 1e-3)

    # plateau: average |B| over the central 50 % of each magnet arc
    vals = []
    for k in (0, 1):
        c = (k + 0.5) * tau_p
        half = magnets.pole_coverage * tau_p / 4
        sel = np.abs(((xc - c + width / 2) % width) - width / 2) <= half
        vals.append(np.abs(b_y[sel]).mean())
    b_plateau = float(np.mean(vals))
    # fundamental over the pole pair (electrical period)
    b1 = float(2.0 * np.abs(np.fft.rfft(b_y)[1]) / nx)

    gf = gap_field(magnets, env, fab, poles, r_mean_mm - 1, r_mean_mm + 1)
    dev_p = 100.0 * (b_plateau / gf.b_g - 1.0)
    dev_1 = 100.0 * (b1 / gf.b_fundamental() - 1.0)
    return FieldValidation(
        b_plateau_fd=b_plateau, b1_fd=b1,
        b_plateau_analytic=gf.b_g, b1_analytic=gf.b_fundamental(),
        dev_plateau_pct=dev_p, dev_b1_pct=dev_1,
        converged=ok, iterations=iters, grid=f"{nx}x{ny}",
        profile_x_mm=list(np.round(xc, 3)),
        profile_b_t=list(np.round(b_y, 5)))
