"""Input specification dataclasses + YAML I/O.

Unit conventions
----------------
* Geometry fields carry an explicit ``_mm`` suffix (millimetres).
* Magnetic remanence in tesla, temperatures in Celsius, speeds in rpm.
* Internal physics code converts to SI (metres) at the boundary.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

import yaml


@dataclass
class FabLimits:
    """PCB fab capability class (defaults match common low-cost fabs)."""

    layers: int = 4                     # even copper layer count, 2..8
    copper_oz: float = 2.0              # finished copper weight per layer [oz]
    min_trace_mm: float = 0.15
    min_space_mm: float = 0.15
    via_drill_mm: float = 0.3
    via_pad_mm: float = 0.6
    board_thickness_mm: float = 1.0
    min_annular_mm: float = 0.13
    edge_clearance_mm: float = 0.3

    @property
    def copper_thickness_m(self) -> float:
        return self.copper_oz * 34.8e-6

    def validate(self) -> None:
        if self.layers % 2 != 0 or not (2 <= self.layers <= 8):
            raise ValueError("layers must be even, between 2 and 8")
        if self.via_pad_mm < self.via_drill_mm + 2 * self.min_annular_mm - 1e-9:
            raise ValueError("via pad too small for drill + annular ring")


@dataclass
class MagnetSpec:
    """Rotor magnet arrangement. v1 models a double-rotor axial-flux machine:
    surface magnets on two steel back-iron discs, N facing S through the board.
    """

    br_t: float = 1.30                  # remanence at 20 C (N42 ~ 1.30 T)
    mu_r: float = 1.05                  # recoil permeability
    thickness_mm: float = 3.0           # magnet axial thickness, per rotor
    pole_coverage: float = 0.85         # magnet arc / pole pitch (0..1)
    temp_coeff_per_k: float = -0.0012   # Br temperature coefficient (NdFeB)
    magnet_temp_c: float = 60.0         # assumed magnet operating temperature
    double_rotor: bool = True

    def br_hot(self) -> float:
        return self.br_t * (1.0 + self.temp_coeff_per_k * (self.magnet_temp_c - 20.0))

    def validate(self) -> None:
        if not self.double_rotor:
            raise NotImplementedError("v1 supports double-rotor topology only")
        if not (0.3 <= self.pole_coverage <= 1.0):
            raise ValueError("pole_coverage out of range")


@dataclass
class Envelope:
    stator_od_mm: float = 120.0         # max board outer diameter
    bore_d_mm: float = 15.0             # central shaft/bearing bore
    air_gap_mm: float = 1.0             # magnet face to board surface, per side
    mount_holes: int = 4
    mount_hole_d_mm: float = 3.2        # M3 clearance


@dataclass
class Requirements:
    torque_nm: float = 0.2
    speed_rpm: float = 2400.0
    vdc: float = 48.0
    i_max_a: Optional[float] = None     # phase current limit (peak), None = auto
    ambient_c: float = 40.0
    cooling_w_m2k: float = 15.0         # effective h per board side
    max_temp_c: float = 100.0
    mech_loss_frac: float = 0.015       # bearing/windage as fraction of P_out


@dataclass
class DesignParams:
    """A concrete design point (chosen by the optimizer, or forced by user)."""

    poles: int = 8
    coils: int = 6
    layers: int = 4
    trace_w_mm: float = 0.5
    space_mm: float = 0.2
    r_coil_in_mm: float = 22.0
    r_coil_out_mm: float = 50.0
    turns_per_layer: Optional[int] = None   # None -> max that fits
    coil_fill: float = 0.92                 # coil wedge angular fill factor
    ring_trace_w_mm: float = 1.0            # interconnect ring/spoke width
    parallel_paths: int = 1                 # parallel winding paths per phase

    def validate(self, fab: FabLimits) -> None:
        from .winding import validate_combo, valid_parallel_counts
        validate_combo(self.coils, self.poles)
        if self.parallel_paths not in valid_parallel_counts(self.coils,
                                                            self.poles):
            raise ValueError(
                f"{self.parallel_paths} parallel paths invalid for "
                f"{self.coils}/{self.poles} (allowed: "
                f"{valid_parallel_counts(self.coils, self.poles)}); unequal "
                f"path EMFs would drive circulating currents")
        if self.layers % 2:
            raise ValueError("layers must be even")
        if self.layers > fab.layers:
            raise ValueError("design layers exceed fab limit")
        if self.trace_w_mm < fab.min_trace_mm - 1e-9:
            raise ValueError("trace width below fab minimum")
        if self.space_mm < fab.min_space_mm - 1e-9:
            raise ValueError("spacing below fab minimum")
        if self.r_coil_out_mm <= self.r_coil_in_mm:
            raise ValueError("r_coil_out must exceed r_coil_in")


@dataclass
class Spec:
    requirements: Requirements = field(default_factory=Requirements)
    envelope: Envelope = field(default_factory=Envelope)
    magnets: MagnetSpec = field(default_factory=MagnetSpec)
    fab: FabLimits = field(default_factory=FabLimits)
    design: Optional[DesignParams] = None   # None -> optimizer chooses
    name: str = "motor"

    def validate(self) -> None:
        self.fab.validate()
        self.magnets.validate()
        if self.design is not None:
            self.design.validate(self.fab)

    def to_dict(self) -> dict:
        return asdict(self)


_SECTIONS = {
    "requirements": Requirements,
    "envelope": Envelope,
    "magnets": MagnetSpec,
    "fab": FabLimits,
    "design": DesignParams,
}


def spec_from_dict(d: dict) -> Spec:
    kw = {}
    for key, cls in _SECTIONS.items():
        if key in d and d[key] is not None:
            unknown = set(d[key]) - set(cls.__dataclass_fields__)
            if unknown:
                raise ValueError(f"unknown fields in '{key}': {sorted(unknown)}")
            kw[key] = cls(**d[key])
    if "name" in d:
        kw["name"] = d["name"]
    spec = Spec(**kw)
    spec.validate()
    return spec


def load_spec(path: str) -> Spec:
    with open(path, "r", encoding="utf-8") as f:
        return spec_from_dict(yaml.safe_load(f) or {})


def dump_spec(spec: Spec, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(spec.to_dict(), f, sort_keys=False)
