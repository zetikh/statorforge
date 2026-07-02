"""Performance datasheet generation: JSON + Markdown + plots."""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict
from typing import Optional

from .analytic import kt_analytic
from .magnetics import magnet_mass_kg
from .optimize import OptResult
from .spec import Spec


def _plots(res: OptResult, outdir: str) -> list:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    files = []
    env = res.model.torque_speed_envelope()
    rpm = [e[0] for e in env]
    tq = [e[1] for e in env]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(rpm, tq, lw=2)
    req = res.model.spec.requirements
    ax.plot([req.speed_rpm], [req.torque_nm], "r*", ms=14,
            label="rated point")
    ax.set_xlabel("speed [rpm]")
    ax.set_ylabel("max continuous-ish torque [Nm]")
    ax.set_title("Torque-speed envelope (voltage & current limited)")
    ax.grid(alpha=0.3)
    ax.legend()
    p1 = os.path.join(outdir, "torque_speed.png")
    fig.tight_layout()
    fig.savefig(p1, dpi=130)
    plt.close(fig)
    files.append(p1)

    # efficiency vs torque at rated speed
    tqs, etas = [], []
    for frac in [0.2, 0.35, 0.5, 0.65, 0.8, 1.0, 1.2, 1.4]:
        op = res.model.solve_op_point(req.torque_nm * frac, req.speed_rpm)
        tqs.append(req.torque_nm * frac)
        etas.append(op.efficiency * 100)
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(tqs, etas, "o-", lw=2)
    ax.axvline(req.torque_nm, color="r", ls="--", alpha=0.5)
    ax.set_xlabel("torque [Nm]")
    ax.set_ylabel("efficiency [%]")
    ax.set_title(f"Efficiency vs load @ {req.speed_rpm:.0f} rpm")
    ax.grid(alpha=0.3)
    p2 = os.path.join(outdir, "efficiency.png")
    fig.tight_layout()
    fig.savefig(p2, dpi=130)
    plt.close(fig)
    files.append(p2)
    return files


def summary_dict(spec: Spec, res: OptResult) -> dict:
    op, lay, model = res.op, res.layout, res.model
    dp = res.dp
    pp = dp.poles // 2
    omega_krpm = 1000 * 2 * math.pi / 60
    e_ph_pk_krpm = model.lambda1 * omega_krpm
    kt_ana = kt_analytic(dp, model.gap, lay.turns_per_layer)
    mag_err, ang_err = model.balance_report()
    return {
        "name": spec.name,
        "topology": "axial-flux, double-rotor PM, coreless PCB stator",
        "design": {
            "poles": dp.poles, "coils": dp.coils, "layers": dp.layers,
            "turns_per_layer": lay.turns_per_layer,
            "turns_per_coil": lay.turns_per_layer * dp.layers,
            "turns_per_phase": lay.turns_per_layer * dp.layers * dp.coils // 3,
            "winding_factor": round(lay.plan.winding_factor, 4),
            "trace_mm": dp.trace_w_mm, "space_mm": dp.space_mm,
            "copper_oz": spec.fab.copper_oz,
            "r_coil_in_mm": dp.r_coil_in_mm,
            "r_coil_out_mm": dp.r_coil_out_mm,
            "board_od_mm": round(2 * lay.board.r_out, 1),
            "bore_mm": round(2 * lay.board.r_bore, 1),
            "board_thickness_mm": spec.fab.board_thickness_mm,
            "parallel_paths": dp.parallel_paths,
            "connection": f"wye (star), {dp.parallel_paths} parallel "
                          f"path(s) per phase",
        },
        "field": {
            "b_gap_plateau_t": round(model.gap.b_g, 4),
            "b1_fundamental_t": round(model.gap.b_fundamental(), 4),
            "magnet": f"{spec.magnets.thickness_mm} mm NdFeB "
                      f"(Br={spec.magnets.br_t} T), "
                      f"{spec.magnets.pole_coverage*100:.0f}% coverage, "
                      f"double rotor with back iron",
            "air_gap_mm_per_side": spec.envelope.air_gap_mm,
        },
        "performance": {
            "kt_nm_per_apk": round(op.kt, 5),
            "kt_analytic_crosscheck": round(kt_ana, 5),
            "kt_num_vs_analytic_pct": round(100 * (op.kt / kt_ana - 1), 1)
            if kt_ana else None,
            "ke_phase_pk_v_per_krpm": round(e_ph_pk_krpm, 3),
            "ke_ll_rms_v_per_krpm": round(e_ph_pk_krpm * math.sqrt(3 / 2), 3),
            "r_phase_ohm_25c": round(model.resistance_phase(25.0), 4),
            "l_phase_uh_est": round(op.l_phase_h * 1e6, 1),
            "torque_ripple_pct": round(op.ripple * 100, 2),
            "emf_balance_mag_err_pct": round(mag_err * 100, 3),
            "emf_balance_ang_err_deg": round(math.degrees(ang_err), 3),
        },
        "rated_point": {k: (round(v, 8) if isinstance(v, float) else v)
                        for k, v in asdict(op).items()},
        "mass_estimate_kg": {
            "magnets": round(magnet_mass_kg(
                spec.magnets, dp.poles, dp.r_coil_in_mm - 1,
                dp.r_coil_out_mm + 1), 3),
        },
        "model_notes": [
            "Analytical 1-D air-gap field model (square wave + Fourier); "
            "expect ~10-15% deviation vs 3-D FEA / measurement.",
            "Torque/EMF integrated over the real generated copper geometry.",
            "Inductance is a Mohan current-sheet estimate (+-40%).",
            "Trace eddy loss uses the thin-strip approximation, valid for "
            "trace width << skin depth.",
            "Verify a prototype before production. Not affiliated with ECM.",
        ],
    }


