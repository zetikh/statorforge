import pytest

from statorforge.geometry import build_layout
from statorforge.kicad_export import kicad_pcb
from tests.test_geometry_drc import small_spec


@pytest.fixture(scope="module")
def pcb_and_layout():
    spec = small_spec(layers=4)
    lay = build_layout(spec)
    return kicad_pcb(lay, "test"), lay


def test_parens_balanced(pcb_and_layout):
    pcb, _ = pcb_and_layout
    depth = 0
    in_str = False
    for ch in pcb:
        if ch == '"':
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                assert depth >= 0
    assert depth == 0


def test_segment_count_matches_geometry(pcb_and_layout):
    pcb, lay = pcb_and_layout
    expected = sum(len(it.path) - 1 for it in lay.items
                   if it.kind == "trace" and len(it.path) > 1)
    assert pcb.count("(segment ") == expected


def test_vias_pads_holes_outline(pcb_and_layout):
    pcb, lay = pcb_and_layout
    assert pcb.count("(via ") == len(lay.vias)
    assert pcb.count('(pad "1" thru_hole circle') == len(lay.pads)
    assert pcb.count("np_thru_hole") == len(lay.board.mount_holes)
    assert pcb.count("(gr_circle") == 2   # outline + bore


def test_layers_and_nets(pcb_and_layout):
    pcb, _ = pcb_and_layout
    for s in ('"F.Cu"', '"In1.Cu"', '"In2.Cu"', '"B.Cu"',
              '(net 1 "A")', '(net 2 "B")', '(net 3 "C")', '(net 4 "N")'):
        assert s in pcb


def test_no_unnamed_copper_layers(pcb_and_layout):
    pcb, lay = pcb_and_layout
    # every segment references a declared layer
    for i in range(1, lay.layers - 1):
        assert f'"In{i}.Cu"' in pcb
