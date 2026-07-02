"""PCB stator copper geometry generator.

Produces exact trace centerlines (mm) for every copper layer, via positions,
terminal pads and the board outline, from a concrete ``DesignParams``.

Construction strategy
---------------------
* One wedge-shaped coil region per "slot". Spiral turn centerlines are the
  boundaries of successive inward offsets of the wedge polygon (offset pitch
  = trace width + clearance), cut along a radial ray and joined with short
  jogs -> spacing between turns is guaranteed by construction.
* A coil occupies all copper layers: even layers spiral inward, odd layers
  spiral outward (built as an inward spiral of opposite chirality, then
  reversed), so magnetic circulation is identical on every layer.
  Layer pairs are joined by a via near the coil centre; successive pairs are
  joined by a via + small arc just outside the coil band.
* Phase interconnects use a two-layer "spokes + rings" scheme in an annular
  routing band outside the coils: radial spokes on layer 0 (all at distinct
  angles -> never cross), concentric arc tracks on layer 1 (distinct radii ->
  never cross). Spoke/track crossings are on different layers. Track radii
  are shared between arcs with non-overlapping angular spans (greedy
  interval colouring).
* Every path is stored in current-flow order (phase pad -> star point), so
  the physics engine can integrate EMF/torque with correct signs; coil
  polarity (from the winding plan) is realised by mirroring the coil
  template, which flips its chirality.

All coordinates in mm. Layers are 0-based, 0 = top.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient

from .spec import DesignParams, Envelope, FabLimits, Spec
from .winding import WindingPlan, make_plan

SPOKE_LAYER = 0
RING_LAYER = 1
PHASES = ["A", "B", "C"]


# --------------------------------------------------------------------------
# primitives
# --------------------------------------------------------------------------

def arc_points(r: float, th1: float, th2: float, step_deg: float = 1.5
               ) -> List[Tuple[float, float]]:
    """Polyline approximation of an arc (radians), including both ends."""
    span = th2 - th1
    n = max(2, int(abs(span) / math.radians(step_deg)) + 1)
    ts = np.linspace(th1, th2, n)
    return [(r * math.cos(t), r * math.sin(t)) for t in ts]


def wedge_polygon(r_i: float, r_o: float, th_c: float, half_ang: float,
                  step_deg: float = 1.5) -> Polygon:
    outer = arc_points(r_o, th_c - half_ang, th_c + half_ang, step_deg)
    inner = arc_points(r_i, th_c + half_ang, th_c - half_ang, step_deg)
    return Polygon(outer + inner)


def _cum_lengths(coords: Sequence[Tuple[float, float]]) -> np.ndarray:
    pts = np.asarray(coords)
    seg = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
    return np.concatenate([[0.0], np.cumsum(seg)])


def _point_at(coords: Sequence[Tuple[float, float]], cum: np.ndarray,
              t: float) -> Tuple[float, float]:
    t = float(np.clip(t, 0.0, cum[-1]))
    i = int(np.searchsorted(cum, t, side="right") - 1)
    i = min(i, len(coords) - 2)
    seg = cum[i + 1] - cum[i]
    f = 0.0 if seg <= 0 else (t - cum[i]) / seg
    x = coords[i][0] + f * (coords[i + 1][0] - coords[i][0])
    y = coords[i][1] + f * (coords[i + 1][1] - coords[i][1])
    return (x, y)


def open_ring_path(closed_coords: Sequence[Tuple[float, float]], t0: float,
                   arc_len: float) -> List[Tuple[float, float]]:
    """Walk a closed ring from arc-length parameter t0 for arc_len,
    keeping original vertices (exact geometry)."""
    coords = list(closed_coords)
    if coords[0] == coords[-1]:
        coords = coords[:-1]
    n = len(coords)
    closed = coords + [coords[0]]
    cum = _cum_lengths(closed)
    total = float(cum[-1])
    t0 = t0 % total
    arc_len = float(min(arc_len, total - 1e-6))
    pts = [_point_at(closed, cum, t0)]
    idx = int(np.searchsorted(cum, t0, side="right"))
    for k in range(2 * n):
        vi = (idx + k) % n
        t_v = float(cum[vi])
        if t_v <= t0 + 1e-12:
            t_v += total
        if t_v - t0 >= arc_len - 1e-12:
            break
        pts.append(closed[vi])
    pts.append(_point_at(closed, cum, (t0 + arc_len) % total))
    # drop duplicate consecutive points
    dedup = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - dedup[-1][0], p[1] - dedup[-1][1]) > 1e-9:
            dedup.append(p)
    return dedup


# --------------------------------------------------------------------------
# data model
# --------------------------------------------------------------------------

@dataclass
class CopperItem:
    layer: int
    node: str
    path: List[Tuple[float, float]]      # centerline, current-flow order
    width: float                          # trace width (or pad dia for pads)
    kind: str = "trace"                   # "trace" | "pad"
    phase: Optional[str] = None

    def linestring(self) -> LineString:
        return LineString(self.path)

    def poly(self) -> Polygon:
        if self.kind == "pad":
            return Point(self.path[0]).buffer(self.width / 2, quad_segs=16)
        return self.linestring().buffer(self.width / 2, quad_segs=8)

    def length(self) -> float:
        return float(self.linestring().length) if len(self.path) > 1 else 0.0


@dataclass
class Via:
    x: float
    y: float
    drill: float
    pad: float
    nodes: Tuple[str, str]
    layers: Tuple[int, int]


@dataclass
class TerminalPad:
    x: float
    y: float
    drill: float
    pad: float
    node: str
    label: str


@dataclass
class BoardOutline:
    r_out: float
    r_bore: float
    mount_holes: List[Tuple[float, float, float]]  # x, y, dia (NPTH)


@dataclass
class Layout:
    design: DesignParams
    plan: WindingPlan
    layers: int
    items: List[CopperItem] = field(default_factory=list)
    vias: List[Via] = field(default_factory=list)
    pads: List[TerminalPad] = field(default_factory=list)
    board: Optional[BoardOutline] = None
    connections: List[Tuple[str, str]] = field(default_factory=list)
    turns_per_layer: int = 0
    meta: Dict = field(default_factory=dict)

    # -- convenience -------------------------------------------------------
    def items_on_layer(self, layer: int) -> List[CopperItem]:
        return [it for it in self.items if it.layer == layer]

    def phase_items(self, phase: str) -> List[CopperItem]:
        return [it for it in self.items if it.phase == phase]

    def copper_area_mm2(self, layer: int) -> float:
        from shapely.ops import unary_union
        polys = [it.poly() for it in self.items_on_layer(layer)]
        polys += [Point(v.x, v.y).buffer(v.pad / 2, quad_segs=16)
                  for v in self.vias if layer in v.layers]
        polys += [Point(p.x, p.y).buffer(p.pad / 2, quad_segs=16)
                  for p in self.pads]
        if not polys:
            return 0.0
        return float(unary_union(polys).area)


# --------------------------------------------------------------------------
# coil template
# --------------------------------------------------------------------------

@dataclass
class CoilTemplate:
    """Coil geometry in the local frame (coil axis along +x, theta_c = 0)."""
    layer_paths: List[List[Tuple[float, float]]]   # per layer, flow order
    center_vias: List[Tuple[float, float]]         # one per layer pair
    interpair_vias: List[Tuple[float, float]]      # between pair j and j+1
    out_via: Tuple[float, float]                   # last layer -> layer 0
    in_terminal: Tuple[float, float]               # on layer 0
    out_terminal: Tuple[float, float]              # on layer 0 (after out_via)
    turns_per_layer: int
    r_t_term: float


def _spiral_rings(region: Polygon, w: float, s: float) -> List[Polygon]:
    rings = []
    k = 0
    while True:
        d = w / 2 + k * (w + s)
        shr = region.buffer(-d, join_style=2, mitre_limit=4.0)
        if shr.is_empty or shr.geom_type != "Polygon":
            break
        if shr.exterior.length < 6 * (w + s):
            break
        rings.append(shr)
        k += 1
        if k > 200:
            break
    return rings


def _ray_hit(poly_or_ring, theta: float, r_far: float) -> float:
    """Parameter (arc length) of the point on a ring nearest to a far point
    on the ray theta -> approximates the outer ray/ring intersection."""
    ring = LineString(poly_or_ring.exterior.coords)
    far = Point(r_far * math.cos(theta), r_far * math.sin(theta))
    return ring.project(far)


def build_coil_template(dp: DesignParams, fab: FabLimits, layers: int,
                        forced_turns: Optional[int] = None) -> CoilTemplate:
    """Build the coil geometry template (local frame, chirality 'A+')."""
    w, s = dp.trace_w_mm, dp.space_mm
    q = dp.coils
    half_zone = math.pi / q
    half_ang = dp.coil_fill * half_zone
    region = wedge_polygon(dp.r_coil_in_mm, dp.r_coil_out_mm, 0.0, half_ang)
    region = orient(region, 1.0)

    n_pairs = layers // 2
    via_pad, via_drill = fab.via_pad_mm, fab.via_drill_mm

    # stub band radii outside the coil
    t_pitch = max(w + s, via_pad + s) + 0.05
    r_t_term = dp.r_coil_out_mm + s + via_pad / 2 + 0.2
    r_t = [r_t_term + (j + 1) * t_pitch for j in range(max(0, n_pairs - 1))]

    # per-layer ray stagger: must clear the widest neighbours that later sit
    # on these rays (interconnect spokes of ring_trace width, via pads)
    w_ring = dp.ring_trace_w_mm
    min_sep = max(w_ring + s,                       # spoke || spoke
                  w_ring / 2 + via_pad / 2 + s,     # spoke || via pad
                  w_ring / 2 + w / 2 + s) + 0.15    # spoke || coil stub
    d_ang = max(min_sep / r_t_term, (via_pad + s + 0.1) / (2 * dp.r_coil_in_mm))
    if (layers - 1) * d_ang > 1.4 * half_ang:
        raise ValueError("not enough angular room for layer stubs; "
                         "reduce layers or increase diameter/coil count")
    def ray(layer: int) -> float:
        return (layer - (layers - 1) / 2) * d_ang

    rings = _spiral_rings(region, w, s)
    if not rings:
        raise ValueError("coil region too small for even one turn")

    # choose turn count: innermost cavity must host all centre vias
    max_n = len(rings) if forced_turns is None else min(forced_turns, len(rings))
    chosen = None
    for n in range(max_n, 0, -1):
        cavity = rings[n - 1].buffer(-(w / 2 + s + via_pad / 2),
                                     join_style=2, mitre_limit=4.0)
        if cavity.is_empty:
            continue
        vias_ok = []
        for j in range(n_pairs):
            th_v = (ray(2 * j) + ray(2 * j + 1)) / 2
            ray_line = LineString([
                (0.3 * dp.r_coil_in_mm * math.cos(th_v),
                 0.3 * dp.r_coil_in_mm * math.sin(th_v)),
                (dp.r_coil_out_mm * math.cos(th_v),
                 dp.r_coil_out_mm * math.sin(th_v))])
            hit = cavity.intersection(ray_line)
            if hit.is_empty:
                break
            if hit.geom_type == "MultiLineString":
                hit = max(hit.geoms, key=lambda g: g.length)
            if hit.geom_type != "LineString" or hit.length <= 0:
                break
            vias_ok.append(hit.interpolate(0.5, normalized=True))
        else:
            if all(vias_ok[a].distance(vias_ok[b]) >= via_pad + s
                   for a in range(len(vias_ok)) for b in range(a + 1, len(vias_ok))):
                chosen = (n, [(p.x, p.y) for p in vias_ok])
                break
    if chosen is None:
        raise ValueError("cannot place centre vias; coil region too small")
    n_turns, center_vias = chosen
    if forced_turns is not None and n_turns < forced_turns:
        raise ValueError(f"only {n_turns} turns fit (requested {forced_turns})")

    gap = 2.2 * (w + s)

    def spiral_in(theta_cut: float, ccw: bool,
                  via_pt: Tuple[float, float],
                  stub_r: float) -> List[Tuple[float, float]]:
        """Outer stub -> spiral inward -> tail ending at via_pt."""
        path: List[Tuple[float, float]] = [
            (stub_r * math.cos(theta_cut), stub_r * math.sin(theta_cut))]
        for k in range(n_turns):
            poly = orient(rings[k], 1.0 if ccw else -1.0)
            coords = list(poly.exterior.coords)
            cum_total = _cum_lengths(coords)[-1]
            t0 = _ray_hit(poly, theta_cut, 3 * dp.r_coil_out_mm)
            path.extend(open_ring_path(coords, t0, cum_total - gap))
        path.append(via_pt)
        return path

    layer_paths: List[List[Tuple[float, float]]] = []
    interpair_vias: List[Tuple[float, float]] = []
    for layer in range(layers):
        j = layer // 2
        is_in_layer = (layer % 2 == 0)
        th = ray(layer)
        stub_r = r_t_term if layer == 0 else (
            r_t[j - 1] if is_in_layer else (
                r_t[j] if j < n_pairs - 1 else r_t_term))
        if is_in_layer:
            p = spiral_in(th, ccw=True, via_pt=center_vias[j], stub_r=stub_r)
        else:
            p = spiral_in(th, ccw=False, via_pt=center_vias[j], stub_r=stub_r)
            p = list(reversed(p))          # flow: centre -> out
            if j < n_pairs - 1:
                # arc along r_t[j] to the next pair's in-stub angle
                p.extend(arc_points(r_t[j], th, ray(2 * j + 2), 0.8)[1:])
                interpair_vias.append((r_t[j] * math.cos(ray(2 * j + 2)),
                                       r_t[j] * math.sin(ray(2 * j + 2))))
        layer_paths.append(p)

    out_via = (r_t_term * math.cos(ray(layers - 1)),
               r_t_term * math.sin(ray(layers - 1)))
    in_terminal = (r_t_term * math.cos(ray(0)), r_t_term * math.sin(ray(0)))
    return CoilTemplate(layer_paths=layer_paths, center_vias=center_vias,
                        interpair_vias=interpair_vias, out_via=out_via,
                        in_terminal=in_terminal, out_terminal=out_via,
                        turns_per_layer=n_turns, r_t_term=r_t_term)


def _xform(pts: Sequence[Tuple[float, float]], mirror: bool, rot: float
           ) -> List[Tuple[float, float]]:
    out = []
    c, sn = math.cos(rot), math.sin(rot)
    for x, y in pts:
        if mirror:
            y = -y
        out.append((x * c - y * sn, x * sn + y * c))
    return out


# --------------------------------------------------------------------------
# outer band budget (used by the optimizer before full generation)
# --------------------------------------------------------------------------

def outer_band_budget_mm(dp: DesignParams, fab: FabLimits) -> float:
    """Radial room needed outside r_coil_out for stubs, rings and pads."""
    n_pairs = dp.layers // 2
    t_pitch = max(dp.trace_w_mm + dp.space_mm, fab.via_pad_mm + dp.space_mm) + 0.05
    p_ring = max(dp.ring_trace_w_mm + dp.space_mm,
                 fab.via_pad_mm + dp.space_mm) + 0.05
    est_tracks = 8  # conservative: 2 per phase + feeds shared + N
    pad_zone = 3.5
    return (0.8 + n_pairs * t_pitch + (est_tracks + 1) * p_ring
            + pad_zone + fab.edge_clearance_mm)


def inner_radius_floor_mm(env: Envelope, fab: FabLimits) -> float:
    return (env.bore_d_mm / 2 + env.mount_hole_d_mm * 1.6
            + fab.edge_clearance_mm + 0.8)


# --------------------------------------------------------------------------
# full stator layout
# --------------------------------------------------------------------------

def _circular_overlap(a: Tuple[float, float], b: Tuple[float, float],
                      margin: float) -> bool:
    """Do two angular intervals (start, span) overlap on the circle?"""
    a0, aspan = a
    b0, bspan = b
    diff = (b0 - a0) % (2 * math.pi)
    if diff < aspan + margin:
        return True
    diff2 = (a0 - b0) % (2 * math.pi)
    return diff2 < bspan + margin


def build_layout(spec: Spec) -> Layout:
    dp = spec.design
    if dp is None:
        raise ValueError("spec.design must be set (run the optimizer first)")
    fab, env = spec.fab, spec.envelope
    dp.validate(fab)
    plan = make_plan(dp.coils, dp.poles)
    layers = dp.layers
    q = dp.coils

    lay = Layout(design=dp, plan=plan, layers=layers)
    tpl = build_coil_template(dp, fab, layers, dp.turns_per_layer)
    lay.turns_per_layer = tpl.turns_per_layer

    via_pad, via_drill = fab.via_pad_mm, fab.via_drill_mm
    w_ring = dp.ring_trace_w_mm
    s = dp.space_mm

    # ---- instantiate coils ------------------------------------------------
    coil_in_pts: List[Tuple[float, float]] = []
    coil_out_pts: List[Tuple[float, float]] = []
    for i in range(q):
        ph_idx, sign = plan.layout[i]
        ph = PHASES[ph_idx]
        mirror = (sign < 0)
        rot = 2 * math.pi * i / q
        for layer in range(layers):
            path = _xform(tpl.layer_paths[layer], mirror, rot)
            lay.items.append(CopperItem(layer=layer, node=f"{ph}.c{i}.L{layer}",
                                        path=path, width=dp.trace_w_mm,
                                        phase=ph))
        for j, cv in enumerate(tpl.center_vias):
            x, y = _xform([cv], mirror, rot)[0]
            lay.vias.append(Via(x, y, via_drill, via_pad,
                                (f"{ph}.c{i}.L{2*j}", f"{ph}.c{i}.L{2*j+1}"),
                                (2 * j, 2 * j + 1)))
        for j, iv in enumerate(tpl.interpair_vias):
            x, y = _xform([iv], mirror, rot)[0]
            lay.vias.append(Via(x, y, via_drill, via_pad,
                                (f"{ph}.c{i}.L{2*j+1}", f"{ph}.c{i}.L{2*j+2}"),
                                (2 * j + 1, 2 * j + 2)))
        ov = _xform([tpl.out_via], mirror, rot)[0]
        if layers > 1:
            lay.vias.append(Via(ov[0], ov[1], via_drill, via_pad,
                                (f"{ph}.c{i}.L{layers-1}", f"{ph}.c{i}.out"),
                                (layers - 1, SPOKE_LAYER)))
        coil_in_pts.append(_xform([tpl.in_terminal], mirror, rot)[0])
        coil_out_pts.append(ov)
        # sanctioned intra-coil joins
        for j in range(len(tpl.center_vias)):
            lay.connections.append((f"{ph}.c{i}.L{2*j}", f"{ph}.c{i}.L{2*j+1}"))
        for j in range(len(tpl.interpair_vias)):
            lay.connections.append((f"{ph}.c{i}.L{2*j+1}", f"{ph}.c{i}.L{2*j+2}"))
        lay.connections.append((f"{ph}.c{i}.L{layers-1}", f"{ph}.c{i}.out"))

    # ---- interconnect planning --------------------------------------------
    # per phase: ordered coil list; connections:
    #   pad -> c0.in, c0.out -> c1.in, ..., clast.out -> N
    phase_coils: Dict[str, List[int]] = {ph: [] for ph in PHASES}
    for i in range(q):
        phase_coils[PHASES[plan.layout[i][0]]].append(i)

    def ang_of(pt):
        return math.atan2(pt[1], pt[0]) % (2 * math.pi)

    # pads sit in the free corridor between coil zones, near theta = -pi/q
    pad_base = -math.pi / q
    pad_angles = {}
    labels = ["A", "B", "C", "N"]
    for k, lab in enumerate(labels):
        pad_angles[lab] = pad_base - k * (2 * math.pi / q)

    # collect arcs: (start_angle, span, node, taps)  -- direction chosen short
    arcs = []

    def covering_arc(angles: List[float]) -> Tuple[float, float]:
        """Shortest circular arc covering all given angles: start after the
        largest angular gap, span = 2*pi - largest gap."""
        a = sorted(x % (2 * math.pi) for x in angles)
        if len(a) == 1:
            return a[0], 0.0
        gaps = [((a[(i + 1) % len(a)] - a[i]) % (2 * math.pi))
                for i in range(len(a))]
        big = gaps.index(max(gaps))
        return a[(big + 1) % len(a)], 2 * math.pi - max(gaps)

    def add_arc(th_a: float, th_b: float, node: str):
        ccw_span = (th_b - th_a) % (2 * math.pi)
        if ccw_span <= math.pi:
            arcs.append({"start": th_a, "span": ccw_span, "node": node})
        else:
            arcs.append({"start": th_b, "span": (2 * math.pi) - ccw_span,
                         "node": node})

    n_par = dp.parallel_paths
    block = q // n_par

    link_taps: List[Tuple[str, float, str]] = []  # (arc node, angle, term node)
    for ph in PHASES:
        cs = phase_coils[ph]
        paths = [[c for c in cs if c // block == g] for g in range(n_par)]
        # feed bus: pad + the first coil of every parallel path
        feed_angles = [pad_angles[ph]] + \
            [ang_of(coil_in_pts[p[0]]) for p in paths]
        f_start, f_span = covering_arc(feed_angles)
        arcs.append({"start": f_start, "span": f_span, "node": f"{ph}.feed"})
        link_taps.append((f"{ph}.feed", pad_angles[ph], f"pad{ph}"))
        for p in paths:
            link_taps.append((f"{ph}.feed", ang_of(coil_in_pts[p[0]]),
                              f"{ph}.c{p[0]}.L0"))
            # series links inside the path
            for a, b in zip(p[:-1], p[1:]):
                th_o = ang_of(coil_out_pts[a])
                th_i = ang_of(coil_in_pts[b])
                node = f"{ph}.link{a}_{b}"
                add_arc(th_o, th_i, node)
                link_taps.append((node, th_o, f"{ph}.c{a}.out"))
                link_taps.append((node, th_i, f"{ph}.c{b}.L0"))
            # path end -> neutral bus
            link_taps.append(("N.arc", ang_of(coil_out_pts[p[-1]]),
                              f"{ph}.c{p[-1]}.out"))

    # neutral bus: shortest arc covering all path ends + its test pad
    link_taps.append(("N.arc", pad_angles["N"], "padN"))
    n_start, n_span = covering_arc([t[1] for t in link_taps
                                    if t[0] == "N.arc"])
    arcs.append({"start": n_start, "span": n_span, "node": "N.arc"})

    # ---- track colouring ---------------------------------------------------
    p_ring = max(w_ring + s, via_pad + s) + 0.05
    margin_ang_at = lambda r: (w_ring + s + 0.2) / r
    r_ring0 = tpl.r_t_term + (layers // 2) * (
        max(dp.trace_w_mm + s, via_pad + s) + 0.05) + p_ring
    track_of: Dict[str, int] = {}
    track_arcs: List[List[dict]] = []
    for arc in sorted(arcs, key=lambda a: -a["span"]):
        placed = False
        for t_idx, bucket in enumerate(track_arcs):
            r_here = r_ring0 + t_idx * p_ring
            if all(not _circular_overlap((arc["start"], arc["span"]),
                                         (b["start"], b["span"]),
                                         margin_ang_at(r_here))
                   for b in bucket):
                bucket.append(arc)
                track_of[arc["node"]] = t_idx
                placed = True
                break
        if not placed:
            track_arcs.append([arc])
            track_of[arc["node"]] = len(track_arcs) - 1
    n_tracks = len(track_arcs)
    r_track = lambda idx: r_ring0 + idx * p_ring
    r_pad_ring = r_track(n_tracks - 1) + p_ring + 2.0
    pad_od, pad_drill = 2.6, 1.2

    # ---- emit arcs ----------------------------------------------------------
    for arc in arcs:
        r = r_track(track_of[arc["node"]])
        pts = arc_points(r, arc["start"], arc["start"] + arc["span"], 1.0)
        ph = arc["node"][0] if arc["node"][0] in "ABC" else \
            ("N" if arc["node"].startswith("N") else None)
        lay.items.append(CopperItem(layer=RING_LAYER, node=arc["node"],
                                    path=pts, width=w_ring, kind="trace",
                                    phase=ph))

    # ---- emit spokes + vias --------------------------------------------------
    for node, th, term in link_taps:
        r_arc = r_track(track_of[node]) if node in track_of else None
        if term.startswith("pad"):
            lab = term[3:]
            px = r_pad_ring * math.cos(th)
            py = r_pad_ring * math.sin(th)
            lay.pads.append(TerminalPad(px, py, pad_drill, pad_od,
                                        term, lab))
            spoke = [(px, py),
                     (r_arc * math.cos(th), r_arc * math.sin(th))]
            snode = f"{term}.spoke"
            phase_letter = lab if lab in "ABCN" else None
            lay.items.append(CopperItem(SPOKE_LAYER, snode, spoke, w_ring,
                                        phase=phase_letter))
            lay.connections.append((term, snode))
        else:
            spoke = [(tpl.r_t_term * math.cos(th), tpl.r_t_term * math.sin(th)),
                     (r_arc * math.cos(th), r_arc * math.sin(th))]
            snode = f"{term}.spoke"
            ph = term[0] if term[0] in "ABC" else None
            lay.items.append(CopperItem(SPOKE_LAYER, snode, spoke, w_ring,
                                        phase=ph))
            lay.connections.append((term, snode))
        # via joining spoke (L0) to arc (L1)
        vx, vy = r_arc * math.cos(th), r_arc * math.sin(th)
        lay.vias.append(Via(vx, vy, via_drill, via_pad,
                            (snode, node), (SPOKE_LAYER, RING_LAYER)))
        lay.connections.append((snode, node))

    # ---- board outline -------------------------------------------------------
    r_board = r_pad_ring + pad_od / 2 + fab.edge_clearance_mm + 0.3
    if 2 * r_board > env.stator_od_mm + 1e-6:
        raise ValueError(f"design needs OD {2*r_board:.1f} mm "
                         f"> envelope {env.stator_od_mm} mm")
    r_mount = env.bore_d_mm / 2 + env.mount_hole_d_mm * 1.1
    mounts = []
    for k in range(env.mount_holes):
        a = 2 * math.pi * k / env.mount_holes + math.pi / env.mount_holes
        mounts.append((r_mount * math.cos(a), r_mount * math.sin(a),
                       env.mount_hole_d_mm))
    lay.board = BoardOutline(r_out=r_board, r_bore=env.bore_d_mm / 2,
                             mount_holes=mounts)

    lay.meta = {
        "r_coil_in_mm": dp.r_coil_in_mm,
        "r_coil_out_mm": dp.r_coil_out_mm,
        "r_board_mm": r_board,
        "r_t_term_mm": tpl.r_t_term,
        "n_tracks": n_tracks,
        "turns_per_layer": tpl.turns_per_layer,
        "turns_per_coil": tpl.turns_per_layer * layers,
        "pad_angles": {k: v % (2 * math.pi) for k, v in pad_angles.items()},
    }
    return lay
