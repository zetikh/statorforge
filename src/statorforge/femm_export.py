"""FEMM (Finite Element Method Magnetics, femm.info) script export.

Generates a Lua script that rebuilds the linearised machine slice in FEMM
4.2 and samples the air-gap flux density along the board mid-plane, writing
results next to the script. This provides an external, independently
implemented FEA cross-check of both the analytic model (magnetics.py) and
the built-in FD solver (validation.py).

Usage (Windows, FEMM installed):
    femm.exe  ->  Open Lua script  ->  <name>_femm.lua
    results appear in <name>_femm_result.txt as:  x_mm  By_T

The model spans two pole pairs with A=0 outer boundaries; only the central
pole pair should be compared (edge pairs see boundary effects).
"""
from __future__ import annotations

import math
import os

from .spec import Envelope, FabLimits, MagnetSpec

MU0 = 4e-7 * math.pi
YOKE_MM = 4.0
MU_R_IRON = 1000.0


def femm_lua(magnets: MagnetSpec, env: Envelope, fab: FabLimits,
             poles: int, r_mean_mm: float) -> str:
    pp = poles // 2
    tau = math.pi * r_mean_mm / pp
    n_pole = 4                                # two pole pairs
    w = n_pole * tau
    l_m = magnets.thickness_mm
    g = env.air_gap_mm
    tb = fab.board_thickness_mm
    hc = magnets.br_hot() / (MU0 * magnets.mu_r)

    ys = [0, YOKE_MM, YOKE_MM + l_m, YOKE_MM + l_m + g,
          YOKE_MM + l_m + g + tb, YOKE_MM + l_m + g + tb + g,
          YOKE_MM + l_m + g + tb + g + l_m,
          YOKE_MM + l_m + g + tb + g + l_m + YOKE_MM]
    y_board_mid = (ys[3] + ys[4]) / 2

    L = []
    A = L.append
    A("-- StatorForge FEMM validation script (auto-generated)")
    A("newdocument(0)")
    A(f'mi_probdef(0, "millimeters", "planar", 1e-8, {r_mean_mm * 2 * math.pi / poles * poles:.3f}, 30)')
    A(f'mi_addmaterial("AirSF", 1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0)')
    A(f'mi_addmaterial("IronSF", {MU_R_IRON}, {MU_R_IRON}, 0, 0, 0, 0, 0, 1, 0, 0, 0)')
    A(f'mi_addmaterial("NdFeBSF", {magnets.mu_r}, {magnets.mu_r}, '
      f'{hc:.1f}, 0, 0.667, 0, 0, 1, 0, 0, 0)')

    def rect(x1, y1, x2, y2):
        A(f"mi_drawrectangle({x1:.4f}, {y1:.4f}, {x2:.4f}, {y2:.4f})")

    def label(x, y, mat, magdir=0):
        A(f"mi_addblocklabel({x:.4f}, {y:.4f})")
        A(f"mi_selectlabel({x:.4f}, {y:.4f})")
        A(f'mi_setblockprop("{mat}", 1, 0, "<None>", {magdir}, 0, 0)')
        A("mi_clearselected()")

    # outer boundary + air fill
    rect(0, 0, w, ys[7])
    label(w * 0.02, ys[3] + g / 2, "AirSF")
    # yokes
    rect(0, ys[0], w, ys[1])
    label(w / 2, (ys[0] + ys[1]) / 2, "IronSF")
    rect(0, ys[6], w, ys[7])
    label(w / 2, (ys[6] + ys[7]) / 2, "IronSF")
    # magnets, both rotors, alternating polarity, aiding across the gap
    half = magnets.pole_coverage * tau / 2
    for k in range(n_pole):
        c = (k + 0.5) * tau
        magdir = 90 if k % 2 == 0 else -90
        rect(c - half, ys[1], c + half, ys[2])
        label(c, (ys[1] + ys[2]) / 2, "NdFeBSF", magdir)
        rect(c - half, ys[5], c + half, ys[6])
        label(c, (ys[5] + ys[6]) / 2, "NdFeBSF", magdir)

    A('mi_saveas("statorforge_check.fem")')
    A("mi_analyze()")
    A("mi_loadsolution()")
    A('handle = openfile("statorforge_femm_result.txt", "w")')
    A(f"tau = {tau:.6f}")
    # sample the CENTRAL pole pair: x in [tau, 3 tau]
    A("for i = 0, 200 do")
    A(f"  x = {tau:.6f} + 2*{tau:.6f}*i/200")
    A(f"  bx, by = mo_getb(x, {y_board_mid:.4f})")
    A('  write(handle, x - ' + f"{tau:.6f}" + ', "\\t", by, "\\n")')
    A("end")
    A("closefile(handle)")
    A('messagebox("StatorForge FEMM check done -> statorforge_femm_result.txt")')
    return "\n".join(L) + "\n"


def write_femm_script(magnets: MagnetSpec, env: Envelope, fab: FabLimits,
                      poles: int, r_mean_mm: float, outdir: str,
                      name: str = "stator") -> str:
    path = os.path.join(outdir, f"{name}_femm.lua")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(femm_lua(magnets, env, fab, poles, r_mean_mm))
    return path
