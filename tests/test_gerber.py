import math
import os

import pytest

from statorforge.geometry import build_layout
from statorforge.gerber import write_gerbers
from tests.test_geometry_drc import small_spec


@pytest.fixture(scope="module")
def gerber_dir(tmp_path_factory):
    spec = small_spec(layers=4)
    lay = build_layout(spec)
    d = tmp_path_factory.mktemp("gerbers")
    files = write_gerbers(lay, str(d), "test")
    return d, files, lay


def test_expected_files_written(gerber_dir):
    d, files, lay = gerber_dir
    names = set(files)
    for expect in ["test-F_Cu.gbr", "test-B_Cu.gbr", "test-In1_Cu.gbr",
                   "test-In2_Cu.gbr", "test-Edge_Cuts.gbr", "test-F_Mask.gbr",
                   "test-PTH.drl", "test-NPTH.drl"]:
        assert expect in names
        assert os.path.getsize(os.path.join(str(d), expect)) > 0


def test_gerber_syntax_basics(gerber_dir):
    d, files, lay = gerber_dir
    txt = open(os.path.join(str(d), "test-F_Cu.gbr")).read()
    assert txt.startswith("%TF.GenerationSoftware")
    assert "%FSLAX46Y46*%" in txt
    assert "%MOMM*%" in txt
    assert txt.rstrip().endswith("M02*")
    assert "D01*" in txt and "D02*" in txt and "D03*" in txt


def test_drill_counts(gerber_dir):
    d, files, lay = gerber_dir
    txt = open(os.path.join(str(d), "test-PTH.drl")).read()
    n_coords = sum(1 for line in txt.splitlines()
                   if line.startswith("X"))
    assert n_coords == len(lay.vias) + len(lay.pads)


def test_gerbonara_roundtrip(gerber_dir):
    gerbonara = pytest.importorskip("gerbonara")
    d, files, lay = gerber_dir
    from gerbonara.rs274x import GerberFile
    for fn in files:
        if fn.endswith(".gbr"):
            g = GerberFile.open(os.path.join(str(d), fn))
            assert g is not None
    # copper extents must stay inside the board radius (bbox corners of a
    # circular board lie at r*sqrt(2), so compare per-axis extents)
    g = GerberFile.open(os.path.join(str(d), "test-F_Cu.gbr"))
    (x0, y0), (x1, y1) = g.bounding_box()
    ext = max(abs(x0), abs(y0), abs(x1), abs(y1))
    assert ext <= lay.board.r_out + 0.2
