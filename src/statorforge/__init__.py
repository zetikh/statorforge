"""StatorForge: open PCB stator motor CAD.

Spec in -> optimized axial-flux PCB stator design + performance datasheet
+ manufacture-ready Gerber/Excellon files out.
"""

__version__ = "0.2.0"

from .spec import (  # noqa: F401
    FabLimits,
    MagnetSpec,
    Envelope,
    Requirements,
    DesignParams,
    Spec,
    load_spec,
)
