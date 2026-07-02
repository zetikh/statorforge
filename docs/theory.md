# StatorForge — theory of operation

Every number StatorForge outputs traces to one of the models below.
SI units internally; geometry files in mm.

## 1. Topology

Double-rotor axial-flux permanent-magnet machine with an ironless PCB
stator. Two rotor discs carry surface NdFeB wedge magnets (alternating
polarity, N facing S across the board) on steel back-iron yokes. The PCB
carries wedge-spiral concentrated coils, one "slot" per coil, all copper
layers used by every coil, series-connected per phase, wye termination.

## 2. Air-gap field

Per-pole magnetic circuit (leakage and fringing neglected, board and copper
are non-magnetic):

```
yoke → magnet(l_m) → gap(g1) → board(t_b) → gap(g2) → magnet(l_m) → yoke
```

Ampère's law with zero net MMF and flux continuity across equal areas:

```
B_g = B_r · l_mt / (l_mt + μ_r · g_t),   l_mt = 2·l_m,  g_t = g1 + g2 + t_b
```

with μ_r ≈ 1.05 (NdFeB recoil) and B_r derated by −0.12 %/K above 20 °C.

Circumferential distribution: square wave of amplitude B_g covering fraction
α_p (pole coverage) of each pole pitch. Fourier expansion, odd harmonics:

```
B(θ_e) = Σ_n B_n cos(n·θ_e),   B_n = B_g · (4/nπ) · sin(n·π·α_p/2),  n odd ≤ 13
```

Field is taken uniform through the (thin) board and zero outside the magnet
annulus. Reference: Gieras, Wang, Kamper, *Axial Flux Permanent Magnet
Brushless Machines*, Springer — standard first-order sizing model, typically
within ~10 % of 3-D FEA for sane aspect ratios.

## 3. Back-EMF and torque (numeric, geometry-exact)

With an axial field B and rotation ω about the z-axis, the motional EMF of a
conductor element is (v × B)·dl with v = ω r θ̂; only **radial** current
components contribute:

```
dλ/dθ_m (θ_r) = Σ_pieces B(r, θ, θ_r) · r · Δr_signed
```

Every generated trace (spirals, stubs — rings/spokes lie outside the magnet
annulus and contribute nothing) is discretised into ≤0.75 mm pieces with
Δr signed by the **current-flow order** of the path from phase terminal to
star point. Coil chirality (winding plan sign, realised by mirroring) and
all field harmonics are therefore captured exactly.

Torque from power balance (Σ e·i = T·ω):

```
T(θ_r) = Σ_ph i_ph(θ_r) · dλ_ph/dθ_m(θ_r)
```

With balanced sinusoidal currents aligned to each phase's EMF fundamental
(q-axis drive), the mean of cos(nθ)·cos(θ) vanishes for n≠1, so

```
T_mean = (3/2) · Λ'_1 · I_pk        →  Kt = 1.5 · Λ'_1   [Nm/A_pk]
```

which the test suite asserts to <1 % (internal consistency), and torque
ripple is reported from the full waveform.

## 4. Analytic cross-check (independent path to Kt)

A full-pitch turn with radial sides spanning [r_i, r_o] linking the
fundamental B_1 has peak flux-linkage derivative per mechanical radian:

```
dλ/dθ|_pk = ∫ B_1 r dr over both sides = B_1 (r_o² − r_i²)
```

For N_ph series turns per phase with winding factor k_w (star-of-slots
distribution factor × pitch factor k_p = sin(p·π/2Q)):

```
Kt = 1.5 · k_w · N_ph · B_1 · Σ_k (r_o,k² − r_i,k²) / N_turns-normalisation
```

(each nested spiral turn k has its own span; StatorForge sums spans).
The numeric Lorentz result must agree with this within 15 % — a strong
mutual check since the two computations share only the field model.

Winding factors are validated against literature values
(6/8 → 0.866, 9/10 → 0.945, 12/10 → 0.933, …).

## 5. Resistance, inductance

- R: Σ ℓ/(σ(T)·w·t_cu) over every trace with its real length/width, copper
  thickness 34.8 µm/oz, α_Cu = 0.393 %/K, + 0.3 mΩ per via.
