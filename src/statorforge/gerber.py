"""Gerber (RS-274X with X2 attributes) + Excellon drill writers.

Output set (KiCad-style names, accepted by JLCPCB/PCBWay/etc.):
    <name>-F_Cu.gbr, <name>-In1_Cu.gbr ... <name>-B_Cu.gbr
    <name>-Edge_Cuts.gbr   (outer circle + bore cutout)
    <name>-F_Mask.gbr, <name>-B_Mask.gbr   (openings at terminal pads)
    <name>-F_Silkscreen.gbr
    <name>-PTH.drl, <name>-NPTH.drl

All geometry is emitted as stroked polylines (round apertures) and flashed
circles -- no G75 arcs, maximum fab compatibility. Coordinates: mm, 4.6.
"""
from __future__ import annotations

import math
import os
import zipfile
from typing import Dict, List, Sequence, Tuple

from .geometry import Layout, arc_points

_SCALE = 1_000_000  # 4.6 mm format


def _fmt(v: float) -> str:
    return str(int(round(v * _SCALE)))


def _xy(x: float, y: float) -> str:
    return f"X{_fmt(x)}Y{_fmt(y)}"


class _GerberFile:
    def __init__(self, function: str, polarity: str = "Positive"):
        self.head: List[str] = [
            "%TF.GenerationSoftware,zetikh,statorforge,0.2.0*%",
            f"%TF.FileFunction,{function}*%",
            f"%TF.FilePolarity,{polarity}*%",
            "%FSLAX46Y46*%",
            "%MOMM*%",
        ]
        self.apertures: Dict[float, int] = {}
        self.body: List[str] = ["G01*", "%LPD*%"]
        self._next_d = 10

    def _aperture(self, dia: float) -> int:
        key = round(dia, 4)
        if key not in self.apertures:
            self.apertures[key] = self._next_d
            self._next_d += 1
        return self.apertures[key]

    def polyline(self, pts: Sequence[Tuple[float, float]], width: float):
        if len(pts) < 2:
            return
        d = self._aperture(width)
        self.body.append(f"D{d}*")
        self.body.append(_xy(*pts[0]) + "D02*")
        for p in pts[1:]:
            self.body.append(_xy(*p) + "D01*")

    def flash(self, x: float, y: float, dia: float):
        d = self._aperture(dia)
        self.body.append(f"D{d}*")
        self.body.append(_xy(x, y) + "D03*")

    def dump(self) -> str:
        ap_lines = [f"%ADD{d}C,{key:.6f}*%"
                    for key, d in sorted(self.apertures.items(),
                                         key=lambda kv: kv[1])]
        return "\n".join(self.head + ap_lines + self.body + ["M02*"]) + "\n"


# --------------------------------------------------------------------------

def _copper_function(layer: int, total: int) -> str:
    if layer == 0:
        return "Copper,L1,Top"
    if layer == total - 1:
        return f"Copper,L{total},Bot"
    return f"Copper,L{layer+1},Inr"


def _copper_filename(name: str, layer: int, total: int) -> str:
    if layer == 0:
        return f"{name}-F_Cu.gbr"
    if layer == total - 1:
        return f"{name}-B_Cu.gbr"
    return f"{name}-In{layer}_Cu.gbr"


# minimal stroke font (unit box 0..1 x, 0..1.4 y)
_FONT: Dict[str, List[List[Tuple[float, float]]]] = {
    "A": [[(0, 0), (0, 1.0), (0.5, 1.4), (1, 1.0), (1, 0)],
          [(0, 0.6), (1, 0.6)]],
    "B": [[(0, 0), (0, 1.4), (0.8, 1.4), (1, 1.2), (1, 0.9), (0.8, 0.7),
           (0, 0.7)], [(0.8, 0.7), (1, 0.5), (1, 0.2), (0.8, 0), (0, 0)]],
    "C": [[(1, 0.2), (0.8, 0), (0.2, 0), (0, 0.2), (0, 1.2), (0.2, 1.4),
           (0.8, 1.4), (1, 1.2)]],
    "E": [[(1, 0), (0, 0), (0, 1.4), (1, 1.4)], [(0, 0.7), (0.7, 0.7)]],
    "F": [[(0, 0), (0, 1.4), (1, 1.4)], [(0, 0.7), (0.7, 0.7)]],
    "G": [[(1, 1.2), (0.8, 1.4), (0.2, 1.4), (0, 1.2), (0, 0.2), (0.2, 0),
           (0.8, 0), (1, 0.2), (1, 0.6), (0.6, 0.6)]],
    "N": [[(0, 0), (0, 1.4), (1, 0), (1, 1.4)]],
    "O": [[(0, 0.2), (0, 1.2), (0.2, 1.4), (0.8, 1.4), (1, 1.2), (1, 0.2),
           (0.8, 0), (0.2, 0), (0, 0.2)]],
    "R": [[(0, 0), (0, 1.4), (0.8, 1.4), (1, 1.2), (1, 0.9), (0.8, 0.7),
           (0, 0.7)], [(0.5, 0.7), (1, 0)]],
    "S": [[(1, 1.2), (0.8, 1.4), (0.2, 1.4), (0, 1.2), (0, 0.9), (0.2, 0.7),
           (0.8, 0.7), (1, 0.5), (1, 0.2), (0.8, 0), (0.2, 0), (0, 0.2)]],
    "T": [[(0.5, 0), (0.5, 1.4)], [(0, 1.4), (1, 1.4)]],
    "V": [[(0, 1.4), (0.5, 0), (1, 1.4)]],
    "0": [[(0, 0.2), (0, 1.2), (0.2, 1.4), (0.8, 1.4), (1, 1.2), (1, 0.2),
           (0.8, 0), (0.2, 0), (0, 0.2)]],
    "1": [[(0.3, 1.1), (0.5, 1.4), (0.5, 0)], [(0.2, 0), (0.8, 0)]],
    ".": [[(0.5, 0.0), (0.5, 0.08)]],
    "-": [[(0.2, 0.7), (0.8, 0.7)]],
    " ": [],
}


