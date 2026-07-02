"""KiCad board export: writes a .kicad_pcb (s-expression, KiCad 7/8).

The full stator copper is exported as native tracks/vias/pads on named nets
(A, B, C, N), with the board outline and bore on Edge.Cuts and mounting
holes as NPTH pads -- so the design can be inspected, modified, DRC'd and
re-plotted inside KiCad like any hand-drawn board.

Note KiCad's y-axis points DOWN; geometry is mirrored accordingly.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List

from .geometry import Layout

NET_OF = {"A": 1, "B": 2, "C": 3, "N": 4}


def _layer_name(idx: int, total: int) -> str:
    if idx == 0:
        return "F.Cu"
    if idx == total - 1:
        return "B.Cu"
    return f"In{idx}.Cu"


def _layer_table(total: int) -> str:
    rows = ['    (0 "F.Cu" signal)']
    for i in range(1, total - 1):
        rows.append(f'    ({i} "In{i}.Cu" signal)')
    rows.append('    (31 "B.Cu" signal)')
    rows += ['    (36 "B.SilkS" user "B.Silkscreen")',
             '    (37 "F.SilkS" user "F.Silkscreen")',
             '    (38 "B.Mask" user)', '    (39 "F.Mask" user)',
             '    (44 "Edge.Cuts" user)']
    return "\n".join(rows)


def kicad_pcb(layout: Layout, name: str = "stator") -> str:
    total = layout.layers
    out: List[str] = []
    a = out.append
    a("(kicad_pcb (version 20221018) (generator statorforge)")
    a(f"  (general (thickness "
      f"{layout.meta.get('board_thickness_mm', 1.2)}))")
    a('  (paper "A3")')
    a("  (layers")
    a(_layer_table(total))
    a("  )")
    a('  (net 0 "")')
    for net_name, net_id in sorted(NET_OF.items(), key=lambda kv: kv[1]):
        a(f'  (net {net_id} "{net_name}")')

    def net_id_of(phase) -> int:
        return NET_OF.get(phase, 0)

    # tracks
    for it in layout.items:
        if it.kind != "trace" or len(it.path) < 2:
            continue
        lay_name = _layer_name(it.layer, total)
        net = net_id_of(it.phase)
        for (x1, y1), (x2, y2) in zip(it.path[:-1], it.path[1:]):
            a(f"  (segment (start {x1:.4f} {-y1:.4f}) "
              f"(end {x2:.4f} {-y2:.4f}) (width {it.width:.3f}) "
              f'(layer "{lay_name}") (net {net}))')

    # vias (through-hole; KiCad connects only copper that touches, same as
    # fabrication reality)
    for v in layout.vias:
        net = NET_OF.get(v.nodes[0][0], 0)   # node prefix letter = phase
        a(f"  (via (at {v.x:.4f} {-v.y:.4f}) (size {v.pad:.3f}) "
          f'(drill {v.drill:.3f}) (layers "F.Cu" "B.Cu") (net {net}))')

    # terminal pads as one-pad through-hole footprints
    for i, p in enumerate(layout.pads):
        prefix = p.label if p.label in NET_OF else p.node[3:4]
        net = NET_OF.get(prefix, 0)
        a(f'  (footprint "statorforge:PTH_pad" (layer "F.Cu") '
          f"(at {p.x:.4f} {-p.y:.4f})")
        a(f'    (fp_text reference "J{i+1}" (at 0 -2.5) (layer "F.SilkS") '
          f"(effects (font (size 1 1) (thickness 0.15))))")
        a(f'    (fp_text value "{p.label}" (at 0 2.5) (layer "F.Fab") '
          f"(effects (font (size 1 1) (thickness 0.15))))")
        a(f'    (pad "1" thru_hole circle (at 0 0) '
          f"(size {p.pad:.3f} {p.pad:.3f}) (drill {p.drill:.3f}) "
          f'(layers "*.Cu" "*.Mask") (net {net} "{p.label}"))')
        a("  )")

    # mounting holes (NPTH)
    b = layout.board
    for k, (mx, my, md) in enumerate(b.mount_holes):
        a(f'  (footprint "statorforge:NPTH" (layer "F.Cu") '
          f"(at {mx:.4f} {-my:.4f})")
        a(f'    (fp_text reference "H{k+1}" (at 0 -2.5) (layer "F.SilkS") '
          f"(effects (font (size 1 1) (thickness 0.15))))")
        a(f'    (fp_text value "NPTH" (at 0 2.5) (layer "F.Fab") '
          f"(effects (font (size 1 1) (thickness 0.15))))")
        a(f'    (pad "" np_thru_hole circle (at 0 0) '
          f"(size {md:.3f} {md:.3f}) (drill {md:.3f}) "
          f'(layers "*.Cu" "*.Mask"))')
        a("  )")

    # board outline + bore
    for r in (b.r_out, b.r_bore):
        a(f"  (gr_circle (center 0 0) (end {r:.4f} 0) "
          f'(layer "Edge.Cuts") (stroke (width 0.1) (type solid)) '
          f"(fill none))")
    a(")")
    return "\n".join(out) + "\n"


def write_kicad(layout: Layout, outdir: str, name: str = "stator") -> str:
    path = os.path.join(outdir, f"{name}.kicad_pcb")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(kicad_pcb(layout, name))
    return path