- L: Mohan et al. (1999) current-sheet approximation on the equivalent
  circular spiral, N = turns/coil (all layers series-aiding), times coils per
  phase. Air-core planar coils ⇒ low L; estimate quality ±40 %, flagged in
  the datasheet.

## 6. Losses, thermal, feasibility

- Copper: P_cu = 3 I_rms² R_ph(T), solved self-consistently with board
  temperature.
- Trace eddy (transverse field through a thin strip, per harmonic):
  `p_v = σ (n ω_e)² B_n² w² / 24` [W/m³] — the lamination formula; valid for
  w ≪ skin depth (δ_Cu ≈ 0.66 mm at 10 kHz), integrated over the real trace
  volumes inside the magnet annulus.
- Mechanical: user fraction of P_out (default 1.5 %).
- Thermal: ΔT = P_loss / (h · 2A_board), h user-set (natural ~10-15,
  fan-swept ~25-50 W/m²K). Iterated with R(T).
- Voltage: SPM phasor check `V_ph = √((R I + ω_e λ)² + (ω_e L I)²)` against
  SVPWM linear range 0.95·V_dc/√3.
- Current density guard: J_rms ≤ 12 A/mm² on coil traces (optimizer gate).

## 7. Geometry guarantees

Spiral turns are successive inward offsets (shapely, mitred) of the coil
wedge at pitch (w+s), cut along a radial ray and joined with jogs — spacing
is guaranteed by construction, then **proven** by DRC:

- same-layer clearance between all electrically non-adjacent items,
- through-drill vs copper on *every* layer (via barrels are physical!),
- hole-to-hole, board-edge and bore clearances, annular rings,
- self-intersection tests on every centerline,
- graph connectivity: exactly one star network with all Q·layers spirals.

Interconnects use radial spokes (layer 1) + concentric arc tracks (layer 2)
with greedy interval colouring for track reuse — same-layer crossings are
impossible by construction.

## 7b. Parallel winding paths (v0.2)

`parallel_paths = n` splits each phase's coils into n contiguous angular
blocks connected in parallel between the phase feed bus and the neutral bus
(the interconnect arc tracks act as buses with multiple taps). A grouping
is only permitted when every block has an IDENTICAL complex EMF phasor sum
per phase — checked numerically from the star of slots, which is equivalent
to requiring the split to follow a rotational symmetry of the machine
(including antipodal symmetries where both the phasor and the belt sign
flip). Unequal path EMFs would drive circulating currents. Terminal
quantities scale as: Kt, Ke x 1/n; R, L x 1/n²; per-trace current = I/n.
The physics engine additionally verifies path-EMF balance on the real
generated geometry.

## 7c. Numerical field validation (v0.2)

Every design run re-computes the air-gap field with a 2-D finite-difference
magnetostatic solver on the classic linearised slice at the mean coil
radius: one pole pair, periodic in the tangential direction, the full
yoke-magnet-gap-board-gap-magnet-yoke stack, vector potential A_z,
5-point stencil with harmonic face reluctivities, red-black SOR. Magnets
enter via their equivalent currents (curl M). The solver captures
inter-pole fringing and finite yoke permeability that the analytic model
ignores; the datasheet reports plateau and fundamental deviations (a
warning fires above 12 %). A FEMM 4.2 Lua script of the same slice is also
emitted for external, independently implemented FEA cross-checking.

## 8. Gerber output

RS-274X with X2 attributes, 4.6 mm coordinates, stroked polylines and
flashed pads only (no arc commands — maximal fab compatibility), KiCad-style
file naming, Excellon PTH/NPTH drills, board outline + bore in Edge_Cuts,
mask openings at terminal pads, silkscreen labels.

## References

- Gieras, Wang, Kamper — *Axial Flux Permanent Magnet Brushless Machines*
- Bianchi, Dai Pré — star of slots, IEE Proc.-Electr. Power Appl., 2006
- Mohan, Hershenson, Boyd, Lee — *Simple Accurate Expressions for Planar
  Spiral Inductances*, IEEE JSSC 1999
- Standard lamination eddy-current loss derivation (any machines text)
- Ucer — RS-274X / Gerber X2 format specification (Ucamco)
