"""Minimal local web UI: spec form -> design -> SVG preview + downloads.

Deliberately plain: one page, no build tooling. Run with
    statorforge serve
then open http://127.0.0.1:8151
"""
from __future__ import annotations

import io
import os
import tempfile
import traceback
import zipfile

from flask import Flask, request, send_file

from .pipeline import run_design
from .spec import (Envelope, FabLimits, MagnetSpec, Requirements, Spec)

_FORM = """
<!doctype html><html><head><title>StatorForge</title>
<style>
 body {{ font-family: system-ui, sans-serif; background:#10151c; color:#eee;
        max-width: 1100px; margin: 2em auto; padding: 0 1em; }}
 input {{ width: 7em; background:#1d2430; color:#eee; border:1px solid #555;
         padding: 4px; border-radius: 4px; }}
 label {{ display:inline-block; min-width: 15em; margin: 4px 0; }}
 fieldset {{ border:1px solid #444; border-radius:8px; margin-bottom:1em; }}
 button {{ background:#e8c547; color:#111; font-weight:bold; border:none;
          padding: 10px 26px; border-radius: 6px; cursor:pointer;
          font-size: 1.05em; }}
 .err {{ background:#5a1f1f; padding:1em; border-radius:8px;
        white-space:pre-wrap; }}
 table {{ border-collapse: collapse; }}
 td, th {{ border:1px solid #444; padding: 4px 10px; }}
 a {{ color:#e8c547; }}
</style></head><body>
<h1>StatorForge <small style="font-size:.5em;color:#888">
open PCB stator motor CAD v0.1</small></h1>
<form method="post" action="/design">
<fieldset><legend>Requirements</legend>
<label>Torque [Nm] <input name="torque" value="0.2"></label>
<label>Speed [rpm] <input name="rpm" value="2400"></label><br>
<label>DC bus [V] <input name="vdc" value="48"></label>
<label>Ambient [°C] <input name="ambient" value="40"></label>
</fieldset>
<fieldset><legend>Envelope</legend>
<label>Max stator OD [mm] <input name="od" value="120"></label>
<label>Bore Ø [mm] <input name="bore" value="15"></label><br>
<label>Air gap per side [mm] <input name="gap" value="1.0"></label>
</fieldset>
<fieldset><legend>Magnets / fab</legend>
<label>Magnet thickness [mm] <input name="magt" value="3.0"></label>
<label>Br [T] <input name="br" value="1.30"></label><br>
<label>Max layers <input name="layers" value="6"></label>
<label>Copper [oz] <input name="oz" value="2"></label>
</fieldset>
<button>Design my motor</button>
</form>
{body}
</body></html>
"""

_jobs = {}


def create_app() -> Flask:
    app = Flask("statorforge")

    @app.get("/")
    def index():
        return _FORM.format(body="")

    @app.post("/design")
    def design():
        try:
            f = request.form
            spec = Spec(
                requirements=Requirements(torque_nm=float(f["torque"]),
                                          speed_rpm=float(f["rpm"]),
                                          vdc=float(f["vdc"]),
                                          ambient_c=float(f["ambient"])),
                envelope=Envelope(stator_od_mm=float(f["od"]),
                                  bore_d_mm=float(f["bore"]),
                                  air_gap_mm=float(f["gap"])),
                magnets=MagnetSpec(thickness_mm=float(f["magt"]),
                                   br_t=float(f["br"])),
                fab=FabLimits(layers=int(f["layers"]),
                              copper_oz=float(f["oz"])),
                name="web_motor")
            outdir = tempfile.mkdtemp(prefix="statorforge_")
            summary = run_design(spec, outdir, verbose=False)
            job_id = os.path.basename(outdir)
            _jobs[job_id] = outdir
            with open(summary["files"]["preview_svg"], encoding="utf-8") as fh:
                svg = fh.read()
            perf = summary["performance"]
            rated = summary["rated_point"]
            body = f"""
<h2>Result: {summary['design']['poles']} poles /
{summary['design']['coils']} coils / {summary['design']['layers']} layers,
{summary['design']['turns_per_coil']} turns per coil</h2>
<table>
<tr><th>Kt</th><td>{perf['kt_nm_per_apk']} Nm/A_pk</td>
<th>Ke</th><td>{perf['ke_ll_rms_v_per_krpm']} V_ll,rms/krpm</td></tr>
<tr><th>R phase</th><td>{perf['r_phase_ohm_25c']} Ω</td>
<th>L phase (est)</th><td>{perf['l_phase_uh_est']} µH</td></tr>
<tr><th>Efficiency</th><td>{rated['efficiency']*100:.1f} %</td>
<th>Board temp</th><td>{rated['board_temp_c']:.0f} °C</td></tr>
<tr><th>Current</th><td>{rated['i_pk']:.2f} A pk</td>
<th>Torque ripple</th><td>{perf['torque_ripple_pct']} %</td></tr>
</table>
<p><a href="/download/{job_id}">Download everything
(Gerbers + datasheet + JSON) as zip</a></p>
{svg}
"""
            return _FORM.format(body=body)
        except Exception:
            return _FORM.format(
                body=f'<div class="err">{traceback.format_exc()}</div>')

    @app.get("/download/<job_id>")
    def download(job_id):
        outdir = _jobs.get(job_id)
        if not outdir:
            return "unknown job", 404
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, fns in os.walk(outdir):
                for fn in fns:
                    p = os.path.join(root, fn)
                    z.write(p, os.path.relpath(p, outdir))
        buf.seek(0)
        return send_file(buf, download_name="statorforge_design.zip",
                         as_attachment=True)

    return app
