"""SVG preview of the stator layout (all copper layers + rotor ghost)."""
from __future__ import annotations

import math
from typing import List, Optional

from .geometry import Layout, arc_points

LAYER_COLORS = ["#c87137", "#2e7d32", "#1565c0", "#8e24aa",
                "#ef6c00", "#00838f", "#6d4c41", "#c62828"]


def _path_d(pts) -> str:
    d = f"M {pts[0][0]:.3f} {-pts[0][1]:.3f} "
    d += " ".join(f"L {x:.3f} {-y:.3f}" for x, y in pts[1:])
    return d


def render_svg(layout: Layout, magnet_r_in: Optional[float] = None,
               magnet_r_out: Optional[float] = None,
               title: str = "") -> str:
    b = layout.board
    r = b.r_out * 1.12
    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{-r:.1f} {-r:.1f} {2*r:.1f} {2*r:.1f}" '
        f'width="900" height="900">',
        f'<rect x="{-r:.1f}" y="{-r:.1f}" width="{2*r:.1f}" '
        f'height="{2*r:.1f}" fill="#10151c"/>',
        # board substrate
        f'<circle cx="0" cy="0" r="{b.r_out:.2f}" fill="#1d2b20" '
        f'stroke="#e8c547" stroke-width="0.3"/>',
        f'<circle cx="0" cy="0" r="{b.r_bore:.2f}" fill="#10151c" '
        f'stroke="#e8c547" stroke-width="0.3"/>',
    ]
    # copper, bottom layer first
    for layer in reversed(range(layout.layers)):
        col = LAYER_COLORS[layer % len(LAYER_COLORS)]
        op = 0.95 if layer == 0 else 0.55
        parts.append(f'<g stroke="{col}" fill="none" stroke-opacity="{op}" '
                     f'stroke-linecap="round" stroke-linejoin="round">')
        for it in layout.items_on_layer(layer):
            if it.kind == "trace" and len(it.path) > 1:
                parts.append(f'<path d="{_path_d(it.path)}" '
                             f'stroke-width="{it.width:.3f}"/>')
        parts.append("</g>")
    # vias
    for v in layout.vias:
        parts.append(f'<circle cx="{v.x:.3f}" cy="{-v.y:.3f}" '
                     f'r="{v.pad/2:.3f}" fill="#d9d9d9"/>')
        parts.append(f'<circle cx="{v.x:.3f}" cy="{-v.y:.3f}" '
                     f'r="{v.drill/2:.3f}" fill="#10151c"/>')
    # pads
    for p in layout.pads:
        parts.append(f'<circle cx="{p.x:.3f}" cy="{-p.y:.3f}" '
                     f'r="{p.pad/2:.3f}" fill="#e8c547"/>')
        parts.append(f'<circle cx="{p.x:.3f}" cy="{-p.y:.3f}" '
                     f'r="{p.drill/2:.3f}" fill="#10151c"/>')
        lr = math.hypot(p.x, p.y) + p.pad / 2 + 2.2
        la = math.atan2(p.y, p.x)
        parts.append(f'<text x="{lr*math.cos(la):.2f}" '
                     f'y="{-lr*math.sin(la)+1:.2f}" fill="#e8c547" '
                     f'font-size="3.2" font-family="monospace" '
                     f'text-anchor="middle">{p.label}</text>')
    # mount holes
    for (mx, my, md) in b.mount_holes:
        parts.append(f'<circle cx="{mx:.3f}" cy="{-my:.3f}" r="{md/2:.3f}" '
                     f'fill="#10151c" stroke="#888" stroke-width="0.2"/>')
    # rotor magnet ghost
    if magnet_r_in and magnet_r_out:
        for rr in (magnet_r_in, magnet_r_out):
            parts.append(f'<circle cx="0" cy="0" r="{rr:.2f}" fill="none" '
                         f'stroke="#ff5577" stroke-width="0.25" '
                         f'stroke-dasharray="2 2" stroke-opacity="0.8"/>')
        poles = layout.design.poles
        for k in range(poles):
            a = 2 * math.pi * k / poles + math.pi / poles
            x1, y1 = magnet_r_in * math.cos(a), magnet_r_in * math.sin(a)
            x2, y2 = magnet_r_out * math.cos(a), magnet_r_out * math.sin(a)
            parts.append(f'<line x1="{x1:.2f}" y1="{-y1:.2f}" x2="{x2:.2f}" '
                         f'y2="{-y2:.2f}" stroke="#ff5577" '
                         f'stroke-width="0.2" stroke-opacity="0.6" '
                         f'stroke-dasharray="1.5 1.5"/>')
    # legend
    ly = -r + 5
    for layer in range(layout.layers):
        col = LAYER_COLORS[layer % len(LAYER_COLORS)]
        nm = "top" if layer == 0 else (
            "bottom" if layer == layout.layers - 1 else f"in{layer}")
        parts.append(f'<rect x="{-r+4:.1f}" y="{ly:.1f}" width="6" '
                     f'height="2.6" fill="{col}"/>')
        parts.append(f'<text x="{-r+12:.1f}" y="{ly+2.3:.1f}" fill="#ccc" '
                     f'font-size="3" font-family="monospace">L{layer+1} '
                     f'{nm}</text>')
        ly += 5
    if title:
        parts.append(f'<text x="0" y="{r-4:.1f}" fill="#eee" font-size="4" '
                     f'font-family="monospace" text-anchor="middle">'
                     f'{title}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def save_svg(layout: Layout, path: str, **kw) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_svg(layout, **kw))