def write_datasheet(spec: Spec, res: OptResult, outdir: str,
                    with_plots: bool = True,
                    validation: Optional[dict] = None) -> dict:
    os.makedirs(outdir, exist_ok=True)
    d = summary_dict(spec, res)
    if validation:
        d["field_validation"] = validation
    with open(os.path.join(outdir, "design.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    if with_plots:
        try:
            _plots(res, outdir)
        except Exception as e:
            d["plot_error"] = str(e)

    op = res.op
    md = [f"# {spec.name} — PCB stator design datasheet",
          "",
          f"*Generated by StatorForge 0.1.0 — {d['topology']}*",
          "",
          "## Requirements",
          "",
          f"| Torque | Speed | DC bus | Ambient |",
          f"|---|---|---|---|",
          f"| {spec.requirements.torque_nm} Nm | "
          f"{spec.requirements.speed_rpm} rpm | {spec.requirements.vdc} V | "
          f"{spec.requirements.ambient_c} °C |",
          "",
          "## Design",
          "",
          "| Poles | Coils | Layers | Turns/coil | kw | Trace/space | "
          "Board OD | Copper |",
          "|---|---|---|---|---|---|---|---|",
          f"| {d['design']['poles']} | {d['design']['coils']} | "
          f"{d['design']['layers']} | {d['design']['turns_per_coil']} | "
          f"{d['design']['winding_factor']} | "
          f"{d['design']['trace_mm']}/{d['design']['space_mm']} mm | "
          f"{d['design']['board_od_mm']} mm | "
          f"{d['design']['copper_oz']} oz |",
          "",
          "## Predicted performance",
          "",
          f"| Kt | Ke (LL rms) | R_ph 25°C | L_ph est | Ripple |",
          f"|---|---|---|---|---|",
          f"| {d['performance']['kt_nm_per_apk']} Nm/A_pk | "
          f"{d['performance']['ke_ll_rms_v_per_krpm']} V/krpm | "
          f"{d['performance']['r_phase_ohm_25c']} Ω | "
          f"{d['performance']['l_phase_uh_est']} µH | "
          f"{d['performance']['torque_ripple_pct']} % |",
          "",
          "## Rated operating point",
          "",
          f"| I (pk) | V_ph needed/avail (pk) | η | P_cu | P_eddy | "
          f"Board temp | J |",
          f"|---|---|---|---|---|---|---|",
          f"| {op.i_pk:.2f} A | {op.v_phase_pk:.2f}/"
          f"{op.v_available_pk:.2f} V | {op.efficiency*100:.1f} % | "
          f"{op.p_cu_w:.1f} W | {op.p_eddy_w:.2f} W | "
          f"{op.board_temp_c:.0f} °C | {op.j_rms_a_mm2:.1f} A/mm² |",
          "",
          f"Numeric-vs-analytic Kt cross-check: "
          f"{d['performance']['kt_num_vs_analytic_pct']} % deviation.",
          ""]
    if validation:
        md += ["## Independent field validation (built-in 2-D FD solver)",
               "",
               "| | FD solver | Analytic model | Deviation |",
               "|---|---|---|---|",
               f"| Gap plateau B_g | {validation['b_plateau_fd_t']} T | "
               f"{validation['b_plateau_analytic_t']} T | "
               f"{validation['dev_plateau_pct']} % |",
               f"| Fundamental B1 | {validation['b1_fd_t']} T | "
               f"{validation['b1_analytic_t']} T | "
               f"{validation['dev_b1_pct']} % |",
               "",
               f"Grid {validation['grid']}, converged: "
               f"{validation['converged']}. A FEMM script for external FEA "
               f"cross-checking is included in the output folder.",
               ""]
    md += ["",
          "![torque speed](torque_speed.png)",
          "![efficiency](efficiency.png)",
          "",
          "## Rotor / magnet BOM (per rotor disc, ×2)",
          "",
          f"- {d['design']['poles']} wedge magnets, alternating polarity, "
          f"{spec.magnets.thickness_mm} mm thick, spanning "
          f"r = {d['design']['r_coil_in_mm']-1:.1f}…"
          f"{d['design']['r_coil_out_mm']+1:.1f} mm, "
          f"{360/d['design']['poles']*spec.magnets.pole_coverage:.1f}° arc "
          f"each (grade ≥ N42)",
          f"- steel back iron disc ≥ {spec.magnets.thickness_mm*0.8:.1f} mm "
          f"thick",
          f"- total magnet mass ≈ {d['mass_estimate_kg']['magnets']} kg",
          "",
          "## Model limitations",
          ""]
    md += [f"- {n}" for n in d["model_notes"]]
    with open(os.path.join(outdir, "datasheet.md"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    return d
