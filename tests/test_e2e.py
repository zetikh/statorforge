import json
import os

from statorforge.pipeline import run_design
from tests.test_geometry_drc import small_spec


def test_full_pipeline_forced_design(tmp_path):
    spec = small_spec(layers=4)
    summary = run_design(spec, str(tmp_path), verbose=False)
    for f in ["design.json", "datasheet.md", "preview.svg",
              "drc_report.txt", "spec_used.yaml",
              "test_motor-gerbers.zip"]:
        assert os.path.exists(os.path.join(str(tmp_path), f)), f
    d = json.load(open(os.path.join(str(tmp_path), "design.json")))
    assert d["performance"]["kt_nm_per_apk"] > 0
    assert abs(d["performance"]["kt_num_vs_analytic_pct"]) < 15
    # the forced test design is deliberately small/lossy; the optimizer
    # path below asserts the real quality bar
    assert d["rated_point"]["efficiency"] > 0.35
    svg = open(os.path.join(str(tmp_path), "preview.svg")).read()
    assert svg.startswith("<svg") and "</svg>" in svg


def test_optimizer_smoke(tmp_path):
    spec = small_spec()
    spec.design = None                     # let the optimizer choose
    spec.envelope.stator_od_mm = 110.0
    spec.requirements.torque_nm = 0.10       # ~21 W: honest for this size
    spec.requirements.cooling_w_m2k = 30.0   # fan application: self-cooled
    summary = run_design(spec, str(tmp_path), verbose=False)
    assert summary["rated_point"]["voltage_ok"]
    assert summary["rated_point"]["temp_ok"]
    assert summary["rated_point"]["efficiency"] > 0.6