def text_strokes(s: str, x: float, y: float, size: float, rot_deg: float = 0.0
                 ) -> List[List[Tuple[float, float]]]:
    """Stroke polylines for a text string; size = capital height (mm)."""
    out = []
    scale = size / 1.4
    adv = 1.25 * scale * 1.4 / 1.4 * 1.0 + 0.35 * size
    c, sn = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))
    for i, ch in enumerate(s.upper()):
        for stroke in _FONT.get(ch, []):
            pts = []
            for (px, py) in stroke:
                lx = px * scale * 1.0 + i * (scale + 0.3 * size)
                ly = py * scale
                pts.append((x + lx * c - ly * sn, y + lx * sn + ly * c))
            out.append(pts)
    return out


# --------------------------------------------------------------------------

def write_gerbers(layout: Layout, outdir: str, name: str = "stator"
                  ) -> List[str]:
    os.makedirs(outdir, exist_ok=True)
    total = layout.layers
    files: List[str] = []

    # copper layers
    for layer in range(total):
        g = _GerberFile(_copper_function(layer, total))
        for it in layout.items_on_layer(layer):
            if it.kind == "trace":
                g.polyline(it.path, it.width)
            else:
                g.flash(it.path[0][0], it.path[0][1], it.width)
        for v in layout.vias:
            if layer in v.layers:
                g.flash(v.x, v.y, v.pad)
        for p in layout.pads:
            g.flash(p.x, p.y, p.pad)
        fn = _copper_filename(name, layer, total)
        _write(os.path.join(outdir, fn), g.dump())
        files.append(fn)

    # board outline (+ bore cutout)
    g = _GerberFile("Profile,NP")
    b = layout.board
    g.polyline(arc_points(b.r_out, 0, 2 * math.pi, 1.0), 0.10)
    g.polyline(arc_points(b.r_bore, 0, 2 * math.pi, 2.0), 0.10)
    _write(os.path.join(outdir, f"{name}-Edge_Cuts.gbr"), g.dump())
    files.append(f"{name}-Edge_Cuts.gbr")

    # solder mask openings (terminal pads only; vias stay tented)
    for side, fn_side in (("Top", "F_Mask"), ("Bot", "B_Mask")):
        g = _GerberFile(f"Soldermask,{side}", polarity="Negative")
        for p in layout.pads:
            g.flash(p.x, p.y, p.pad + 0.1)
        _write(os.path.join(outdir, f"{name}-{fn_side}.gbr"), g.dump())
        files.append(f"{name}-{fn_side}.gbr")

    # silkscreen: pad labels + title
    g = _GerberFile("Legend,Top")
    for p in layout.pads:
        r = math.hypot(p.x, p.y) + p.pad / 2 + 1.2
        a = math.atan2(p.y, p.x)
        for stroke in text_strokes(p.label, r * math.cos(a) - 0.6,
                                   r * math.sin(a) - 0.7, 1.4):
            g.polyline(stroke, 0.15)
    title = f"STATORFORGE {layout.design.poles}P{layout.design.coils}C"
    for stroke in text_strokes(title, -len(title) * 0.75,
                               -layout.board.r_bore - 4.2, 1.2):
        g.polyline(stroke, 0.15)
    _write(os.path.join(outdir, f"{name}-F_Silkscreen.gbr"), g.dump())
    files.append(f"{name}-F_Silkscreen.gbr")

    # drills
    pth: Dict[float, List[Tuple[float, float]]] = {}
    for v in layout.vias:
        pth.setdefault(round(v.drill, 3), []).append((v.x, v.y))
    for p in layout.pads:
        pth.setdefault(round(p.drill, 3), []).append((p.x, p.y))
    npth: Dict[float, List[Tuple[float, float]]] = {}
    for (mx, my, md) in layout.board.mount_holes:
        npth.setdefault(round(md, 3), []).append((mx, my))
    for holes, fn, plated in ((pth, f"{name}-PTH.drl", True),
                              (npth, f"{name}-NPTH.drl", False)):
        _write(os.path.join(outdir, fn), _excellon(holes, plated))
        files.append(fn)
    return files


def _excellon(holes: Dict[float, List[Tuple[float, float]]], plated: bool
              ) -> str:
    lines = ["M48", "; statorforge 0.2.0", "METRIC,TZ"]
    tools = sorted(holes.keys())
    for i, dia in enumerate(tools, start=1):
        lines.append(f"T{i}C{dia:.3f}")
    lines += ["%", "G90", "G05"]
    for i, dia in enumerate(tools, start=1):
        lines.append(f"T{i}")
        for (x, y) in holes[dia]:
            lines.append(f"X{x:.3f}Y{y:.3f}")
    lines.append("M30")
    return "\n".join(lines) + "\n"


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def write_gerber_zip(layout: Layout, outdir: str, name: str = "stator"
                     ) -> str:
    gdir = os.path.join(outdir, "gerbers")
    files = write_gerbers(layout, gdir, name)
    zpath = os.path.join(outdir, f"{name}-gerbers.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in files:
            z.write(os.path.join(gdir, fn), fn)
    return zpath
