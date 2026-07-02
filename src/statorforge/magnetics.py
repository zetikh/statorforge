"""Air-gap field model for a double-rotor axial-flux PM machine.

Magnetic circuit (per pole, ideal, no leakage/fringing):

    yoke -> magnet(l_m) -> gap(g1) -> board(t_b) -> gap(g2) -> magnet(l_m) -> yoke

With both magnets in series aiding across the total non-magnetic gap
g_t = g1 + g2 + t_b (board and copper have mu_r ~ 1), Ampere's law with zero
net MMF and flux continuity gives:

    B_g = B_r * l_mt / (l_mt + mu_r * g_t),   l_mt = 2 * l_m

The circumferential distribution is a square wave of amplitude B_g covering
``pole_coverage`` of each pole pitch; we expand it in odd Fourier harmonics:

    B(theta_e) = sum_n  B_n cos(n theta_e),
    B_n = B_g * (4 / (n pi)) * sin(n pi alpha_p / 2)      (n odd)

The field is taken uniform across the board thickness (thin board) and zero
outside the magnets' radial span. This is a standard first-order sizing model
(see e.g. Gieras, Wang & Kamper, "Axial Flux Permanent Magnet Brushless
Machines"); expect ~10 % deviation from 3-D FEA for sane geometries.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import numpy as np

from .spec import Envelope, FabLimits, MagnetSpec

MU0 = 4e-7 * np.pi


@dataclass
class GapField:
    b_g: float                       # square-wave plateau amplitude [T]
    pole_pairs: int
    r_in_m: float                    # magnet annulus inner radius
    r_out_m: float                   # magnet annulus outer radius
    harmonics: List[float] = field(default_factory=list)  # B_n for n = 1,3,5..
    n_harm_max: int = 13

    def harmonic_orders(self) -> List[int]:
        return list(range(1, self.n_harm_max + 1, 2))

    def b_axial(self, r_m: np.ndarray, theta_mech: np.ndarray,
                rotor_angle: float) -> np.ndarray:
        """Axial flux density at (r, theta) for a rotor position [T]."""
        theta_e = self.pole_pairs * (np.asarray(theta_mech) - rotor_angle)
        b = np.zeros_like(np.asarray(theta_e, dtype=float))
        for bn, n in zip(self.harmonics, self.harmonic_orders()):
            b += bn * np.cos(n * theta_e)
        mask = (np.asarray(r_m) >= self.r_in_m) & (np.asarray(r_m) <= self.r_out_m)
        return b * mask

    def b_fundamental(self) -> float:
        return self.harmonics[0] if self.harmonics else 0.0


def gap_field(magnets: MagnetSpec, env: Envelope, fab: FabLimits,
              poles: int, r_in_mm: float, r_out_mm: float,
              hot: bool = True) -> GapField:
    """Build the gap field model for magnets spanning [r_in_mm, r_out_mm]."""
    magnets.validate()
    br = magnets.br_hot() if hot else magnets.br_t
    l_mt = 2.0 * magnets.thickness_mm * 1e-3
    g_t = (2.0 * env.air_gap_mm + fab.board_thickness_mm) * 1e-3
    b_g = br * l_mt / (l_mt + magnets.mu_r * g_t)

    ap = magnets.pole_coverage
    gf = GapField(b_g=b_g, pole_pairs=poles // 2,
                  r_in_m=r_in_mm * 1e-3, r_out_m=r_out_mm * 1e-3)
    gf.harmonics = [b_g * (4.0 / (n * np.pi)) * np.sin(n * np.pi * ap / 2.0)
                    for n in gf.harmonic_orders()]
    return gf


def magnet_mass_kg(magnets: MagnetSpec, poles: int,
                   r_in_mm: float, r_out_mm: float) -> float:
    """Total NdFeB mass for both rotors (density ~7500 kg/m^3)."""
    area = np.pi * ((r_out_mm * 1e-3) ** 2 - (r_in_mm * 1e-3) ** 2)
    area *= magnets.pole_coverage
    vol = area * magnets.thickness_mm * 1e-3 * 2.0
    return float(vol * 7500.0)
