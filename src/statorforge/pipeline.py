"""End-to-end pipeline: spec -> verified design -> all output files."""
from __future__ import annotations

import os
from dataclasses import asdict
from typing import Optional

import yaml

from .datasheet import write_datasheet
from .drc import check_connectivity, run_drc
from .gerber import write_gerber_zip
from .optimize import OptResult, evaluate_forced, optimize
from .spec import Spec
from .svg_out import save_svg


def run_design(spec: Spec, outdir: str, verbose: bool = True) -> dict:
    os.makedirs(outdir, exist_ok=True)
    spec.validate()
    if spec.design is not None:
        res = evaluate_forced(spec)
    else:
        res = optimize(spec)

    # hard verification gate
    violations = run_drc(res.layout, res.dp.space_mm,
                         spec.fab.edge_clearance_mm)
    ok, msg = check_connectivity(res.layout)
    if not ok:
        raise RuntimeError(f"connectivity check failed: {msg}")
    drc_path = os.path.join(outdir, "drc_report.txt")
    with open(drc_path, "w", encoding="utf-8") as f:
        if violations:
            f.write("\n".join(str(v) for v in violations) + "\n")
        else:
            f.write("DRC clean: 0 violations\n")
        f.write(f"connectivity: {msg}\n")
    if violations:
        raise RuntimeError(f"{len(violations)} DRC violations "
                           f"(see {drc_path}); design NOT exported")

    # exports
    zpath = write_gerber_zip(res.layout, outdir, spec.name)
    save_svg(res.layout, os.path.join(outdir, "preview.svg"),
             magnet_r_in=res.dp.r_coil_in_mm - 1.0,
             magnet_r_out=res.dp.r_coil_out_mm + 1.0,
             title=f"{spec.name}  {res.dp.poles}p/{res.dp.coils}c "
                   f"{res.dp.layers}L")
    summary = write_datasheet(spec, res, outdir)
    with open(os.path.join(outdir, "spec_used.yaml"), "w",
              encoding="utf-8") as f:
        d = spec.to_dict()
        d["design"] = asdict(res.dp)
        yaml.safe_dump(d, f, sort_keys=False)

    summary["files"] = {
        "gerber_zip": zpath,
        "preview_svg": os.path.join(outdir, "preview.svg"),
        "datasheet_md": os.path.join(outdir, "datasheet.md"),
        "design_json": os.path.join(outdir, "design.json"),
        "drc_report": drc_path,
    }
    if verbose:
        op = res.op
        print(f"design: {res.dp.poles}p/{res.dp.coils}c {res.dp.layers}L, "
              f"{res.layout.turns_per_layer} turns/layer, "
              f"trace {res.dp.trace_w_mm} mm")
        print(f"Kt={op.kt:.4f} Nm/Apk  R={op.r_phase_ohm:.3f} ohm  "
              f"eta={op.efficiency*100:.1f}%  T_board={op.board_temp_c:.0f} C")
        print(f"outputs -> {outdir}")
    return summary
