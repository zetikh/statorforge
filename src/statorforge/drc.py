"""Design rule + connectivity checks on a generated Layout.

Guarantees we verify (not just assume):
* same-layer copper of electrically non-adjacent nodes keeps >= min_space
* every drill (via, pad, mount, bore) keeps clearance to unrelated copper
  on EVERY layer (through-drills!)
* copper stays inside the board edge clearance
* every trace centerline is simple (no self-crossings)
* the whole winding is ONE connected star network (graph of sanctioned joins)
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Set, Tuple

from shapely.geometry import Point
from shapely.strtree import STRtree

from .geometry import Layout

DRILL_COPPER_CLEAR = 0.25   # mm, drill wall to unrelated copper
HOLE_TO_HOLE = 0.50         # mm, drill wall to drill wall


@dataclass
class Violation:
    kind: str
    layer: int
    a: str
    b: str
    dist: float
    x: float
    y: float

    def __str__(self) -> str:
        return (f"[{self.kind}] L{self.layer} {self.a} <-> {self.b}: "
                f"{self.dist:.3f} mm @ ({self.x:.2f},{self.y:.2f})")


def _adjacency(layout: Layout) -> Dict[str, Set[str]]:
    adj: Dict[str, Set[str]] = defaultdict(set)
    for a, b in layout.connections:
        adj[a].add(b)
        adj[b].add(a)
    return adj


def _graph_close(adj, a: str, b: str) -> bool:
    """True if nodes are identical or direct neighbours (may touch)."""
    return a == b or b in adj[a]


def connected_components(layout: Layout) -> List[Set[str]]:
    adj = _adjacency(layout)
    nodes: Set[str] = set(adj.keys())
    for it in layout.items:
        nodes.add(it.node)
    for v in layout.vias:
        nodes.update(v.nodes)
    for p in layout.pads:
        nodes.add(p.node)
    seen: Set[str] = set()
    comps = []
    for n in nodes:
        if n in seen:
            continue
        stack, comp = [n], set()
        while stack:
            cur = stack.pop()
            if cur in comp:
                continue
            comp.add(cur)
            stack.extend(adj[cur] - comp)
        seen |= comp
        comps.append(comp)
    return comps


def run_drc(layout: Layout, min_space: float, edge_clear: float
            ) -> List[Violation]:
    adj = _adjacency(layout)
    violations: List[Violation] = []

    # per-layer copper entities: (node, polygon)
    per_layer: Dict[int, List[Tuple[str, object]]] = defaultdict(list)
    for it in layout.items:
        if len(it.path) < 2 and it.kind == "trace":
            continue
        per_layer[it.layer].append((it.node, it.poly()))
    for v in layout.vias:
        pad = Point(v.x, v.y).buffer(v.pad / 2, quad_segs=16)
        for node, layer in zip(v.nodes, v.layers):
            per_layer[layer].append((node, pad))
    for p in layout.pads:  # PTH pads exist on all layers
        pad = Point(p.x, p.y).buffer(p.pad / 2, quad_segs=16)
        for layer in range(layout.layers):
            per_layer[layer].append((p.node, pad))

    # 1. self-simplicity
    for it in layout.items:
        if it.kind == "trace" and len(it.path) > 2:
            if not it.linestring().is_simple:
                violations.append(Violation("self-cross", it.layer, it.node,
                                            it.node, 0.0, *it.path[0]))

    # 2. same-layer clearance between non-adjacent nodes
    for layer, ents in per_layer.items():
        geoms = [g for _, g in ents]
        tree = STRtree(geoms)
        for i, (na, ga) in enumerate(ents):
            hits = tree.query(ga.buffer(min_space * 1.02))
            for j in hits:
                j = int(j)
                if j <= i:
                    continue
                nb, gb = ents[j]
                if _graph_close(adj, na, nb):
                    continue
                d = ga.distance(gb)
                if d < min_space - 1e-6:
                    c = ga.centroid
                    violations.append(Violation("clearance", layer, na, nb,
                                                d, c.x, c.y))

    # 3. through-drills vs copper on every layer
    drills = []
    for v in layout.vias:
        drills.append((v.x, v.y, v.drill, set(v.nodes), "via"))
    for p in layout.pads:
        drills.append((p.x, p.y, p.drill, {p.node}, "pad"))
    if layout.board:
        for (mx, my, md) in layout.board.mount_holes:
            drills.append((mx, my, md, set(), "mount"))
    for layer, ents in per_layer.items():
        geoms = [g for _, g in ents]
        tree = STRtree(geoms)
        for (dx, dy, dd, dnodes, dkind) in drills:
            probe = Point(dx, dy).buffer(dd / 2 + DRILL_COPPER_CLEAR)
            for j in tree.query(probe):
                nb, gb = ents[int(j)]
                if any(_graph_close(adj, dn, nb) for dn in dnodes) or \
                        (dnodes and nb in dnodes):
                    continue
                d = Point(dx, dy).distance(gb) - dd / 2
                if d < DRILL_COPPER_CLEAR - 1e-6:
                    violations.append(Violation(f"drill-{dkind}", layer,
                                                "|".join(dnodes) or dkind,
                                                nb, d, dx, dy))

    # 4. hole-to-hole
    for i in range(len(drills)):
        for j in range(i + 1, len(drills)):
            a, b = drills[i], drills[j]
            d = math.hypot(a[0] - b[0], a[1] - b[1]) - a[2] / 2 - b[2] / 2
            if d < HOLE_TO_HOLE - 1e-6 and not (a[3] & b[3]):
                violations.append(Violation("hole-hole", -1,
                                            a[4], b[4], d, a[0], a[1]))

    # 5. board edge / bore clearance
    if layout.board:
        r_out, r_bore = layout.board.r_out, layout.board.r_bore
        for layer, ents in per_layer.items():
            for node, g in ents:
                minx, miny, maxx, maxy = g.bounds
                r_max = max(math.hypot(x, y) for x, y in
                            [(minx, miny), (minx, maxy),
                             (maxx, miny), (maxx, maxy)])
                if r_max > r_out - edge_clear + 1e-6:
                    d_edge = r_out - g.hausdorff_distance(Point(0, 0))
                    # exact check
                    from shapely.geometry import Point as _P
                    d_real = r_out - max(
                        math.hypot(*c) for c in g.exterior.coords) \
                        if g.geom_type == "Polygon" else d_edge
                    if d_real < edge_clear - 1e-6:
                        violations.append(Violation("edge", layer, node,
                                                    "board-edge", d_real,
                                                    0, 0))
                d_bore = g.distance(Point(0, 0)) - r_bore
                if d_bore < edge_clear - 1e-6:
                    violations.append(Violation("bore", layer, node,
                                                "bore", d_bore, 0, 0))
    return violations


def check_connectivity(layout: Layout) -> Tuple[bool, str]:
    comps = connected_components(layout)
    if len(comps) != 1:
        sizes = sorted((len(c) for c in comps), reverse=True)
        return False, f"expected 1 connected net, found {len(comps)} {sizes}"
    import re
    q, layers = layout.design.coils, layout.layers
    n_spirals = sum(1 for it in layout.items
                    if re.fullmatch(r"[ABC]\.c\d+\.L\d+", it.node))
    if n_spirals != q * layers:
        return False, f"expected {q*layers} coil spirals, found {n_spirals}"
    return True, "ok"
