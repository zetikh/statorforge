# Changelog

## 0.2.0

- **Built-in numerical field validation**: 2-D finite-difference
  magnetostatic solver (linearised slice at mean radius, periodic, SOR)
  independently checks the analytic air-gap model on every design run;
  results appear in the datasheet and design.json, with a warning gate.
- **FEMM export**: every design run writes a `<name>_femm.lua` script that
  rebuilds the machine slice in FEMM 4.2 for external FEA cross-checking.
- **Parallel winding paths**: `parallel_paths` design parameter with
  symmetry-verified path grouping (equal complex EMF phasors per path — no
  circulating currents), bus-style feed/neutral interconnects, correct
  terminal Kt/R/L scaling, per-path EMF balance verification, and optimizer
  sweep for high-current / low-voltage designs.
- **KiCad export**: every design run writes a native `.kicad_pcb` (KiCad
  7/8) with all tracks, vias, pads, nets, outline and mounting holes.
- **Single-file app**: `statorforge-app` entry point + `build_exe.bat`
  (PyInstaller one-file) produce a double-clickable `StatorForge.exe` that
  opens the web UI and outputs the complete motor file set as one zip.

## 0.1.0

Initial release: analytic + numeric (Lorentz over real geometry) physics
engine, star-of-slots winding planner, guaranteed-clearance spiral geometry
generator with full DRC and connectivity verification, Gerber X2/Excellon
export, two-stage optimizer, datasheets with plots, CLI + local web UI,
43-test suite, validated 50 W blower demo design.
