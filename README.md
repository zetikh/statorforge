# StatorForge

**Open PCB stator motor CAD.** Motor requirements in → optimized, verified
axial-flux PCB stator design out: performance datasheet + preview +
manufacture-ready Gerber/Excellon files you can send to any PCB fab.

Inspired by the commercial "motor-as-software" workflow (ECM's PrintStator);
StatorForge is an independent open-source implementation. v0.1 is not
pretty — it is built to be **correct first**.

## What it does

1. **Spec** — you give torque, speed, DC bus voltage, envelope (OD, bore,
   air gap), magnet class, and PCB fab limits (layers, copper weight,
   trace/space).
2. **Optimize** — searches slot/pole combos (star-of-slots winding theory),
   layer counts, trace widths and coil radii with a fast analytic model, then
   fully generates + numerically verifies the best candidates.
3. **Verify** — the winner must pass:
   - full DRC (clearances, through-drill checks on every layer, board edge,
     annular rings) on the *actual* generated copper;
   - connectivity check (one star-connected network, every coil in series);
   - numeric-vs-analytic torque-constant cross-check (two independent
     computations must agree);
   - voltage/current/thermal feasibility at the rated point.
4. **Export** — Gerber X2 + Excellon drill files (KiCad-style naming, accepted
   by JLCPCB/PCBWay/etc.), SVG preview, JSON + Markdown datasheet with
   torque-speed and efficiency curves, magnet/rotor BOM.

The physics engine integrates back-EMF and torque with the Lorentz (BLv)
method **over the real trace geometry** — winding factor, coil polarity and
field harmonics emerge from the copper, not from assumptions. See
[docs/theory.md](docs/theory.md) for every formula and its source.

## Quickstart

```bash
pip install -e ".[dev]"
pytest                                   # verify your install

# design from a spec file
statorforge design examples/blower_50w.yaml -o out/

# or straight from numbers
statorforge quick -t 0.2 -n 2400 -v 48 --od 120 -o out/

# or the local web UI
statorforge serve                        # http://127.0.0.1:8151
```

Outputs land in `out/`:

```
blower_50w-gerbers.zip # send this to a PCB fab (1.2 mm board, 2 oz copper)
preview.svg            # all copper layers + rotor magnet ghost
datasheet.md           # human datasheet with plots
design.json            # machine-readable full results
drc_report.txt         # proof the design is clean
spec_used.yaml         # exact spec incl. chosen design params
```

## What a "design" is

A double-rotor axial-flux PM machine: two rotor discs with NdFeB wedge
magnets + steel back iron, and the PCB in between as an ironless stator.
Wedge-spiral concentrated coils on every copper layer, connected in series
per phase, wye connection, terminals as plated through-hole pads. Zero
cogging, no core loss — losses are copper I²R + trace eddy currents.

The datasheet tells you exactly what magnets/rotor to build around the board
(pole count, wedge dimensions, thickness, back-iron, air gap).

## Honesty / limitations (v0.1)

- Air-gap field is a 1-D analytical model (square wave + harmonics, magnet
  circuit with recoil permeability): typically within ~10-15 % of 3-D FEA.
  Kt/Ke predictions inherit that accuracy. **Prototype before production.**
- Inductance is a Mohan current-sheet estimate (±40 %) — fine for drive
  selection, not for detailed control tuning.
- Trace eddy loss uses the thin-strip approximation (width ≪ skin depth).
- Thermal model is a lumped h·A estimate; no hotspot map.
- Series-only coil connection (no parallel paths), 3-phase only, one board.

Roadmap: FEMM/FEA validation hooks, parallel winding paths, halbach rotors,
segmented/ring stators, thermal map, KiCad project export, cost model.

## License

MIT. Not affiliated with, endorsed by, or derived from ECM / E-Circuit
Motors; "PrintStator" is their trademark. This project reimplements publicly
known motor engineering from first principles and standard literature.
