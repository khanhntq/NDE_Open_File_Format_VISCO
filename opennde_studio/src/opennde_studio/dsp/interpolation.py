"""High-speed 2D bicubic interpolation models for anti-aliased & deep-zoom ultrasonic views.

Provides two selectable interpolation models for C-Scan, B-Scan, and Polar/Cartesian S-Scan:

1. ``catmull_rom_clamped`` — **Bicubic Catmull-Rom (tau = 0.5) with 4-neighbor [min, max] clamp**:
   Exact interpolating bicubic spline (zero peak attenuation at sample centers) strictly clamped
   to the ``[min, max]`` range of the 4 enclosing cell neighbors ``(i, j), (i+1, j), (i, j+1),
   (i+1, j+1)`` to mathematically block Gibbs ringing / overshoot / false halos ("viền giả").

2. ``bspline_sigg_hadwiger`` — **Fast Bicubic B-Spline (Sigg & Hadwiger, GPU Gems 2 Ch. 20)**:
   Exact cubic B-spline factorized into weighted linear / 4-bilinear-tap fetches using Sigg &
   Hadwiger's ``(g0, g1, h0, h1)`` formulation. Strictly non-negative convex weights guarantee
   C2-smooth anti-aliasing with zero overshoot and zero ringing.

Both models preserve ``NaN`` dropout / outside-fan boundaries cleanly without border darkening
and operate over viewport-adaptive sub-regions so deep zooming (5x–100x) stays smooth at
interactive frame rates. Raw A-Scan waveforms and Gate A/B readouts are never altered.
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import distance_transform_edt

SMOOTH_MODEL_CATMULL_ROM = "catmull_rom_clamped"
SMOOTH_MODEL_BSPLINE = "bspline_sigg_hadwiger"
DEFAULT_SMOOTH_MODEL = SMOOTH_MODEL_CATMULL_ROM
VALID_SMOOTH_MODELS: tuple[str, str] = (
    SMOOTH_MODEL_CATMULL_ROM,
    SMOOTH_MODEL_BSPLINE,
)


def normalize_smooth_model(model: str | None) -> str:
    """Return a validated smooth interpolation model identifier."""
    if model in VALID_SMOOTH_MODELS:
        return str(model)
    return DEFAULT_SMOOTH_MODEL


def sigg_hadwiger_weights(
    alpha: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute Sigg & Hadwiger (GPU Gems 2, Ch. 20) fast cubic B-spline fetch parameters.

    For fractional offset ``alpha in [0, 1]`` relative to integer base ``i = floor(x)``:
        ``BSpline(i + alpha) = g0 * L(i + h0) + g1 * L(i + h1)``
    where ``L(t)`` is standard linear interpolation on the source samples.

    Returns:
        ``(g0, g1, h0, h1)`` as float64 arrays matching ``alpha.shape``, with ``g0 + g1 == 1``,
        ``g0, g1 >= 1/6 > 0``, ``h0 in [-1, 0]``, and ``h1 in [+1, +2]``.
    """
    a = np.clip(np.asarray(alpha, dtype=np.float64), 0.0, 1.0)
    a2 = a * a
    a3 = a2 * a
    oma = 1.0 - a

    w0 = (1.0 / 6.0) * (oma * oma * oma)
    w1 = (1.0 / 6.0) * (3.0 * a3 - 6.0 * a2 + 4.0)
    w2 = (1.0 / 6.0) * (-3.0 * a3 + 3.0 * a2 + 3.0 * a + 1.0)
    w3 = (1.0 / 6.0) * a3

    g0 = w0 + w1
    g1 = w2 + w3
    h0 = -1.0 + (w1 / g0)
    h1 = 1.0 + (w3 / g1)
    return g0, g1, h0, h1


