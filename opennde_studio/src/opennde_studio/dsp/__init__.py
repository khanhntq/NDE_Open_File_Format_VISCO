"""DSP subpackage for scaling, colormaps, gates/C-Scan, S-Scan reconstruction, and weld overlay."""

from .colormaps import PALETTE_REGISTRY, get_lut, get_pg_colormap, is_light_palette
from .gates import (
    BScanResult,
    CScanResult,
    composite_bscan_results,
    compute_bscan_result,
    compute_bscan_scaled,
    compute_cscan_chunked,
    compute_cscan_index_bounds,
)
from .scaling import (
    OmniPcReadout,
    apply_gain_offset_raw,
    compute_gate_readout,
    decode_status_flags,
    fold_depth,
    scale_values,
)
from .smoothing import anisotropic_diffusion_peak_preserving
from .sscan_reconstruct import (
    SScanImage,
    SScanReconstructor,
    composite_sscan_images,
    skew_flips_v_axis,
    skew_sign_for_angle,
)
from .weld_overlay import WeldOverlayGeometry, compute_weld_overlay

__all__ = [
    "PALETTE_REGISTRY",
    "BScanResult",
    "CScanResult",
    "OmniPcReadout",
    "SScanImage",
    "SScanReconstructor",
    "WeldOverlayGeometry",
    "anisotropic_diffusion_peak_preserving",
    "apply_gain_offset_raw",
    "composite_bscan_results",
    "composite_sscan_images",
    "compute_bscan_result",
    "compute_bscan_scaled",
    "compute_cscan_chunked",
    "compute_cscan_index_bounds",
    "compute_gate_readout",
    "compute_weld_overlay",
    "decode_status_flags",
    "fold_depth",
    "get_lut",
    "get_pg_colormap",
    "is_light_palette",
    "scale_values",
    "skew_flips_v_axis",
    "skew_sign_for_angle",
]
