"""Command-line interface.

Examples
--------
    statorforge design examples/blower_50w.yaml -o out/
    statorforge quick -t 0.2 -n 2400 -v 48 --od 120 -o out/
    statorforge serve
"""
from __future__ import annotations

import argparse
import sys

from .pipeline import run_design
from .spec import Envelope, Requirements, Spec, load_spec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="statorforge",
                                 description="Open PCB stator motor CAD")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("design", help="run full pipeline from a YAML spec")
    d.add_argument("spec")
    d.add_argument("-o", "--out", default="out")

    q = sub.add_parser("quick", help="design from command-line numbers")
    q.add_argument("-t", "--torque", type=float, required=True,
                   help="rated torque [Nm]")
    q.add_argument("-n", "--rpm", type=float, required=True)
    q.add_argument("-v", "--vdc", type=float, required=True)
    q.add_argument("--od", type=float, default=120.0,
                   help="max stator OD [mm]")
    q.add_argument("--bore", type=float, default=15.0)
    q.add_argument("--name", default="motor")
    q.add_argument("-o", "--out", default="out")

    s = sub.add_parser("serve", help="run the local web UI")
    s.add_argument("--port", type=int, default=8151)

    args = ap.parse_args(argv)

    if args.cmd == "design":
        spec = load_spec(args.spec)
        run_design(spec, args.out)
        return 0
    if args.cmd == "quick":
        spec = Spec(requirements=Requirements(torque_nm=args.torque,
                                              speed_rpm=args.rpm,
                                              vdc=args.vdc),
                    envelope=Envelope(stator_od_mm=args.od,
                                      bore_d_mm=args.bore),
                    name=args.name)
        run_design(spec, args.out)
        return 0
    if args.cmd == "serve":
        from .webapp import create_app
        create_app().run(host="127.0.0.1", port=args.port, debug=False)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
