"""Peak-preserving Perona–Malik Anisotropic Diffusion for ultrasonic B/C/S-Scan heatmaps.

Smooths background grain/speckle noise along iso-intensity contours while preserving
sharp defect boundaries and guaranteeing that the highest ultrasonic echo peaks are
never attenuated. Raw A-Scan waveforms and Gate A/B measurements remain completely untouched.
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter, minimum_filter


def anisotropic_diffusion_peak_preserving(
    image: np.ndarray,
    *,
    n_iter: int = 6,
    kappa: float | None = 14.0,
    gamma: float = 0.15,
    peak_protect_floor: float | None = 15.0,
    is_bipolar: bool = False,
) -> np.ndarray:
    """Apply 8-neighbor Perona–Malik anisotropic diffusion with strict local-peak preservation.

    Args:
        image: 2D array (e.g. C-Scan, B-Scan, or S-Scan) possibly containing NaN outside valid regions.
        n_iter: Number of PDE diffusion iterations (4–8 gives clean OmniPC-style video smoothing).
        kappa: Edge-stopping gradient threshold; if None, adapts to 14% of valid dynamic range.
        gamma: Time step (<= 0.166 for 8-neighbor stability with 0.5 diagonal weighting).
        peak_protect_floor: Minimum amplitude for 3x3 local peak preservation (if None, 15% of max).
        is_bipolar: True for signed RF/TOFD data (protects both positive maxima and negative minima).

    Returns:
        Smoothed float32 copy of `image` preserving NaN masks and local/global peak amplitudes.
    """
    arr = np.asarray(image, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 2 or n_iter <= 0:
        return arr.copy()

    valid = np.isfinite(arr)
    if not np.any(valid):
        return arr.copy()

    orig_valid_vals = arr[valid]
    if is_bipolar:
        dyn = float(np.percentile(np.abs(orig_valid_vals), 99))
    else:
        lo_p = float(np.percentile(orig_valid_vals, 5))
        hi_p = float(np.percentile(orig_valid_vals, 99))
        dyn = max(hi_p - lo_p, float(orig_valid_vals.max()) - float(orig_valid_vals.min()))

    if dyn <= 1e-6:
        return arr.copy()

    eff_kappa = float(kappa) if kappa is not None else max(1e-3, 0.14 * dyn)
    inv_k2 = np.float32(1.0 / max(eff_kappa * eff_kappa, 1e-8))
    dt = np.float32(min(max(gamma, 0.01), 0.16))
    diag_w = np.float32(0.5)

    # Zero-filled working copy; NaN boundaries enforce zero-flux via valid neighbor masks
    u = np.where(valid, arr, np.float32(0.0)).astype(np.float32, copy=True)

    # Precompute neighbor validity masks (zero flux across NaN / outside-fan borders)
    v_n = valid[:-1, :] & valid[1:, :]
    v_w = valid[:, :-1] & valid[:, 1:]
    v_nw = valid[:-1, :-1] & valid[1:, 1:]
    v_ne = valid[:-1, 1:] & valid[1:, :-1]

    for _ in range(n_iter):
        # Cardinal gradients & Perona-Malik exponential conductance g(d) = exp(-(d/kappa)^2)
        d_ns = u[1:, :] - u[:-1, :]
        f_ns = d_ns * np.exp(-(d_ns * d_ns) * inv_k2)
        f_ns = np.where(v_n, f_ns, np.float32(0.0))

        d_ew = u[:, 1:] - u[:, :-1]
        f_ew = d_ew * np.exp(-(d_ew * d_ew) * inv_k2)
        f_ew = np.where(v_w, f_ew, np.float32(0.0))

        # Diagonal gradients (weighted by 0.5 for rotational isotropy on angled S-Scan fans)
        d_nw_se = u[1:, 1:] - u[:-1, :-1]
        f_nw_se = diag_w * d_nw_se * np.exp(-(d_nw_se * d_nw_se) * inv_k2)
        f_nw_se = np.where(v_nw, f_nw_se, np.float32(0.0))

        d_ne_sw = u[1:, :-1] - u[:-1, 1:]
        f_ne_sw = diag_w * d_ne_sw * np.exp(-(d_ne_sw * d_ne_sw) * inv_k2)
        f_ne_sw = np.where(v_ne, f_ne_sw, np.float32(0.0))

        # Accumulate divergence cleanly into update buffer
        div = np.zeros_like(u)
        div[:-1, :] += f_ns
        div[1:, :] -= f_ns
        div[:, :-1] += f_ew
        div[:, 1:] -= f_ew
        div[:-1, :-1] += f_nw_se
        div[1:, 1:] -= f_nw_se
        div[:-1, 1:] += f_ne_sw
        div[1:, :-1] -= f_ne_sw

        u += dt * div

    # Strict Peak Preservation: ensure local & global ultrasonic echo peaks are never attenuated
    if is_bipolar:
        max_abs = float(np.max(np.abs(orig_valid_vals)))
        floor_val = float(peak_protect_floor) if peak_protect_floor is not None else 0.15 * max_abs
        pos_fill = np.where(valid, arr, -np.inf)
        neg_fill = np.where(valid, arr, np.inf)
        loc_max = maximum_filter(pos_fill, size=3, mode="nearest")
        loc_min = minimum_filter(neg_fill, size=3, mode="nearest")
        is_pos_peak = valid & (arr >= loc_max - 1e-6) & (arr >= floor_val)
        is_neg_peak = valid & (arr <= loc_min + 1e-6) & (arr <= -floor_val)
        u = np.where(is_pos_peak, np.maximum(u, arr), u)
        u = np.where(is_neg_peak, np.minimum(u, arr), u)
    else:
        g_max = float(np.max(orig_valid_vals))
        floor_val = float(peak_protect_floor) if peak_protect_floor is not None else 0.15 * g_max
        pos_fill = np.where(valid, arr, -np.inf)
        loc_max = maximum_filter(pos_fill, size=3, mode="nearest")
        is_peak = valid & (
            ((arr >= loc_max - 1e-6) & (arr >= floor_val))
            | ((g_max > 0.0) & (arr >= 0.95 * g_max))
        )
        u = np.where(is_peak, np.maximum(u, arr), u)

    return np.where(valid, u, np.nan).astype(np.float32)
