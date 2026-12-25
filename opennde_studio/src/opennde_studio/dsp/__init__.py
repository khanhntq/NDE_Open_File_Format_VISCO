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
from .interpolation import (
    DEFAULT_SMOOTH_MODEL,
    SMOOTH_MODEL_BSPLINE,
    SMOOTH_MODEL_CATMULL_ROM,
    VALID_SMOOTH_MODELS,
    catmull_rom_weights,
    compute_viewport_resample_grid,
    normalize_smooth_model,
    resample_2d_bicubic,
    sample_2d_curvilinear_bicubic,
    sigg_hadwiger_weights,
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
    "DEFAULT_SMOOTH_MODEL",
    "PALETTE_REGISTRY",
    "SMOOTH_MODEL_BSPLINE",
    "SMOOTH_MODEL_CATMULL_ROM",
    "VALID_SMOOTH_MODELS",
    "BScanResult",
    "CScanResult",
    "OmniPcReadout",
    "SScanImage",
    "SScanReconstructor",
    "WeldOverlayGeometry",
    "anisotropic_diffusion_peak_preserving",
    "apply_gain_offset_raw",
    "catmull_rom_weights",
    "composite_bscan_results",
    "composite_sscan_images",
    "compute_bscan_result",
    "compute_bscan_scaled",
    "compute_cscan_chunked",
    "compute_cscan_index_bounds",
    "compute_gate_readout",
    "compute_viewport_resample_grid",
    "compute_weld_overlay",
    "decode_status_flags",
    "fold_depth",
    "get_lut",
    "get_pg_colormap",
    "is_light_palette",
    "normalize_smooth_model",
    "resample_2d_bicubic",
    "sample_2d_curvilinear_bicubic",
    "scale_values",
    "sigg_hadwiger_weights",
    "skew_flips_v_axis",
    "skew_sign_for_angle",
]