def catmull_rom_weights(
    alpha: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute standard tau = 0.5 cubic Catmull-Rom basis weights at offsets {-1, 0, +1, +2}."""
    a = np.clip(np.asarray(alpha, dtype=np.float64), 0.0, 1.0)
    a2 = a * a
    a3 = a2 * a
    c0 = 0.5 * (-a + 2.0 * a2 - a3)
    c1 = 0.5 * (2.0 - 5.0 * a2 + 3.0 * a3)
    c2 = 0.5 * (a + 4.0 * a2 - 3.0 * a3)
    c3 = 0.5 * (-a2 + a3)
    return c0, c1, c2, c3


def _fill_nans_nearest(arr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Fill NaN entries with the nearest finite value so outer cubic taps never bleed zeros."""
    _, indices = distance_transform_edt(~valid, return_indices=True)
    return arr[indices[0], indices[1]]


def _linear_sample_1d_axis(arr: np.ndarray, coords: np.ndarray, axis: int) -> np.ndarray:
    """Evaluate 1D clamp-to-edge linear interpolation along axis 0 or axis 1."""
    n = arr.shape[axis]
    c = np.clip(coords, 0.0, float(n - 1))
    i0 = np.floor(c).astype(np.int32)
    i1 = np.minimum(i0 + 1, n - 1)
    f = (c - i0).astype(np.float32)
    omf = np.float32(1.0) - f
    if axis == 0:
        return omf[:, None] * arr[i0, :] + f[:, None] * arr[i1, :]
    return omf[None, :] * arr[:, i0] + f[None, :] * arr[:, i1]


def _bspline_sigg_hadwiger_1d_axis(arr: np.ndarray, coords: np.ndarray, axis: int) -> np.ndarray:
    """Evaluate exact 1D Sigg & Hadwiger cubic B-spline via 2 linear fetches along an axis."""
    n = arr.shape[axis]
    c = np.clip(coords, 0.0, float(n - 1))
    base = np.floor(c)
    alpha = c - base
    g0, g1, h0, h1 = sigg_hadwiger_weights(alpha)
    t0 = _linear_sample_1d_axis(arr, base + h0, axis=axis)
    t1 = _linear_sample_1d_axis(arr, base + h1, axis=axis)
    g0_f = g0.astype(np.float32)
    g1_f = g1.astype(np.float32)
    if axis == 0:
        return g0_f[:, None] * t0 + g1_f[:, None] * t1
    return g0_f[None, :] * t0 + g1_f[None, :] * t1


def _catmull_rom_1d_axis(arr: np.ndarray, coords: np.ndarray, axis: int) -> np.ndarray:
    """Evaluate 1D clamp-to-edge Catmull-Rom cubic interpolation along axis 0 or axis 1."""
    n = arr.shape[axis]
    c = np.clip(coords, 0.0, float(n - 1))
    i0 = np.floor(c).astype(np.int32)
    alpha = c - i0
    c0, c1, c2, c3 = catmull_rom_weights(alpha)

    im1 = np.maximum(i0 - 1, 0)
    i1 = np.minimum(i0 + 1, n - 1)
    i2 = np.minimum(i0 + 2, n - 1)

    w0 = c0.astype(np.float32)
    w1 = c1.astype(np.float32)
    w2 = c2.astype(np.float32)
    w3 = c3.astype(np.float32)

    if axis == 0:
        return (
            w0[:, None] * arr[im1, :]
            + w1[:, None] * arr[i0, :]
            + w2[:, None] * arr[i1, :]
            + w3[:, None] * arr[i2, :]
        )
    return (
        w0[None, :] * arr[:, im1]
        + w1[None, :] * arr[:, i0]
        + w2[None, :] * arr[:, i1]
        + w3[None, :] * arr[:, i2]
    )


def resample_2d_bicubic(
    image: np.ndarray,
    u_coords: np.ndarray,
    v_coords: np.ndarray,
    *,
    method: str = DEFAULT_SMOOTH_MODEL,
) -> np.ndarray:
    """Resample a 2D image onto separable continuous coordinates ``(u_coords, v_coords)``.

    Args:
        image: Source 2D array of shape ``(nx, ny)``, possibly containing ``NaN`` dropouts.
        u_coords: 1D float coordinates along axis 0 in ``[0, nx - 1]`` (length ``out_x``).
        v_coords: 1D float coordinates along axis 1 in ``[0, ny - 1]`` (length ``out_y``).
        method: ``"catmull_rom_clamped"`` or ``"bspline_sigg_hadwiger"``.

    Returns:
        Resampled float32 array of shape ``(len(u_coords), len(v_coords))``.
    """
    arr = np.asarray(image, dtype=np.float32)
    u = np.asarray(u_coords, dtype=np.float64)
    v = np.asarray(v_coords, dtype=np.float64)
    out_shape = (u.size, v.size)
    if arr.ndim != 2 or arr.size == 0 or u.size == 0 or v.size == 0:
        return np.full(out_shape, np.nan, dtype=np.float32)

    nx, ny = arr.shape
    u_c = np.clip(u, 0.0, float(nx - 1))
    v_c = np.clip(v, 0.0, float(ny - 1))

    valid = np.isfinite(arr)
    if not np.any(valid):
        return np.full(out_shape, np.nan, dtype=np.float32)
    has_nan = not bool(np.all(valid))

    mode = normalize_smooth_model(method)

    if mode == SMOOTH_MODEL_BSPLINE:
        if not has_nan:
            tmp = _bspline_sigg_hadwiger_1d_axis(arr, u_c, axis=0)
            out = _bspline_sigg_hadwiger_1d_axis(tmp, v_c, axis=1)
            return out.astype(np.float32, copy=False)

        # Premultiplied validity weighting: zero dark bleeding at NaN edges, strictly convex!
        val_zero = np.where(valid, arr, np.float32(0.0))
        msk = valid.astype(np.float32)
        num = _bspline_sigg_hadwiger_1d_axis(
            _bspline_sigg_hadwiger_1d_axis(val_zero, u_c, axis=0), v_c, axis=1
        )
        den = _bspline_sigg_hadwiger_1d_axis(
            _bspline_sigg_hadwiger_1d_axis(msk, u_c, axis=0), v_c, axis=1
        )
        with np.errstate(divide="ignore", invalid="ignore"):
            out = np.where(den > 1e-6, num / den, np.nan).astype(np.float32)
    else:
        src = _fill_nans_nearest(arr, valid) if has_nan else arr
        tmp = _catmull_rom_1d_axis(src, u_c, axis=0)
        raw_cr = _catmull_rom_1d_axis(tmp, v_c, axis=1)

        # Strict 4-neighbor enclosing cell [min, max] clamp blocking ringing / false halos
        i0 = np.floor(u_c).astype(np.int32)
        i1 = np.minimum(i0 + 1, nx - 1)
        j0 = np.floor(v_c).astype(np.int32)
        j1 = np.minimum(j0 + 1, ny - 1)

        row_min = np.fmin(arr[i0, :], arr[i1, :])
        row_max = np.fmax(arr[i0, :], arr[i1, :])
        cell_min = np.fmin(row_min[:, j0], row_min[:, j1])
        cell_max = np.fmax(row_max[:, j0], row_max[:, j1])
        out = np.clip(raw_cr, cell_min, cell_max).astype(np.float32)

    if has_nan:
        nu = np.clip(np.rint(u_c).astype(np.int32), 0, nx - 1)
        nv = np.clip(np.rint(v_c).astype(np.int32), 0, ny - 1)
        out = np.where(valid[nu[:, None], nv[None, :]], out, np.nan).astype(np.float32)

    return out


def _bilinear_fetch_2d(arr: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Evaluate clamp-to-edge 2D bilinear fetch at 1D paired coordinate arrays ``(u, v)``."""
    nx, ny = arr.shape
    uc = np.clip(u, 0.0, float(nx - 1))
    vc = np.clip(v, 0.0, float(ny - 1))

    i0 = np.floor(uc).astype(np.int32)
    i1 = np.minimum(i0 + 1, nx - 1)
    j0 = np.floor(vc).astype(np.int32)
    j1 = np.minimum(j0 + 1, ny - 1)

    fu = (uc - i0).astype(np.float32)
    fv = (vc - j0).astype(np.float32)
    omu = np.float32(1.0) - fu
    omv = np.float32(1.0) - fv

    return (
        omu * (omv * arr[i0, j0] + fv * arr[i0, j1])
        + fu * (omv * arr[i1, j0] + fv * arr[i1, j1])
    )


def sample_2d_curvilinear_bicubic(
    image: np.ndarray,
    u_coords: np.ndarray,
    v_coords: np.ndarray,
    valid_mask: np.ndarray | None = None,
    *,
    method: str = DEFAULT_SMOOTH_MODEL,
) -> np.ndarray:
    """Sample a 2D source array at arbitrary paired curvilinear coordinates ``(u_coords, v_coords)``.

    Uses:
      - Exact **4-bilinear-fetch Sigg & Hadwiger** cubic B-spline for ``bspline_sigg_hadwiger``.
      - Exact **4x4 Catmull-Rom + 4-neighbor [min, max] clamp** for ``catmull_rom_clamped``.

    Args:
        image: Source 2D array ``(nx, ny)``.
        u_coords: Arbitrary-shape array of continuous axis-0 coordinates.
        v_coords: Same-shape array of continuous axis-1 coordinates.
        valid_mask: Optional boolean mask; output is ``NaN`` wherever False.
        method: ``"catmull_rom_clamped"`` or ``"bspline_sigg_hadwiger"``.
    """
    arr = np.asarray(image, dtype=np.float32)
    u_arr = np.asarray(u_coords, dtype=np.float64)
    v_arr = np.asarray(v_coords, dtype=np.float64)
    out = np.full(u_arr.shape, np.nan, dtype=np.float32)
    if arr.ndim != 2 or arr.size == 0 or u_arr.size == 0:
        return out

    if valid_mask is None:
        vmask = np.isfinite(u_arr) & np.isfinite(v_arr)
    else:
        vmask = np.asarray(valid_mask, dtype=bool) & np.isfinite(u_arr) & np.isfinite(v_arr)

    if not np.any(vmask):
        return out

    nx, ny = arr.shape
    u = np.clip(u_arr[vmask], 0.0, float(nx - 1))
    v = np.clip(v_arr[vmask], 0.0, float(ny - 1))

    src_valid = np.isfinite(arr)
    if not np.any(src_valid):
        return out
    has_nan = not bool(np.all(src_valid))
    mode = normalize_smooth_model(method)

    if mode == SMOOTH_MODEL_BSPLINE:
        bu = np.floor(u)
        bv = np.floor(v)
        g0u, g1u, h0u, h1u = sigg_hadwiger_weights(u - bu)
        g0v, g1v, h0v, h1v = sigg_hadwiger_weights(v - bv)

        u0, u1 = bu + h0u, bu + h1u
        v0, v1 = bv + h0v, bv + h1v
        g0u_f = g0u.astype(np.float32)
        g1u_f = g1u.astype(np.float32)
        g0v_f = g0v.astype(np.float32)
        g1v_f = g1v.astype(np.float32)

        if not has_nan:
            s00 = _bilinear_fetch_2d(arr, u0, v0)
            s01 = _bilinear_fetch_2d(arr, u0, v1)
            s10 = _bilinear_fetch_2d(arr, u1, v0)
            s11 = _bilinear_fetch_2d(arr, u1, v1)
            vals = g0u_f * (g0v_f * s00 + g1v_f * s01) + g1u_f * (g0v_f * s10 + g1v_f * s11)
        else:
            val_zero = np.where(src_valid, arr, np.float32(0.0))
            msk = src_valid.astype(np.float32)
            num = (
                g0u_f
                * (
                    g0v_f * _bilinear_fetch_2d(val_zero, u0, v0)
                    + g1v_f * _bilinear_fetch_2d(val_zero, u0, v1)
                )
                + g1u_f
                * (
                    g0v_f * _bilinear_fetch_2d(val_zero, u1, v0)
                    + g1v_f * _bilinear_fetch_2d(val_zero, u1, v1)
                )
            )
            den = (
                g0u_f
                * (
                    g0v_f * _bilinear_fetch_2d(msk, u0, v0)
                    + g1v_f * _bilinear_fetch_2d(msk, u0, v1)
                )
                + g1u_f
                * (
                    g0v_f * _bilinear_fetch_2d(msk, u1, v0)
                    + g1v_f * _bilinear_fetch_2d(msk, u1, v1)
                )
            )
            with np.errstate(divide="ignore", invalid="ignore"):
                vals = np.where(den > 1e-6, num / den, np.nan).astype(np.float32)
    else:
        src = _fill_nans_nearest(arr, src_valid) if has_nan else arr

        i0 = np.floor(u).astype(np.int32)
        j0 = np.floor(v).astype(np.int32)
        cu0, cu1, cu2, cu3 = catmull_rom_weights(u - i0)
        cv0, cv1, cv2, cv3 = catmull_rom_weights(v - j0)

        iu = (
            np.maximum(i0 - 1, 0),
            i0,
            np.minimum(i0 + 1, nx - 1),
            np.minimum(i0 + 2, nx - 1),
        )
        iv = (
            np.maximum(j0 - 1, 0),
            j0,
            np.minimum(j0 + 1, ny - 1),
            np.minimum(j0 + 2, ny - 1),
        )
        wu = (
            cu0.astype(np.float32),
            cu1.astype(np.float32),
            cu2.astype(np.float32),
            cu3.astype(np.float32),
        )
        wv = (
            cv0.astype(np.float32),
            cv1.astype(np.float32),
            cv2.astype(np.float32),
            cv3.astype(np.float32),
        )

        acc = np.zeros(u.size, dtype=np.float32)
        for ku, wk_u in zip(iu, wu):
            row_acc = (
                wv[0] * src[ku, iv[0]]
                + wv[1] * src[ku, iv[1]]
                + wv[2] * src[ku, iv[2]]
                + wv[3] * src[ku, iv[3]]
            )
            acc += wk_u * row_acc

        # Strict 4-neighbor enclosing cell [min, max] clamp
        p00 = arr[iu[1], iv[1]]
        p01 = arr[iu[1], iv[2]]
        p10 = arr[iu[2], iv[1]]
        p11 = arr[iu[2], iv[2]]
        cell_min = np.fmin(np.fmin(p00, p01), np.fmin(p10, p11))
        cell_max = np.fmax(np.fmax(p00, p01), np.fmax(p10, p11))
        vals = np.clip(acc, cell_min, cell_max).astype(np.float32)

    if has_nan:
        nu = np.clip(np.rint(u).astype(np.int32), 0, nx - 1)
        nv = np.clip(np.rint(v).astype(np.int32), 0, ny - 1)
        vals = np.where(src_valid[nu, nv], vals, np.nan).astype(np.float32)

    out[vmask] = vals
    return out


def sample_1d_per_beam_cubic(
    scaled_beams: np.ndarray,
    beam_indices: np.ndarray,
    s_frac: np.ndarray,
    *,
    method: str = DEFAULT_SMOOTH_MODEL,
) -> np.ndarray:
    """Evaluate 1D cubic interpolation along sample axis independently per beam (for varying wedge delays)."""
    n_samples = scaled_beams.shape[1]
    sc = np.clip(s_frac, 0.0, float(n_samples - 1))
    mode = normalize_smooth_model(method)

    if mode == SMOOTH_MODEL_BSPLINE:
        base = np.floor(sc)
        g0, g1, h0, h1 = sigg_hadwiger_weights(sc - base)

        c0 = np.clip(base + h0, 0.0, float(n_samples - 1))
        j0a = np.floor(c0).astype(np.int32)
        j1a = np.minimum(j0a + 1, n_samples - 1)
        fa = (c0 - j0a).astype(np.float32)
        l0 = (np.float32(1.0) - fa) * scaled_beams[beam_indices, j0a] + fa * scaled_beams[beam_indices, j1a]

        c1 = np.clip(base + h1, 0.0, float(n_samples - 1))
        j0b = np.floor(c1).astype(np.int32)
        j1b = np.minimum(j0b + 1, n_samples - 1)
        fb = (c1 - j0b).astype(np.float32)
        l1 = (np.float32(1.0) - fb) * scaled_beams[beam_indices, j0b] + fb * scaled_beams[beam_indices, j1b]

        return (g0.astype(np.float32) * l0 + g1.astype(np.float32) * l1).astype(np.float32)

    j0 = np.floor(sc).astype(np.int32)
    c0, c1, c2, c3 = catmull_rom_weights(sc - j0)
    jm1 = np.maximum(j0 - 1, 0)
    j1 = np.minimum(j0 + 1, n_samples - 1)
    j2 = np.minimum(j0 + 2, n_samples - 1)
    return (
        c0.astype(np.float32) * scaled_beams[beam_indices, jm1]
        + c1.astype(np.float32) * scaled_beams[beam_indices, j0]
        + c2.astype(np.float32) * scaled_beams[beam_indices, j1]
        + c3.astype(np.float32) * scaled_beams[beam_indices, j2]
    ).astype(np.float32)


def _choose_axis_samples(
    src_n: int,
    sub_span: float,
    full_span: float,
    target_px: int,
    max_dim: int,
    *,
    is_full_axis: bool,
) -> int:
    """Choose crisp output sample count along one axis.

    When displaying the full axis and ``src_n <= max_dim``, selects an odd integer multiple
    ``(2m + 1) * src_n`` so cell-center coordinates hit every original sample center at
    ``alpha = 0`` (exact 0% peak attenuation for interpolating splines!). When deeply zoomed,
    allocates full screen pixel density across the visible sub-region.
    """
    if src_n <= 1:
        return max(1, min(target_px, max_dim))

    if is_full_axis:
        if src_n >= max_dim:
            return max_dim
        if src_n >= target_px:
            return src_n
        max_k = max(1, max_dim // src_n)
        ideal_k = max(1, int(round(target_px / src_n)))
        # Prefer odd multiplier k = 2m + 1 so original pixel centers align at exact integer u
        k = ideal_k if (ideal_k % 2 == 1) else (ideal_k + 1)
        if k > max_k:
            k = max_k if (max_k % 2 == 1) else max(1, max_k - 1)
        return max(src_n, min(k * src_n, max_dim))

    visible_src = max(1.0, src_n * (sub_span / max(full_span, 1e-12)))
    desired = max(target_px, int(np.ceil(visible_src)))
    return int(np.clip(desired, 32, max_dim))


def compute_viewport_resample_grid(
    full_bounds: tuple[float, float, float, float],
    view_bounds: tuple[float, float, float, float] | None,
    src_shape: tuple[int, int],
    widget_px: tuple[int, int],
    *,
    max_dim: tuple[int, int] = (800, 640),
    margin_frac: float = 0.04,
) -> tuple[np.ndarray, np.ndarray, tuple[float, float, float, float]] | None:
    """Compute viewport-adaptive resampling coordinates ``(u_coords, v_coords, sub_bounds)``.

    Args:
        full_bounds: ``(x0, x1, y0, y1)`` full physical extent of the source image.
        view_bounds: ``(vx0, vx1, vy0, vy1)`` visible ViewBox bounds, or None for full view.
        src_shape: ``(nx, ny)`` shape of source array.
        widget_px: ``(w_px, h_px)`` current canvas pixel size.
        max_dim: ``(max_x, max_y)`` upper cap for responsive interactive rendering.
        margin_frac: Small fractional overscan margin on zoomed sub-regions for smooth panning.

    Returns:
        ``(u_coords, v_coords, (sx0, sx1, sy0, sy1))``, or ``None`` if viewport is outside data.
    """
    x0, x1, y0, y1 = full_bounds
    nx, ny = src_shape
    full_w = x1 - x0
    full_h = y1 - y0
    if nx <= 0 or ny <= 0 or full_w <= 1e-12 or full_h <= 1e-12:
        return None

    w_px = int(np.clip(widget_px[0] if widget_px[0] > 16 else 560, 128, max_dim[0]))
    h_px = int(np.clip(widget_px[1] if widget_px[1] > 16 else 360, 128, max_dim[1]))

    if view_bounds is None:
        sx0, sx1, sy0, sy1 = x0, x1, y0, y1
    else:
        vx0, vx1 = min(view_bounds[0], view_bounds[1]), max(view_bounds[0], view_bounds[1])
        vy0, vy1 = min(view_bounds[2], view_bounds[3]), max(view_bounds[2], view_bounds[3])
        pad_x = (vx1 - vx0) * margin_frac
        pad_y = (vy1 - vy0) * margin_frac
        sx0 = max(x0, vx0 - pad_x)
        sx1 = min(x1, vx1 + pad_x)
        sy0 = max(y0, vy0 - pad_y)
        sy1 = min(y1, vy1 + pad_y)
        if sx1 - sx0 <= 1e-9 or sy1 - sy0 <= 1e-9:
            return None

    is_full_x = (sx0 <= x0 + 1e-9 * full_w) and (sx1 >= x1 - 1e-9 * full_w)
    is_full_y = (sy0 <= y0 + 1e-9 * full_h) and (sy1 >= y1 - 1e-9 * full_h)

    out_nx = _choose_axis_samples(
        nx, sx1 - sx0, full_w, w_px, max_dim[0], is_full_axis=is_full_x
    )
    out_ny = _choose_axis_samples(
        ny, sy1 - sy0, full_h, h_px, max_dim[1], is_full_axis=is_full_y
    )

    dx = full_w / nx
    dy = full_h / ny
    out_dx = (sx1 - sx0) / out_nx
    out_dy = (sy1 - sy0) / out_ny

    x_centers = sx0 + (np.arange(out_nx, dtype=np.float64) + 0.5) * out_dx
    y_centers = sy0 + (np.arange(out_ny, dtype=np.float64) + 0.5) * out_dy

    u_coords = (x_centers - x0) / dx - 0.5
    v_coords = (y_centers - y0) / dy - 0.5
    return u_coords, v_coords, (sx0, sx1, sy0, sy1)
