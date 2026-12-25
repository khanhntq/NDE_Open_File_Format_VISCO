"""Chunked C-Scan (Amplitude Peak & TOF/Depth) and TrueDepth Merged B-Scan DSP engine.

Supports Sectorial PAUT, Linear PAUT (constant refracted angle stepped along V/U),
4D Raster Linear PAUT, Conventional UT, and bipolar RF/TOFD datasets.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opennde_studio.dsp.scaling import decode_status_flags, scale_values
from opennde_studio.dsp.sscan_reconstruct import skew_sign_for_angle
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import BeamInfo, DatasetInfo, GateInfo, GroupInfo


@dataclass(slots=True)
class CScanResult:
    """Computed 2D C-Scan image with physical coordinate bounds."""

    peak_amp_pct: np.ndarray  # Shape (n_scan, n_secondary)
    peak_tof_us: np.ndarray  # Shape (n_scan, n_secondary)
    has_data_mask: np.ndarray  # Shape (n_scan, n_secondary), bool
    scan_coords_mm: np.ndarray  # Length n_scan
    secondary_coords: np.ndarray  # Angles (deg) for Uncorrected Sectorial, or Index V (mm) for Linear/Corrected
    secondary_label: str  # e.g. "Beam Angle (°)" or "Index V — Weld Center = 0 (mm)"
    secondary_axis_kind: str = "angle"  # "angle" | "v_mm" | "corrected_v_mm" | "u_mm" | "beam_index" | "channel"
    is_corrected: bool = False
    sec_to_v_idx: np.ndarray | None = None
    sec_to_beam_idx: np.ndarray | None = None
    dominant_beam_idx: np.ndarray | None = None  # Shape (n_scan, n_secondary), int32 (-1 if invalid)
    fallback_beam_idx: np.ndarray | None = None  # Shape (n_secondary,), int32 fallback beam per bin


def _classify_beam_secondary_axis(beams: list[BeamInfo]) -> tuple[np.ndarray, str, str]:
    """Choose the physical C-Scan secondary axis for PAUT beams (Sectorial Angle vs Linear Index V/U)."""
    n_sec = len(beams)
    if n_sec == 0:
        return np.array([0.0], dtype=np.float64), "Channel", "channel"
    if n_sec == 1:
        return np.array([beams[0].refracted_angle], dtype=np.float64), "Beam Angle (°)", "angle"

    angles = np.array([b.refracted_angle for b in beams], dtype=np.float64)
    v_mm = np.array([b.v_offset * 1000.0 for b in beams], dtype=np.float64)
    u_mm = np.array([b.u_offset * 1000.0 for b in beams], dtype=np.float64)

    if float(angles.max() - angles.min()) > 0.5:
        return angles, "Beam Angle (°)", "angle"
    if float(v_mm.max() - v_mm.min()) > 0.1:
        return v_mm, "Index V (mm)", "v_mm"
    if float(u_mm.max() - u_mm.min()) > 0.1:
        return u_mm, "Offset U (mm)", "u_mm"
    return np.arange(1, n_sec + 1, dtype=np.float64), "Beam #", "beam_index"


def compute_cscan_index_bounds(
    group: GroupInfo,
    *,
    gate: GateInfo | None = None,
    gate_start_s: float | None = None,
    gate_length_s: float | None = None,
) -> tuple[float, float] | None:
    """Compute physical Index-Axis (V mm) bounds covered by Gate A across all beams of a group."""
    ds = group.primary_ascan_dataset
    if ds is None:
        return None
    us_axis = ds.axis_index("Ultrasound")
    beam_axis = ds.axis_index("Beam")
    if us_axis is None or beam_axis is None:
        return None
    us_dim = ds.dimensions[us_axis]
    beams = ds.dimensions[beam_axis].beams
    if not beams or us_dim.quantity <= 0:
        return None

    n_beam = len(beams)
    n_us = us_dim.quantity
    t0_per_beam = np.array([us_dim.offset + b.ultrasound_offset for b in beams], dtype=np.float64)
    i0_per_beam, i1_per_beam, _, _, _ = _build_gate_windows(
        n_sec=n_beam,
        n_us=n_us,
        t0_per_sec=t0_per_beam,
        us_res_s=us_dim.resolution,
        gate=gate,
        gate_start_s=gate_start_s,
        gate_length_s=gate_length_s,
    )

    v_pts: list[float] = []
    for b_i, b in enumerate(beams):
        sign = skew_sign_for_angle(b.skew_angle)
        sin_a = float(np.sin(np.deg2rad(b.refracted_angle)))
        v0_mm = b.v_offset * 1000.0
        t_start = max(0.0, float(t0_per_beam[b_i] + i0_per_beam[b_i] * us_dim.resolution))
        t_end = max(t_start, float(t0_per_beam[b_i] + i1_per_beam[b_i] * us_dim.resolution))
        p_start_mm = 0.5 * b.velocity * t_start * 1000.0
        p_end_mm = 0.5 * b.velocity * t_end * 1000.0
        v_pts.append(v0_mm + sign * p_start_mm * sin_a)
        v_pts.append(v0_mm + sign * p_end_mm * sin_a)

    if not v_pts:
        return None
    v_min, v_max = min(v_pts), max(v_pts)
    if v_max - v_min < 1.0:
        v_min -= 0.5
        v_max += 0.5
    return (float(v_min), float(v_max))


def compute_cscan_chunked(
    reader: NdeFileReader,
    group: GroupInfo,
    *,
    gate: GateInfo | None = None,
    gate_start_s: float | None = None,
    gate_length_s: float | None = None,
    v_index: int = 0,
    chunk_steps: int = 128,
    corrected: bool = False,
    v_bounds_mm: tuple[float, float] | None = None,
    n_v_bins: int | None = None,
) -> CScanResult:
    """Compute Uncorrected (Angle/VPA) or Volume-Corrected (Index Axis V mm) C-Scan in bounded HDF5 chunks."""
    ds = group.primary_ascan_dataset
    if ds is None:
        raise ValueError(f"Group {group.name} does not contain an AScanAmplitude dataset.")

    scan_axis = ds.scan_axis_index
    us_axis = ds.axis_index("Ultrasound")
    if scan_axis is None or us_axis is None:
        raise ValueError(f"Dataset {ds.path} lacks scan or Ultrasound axis.")

    scan_dim = ds.dimensions[scan_axis]
    us_dim = ds.dimensions[us_axis]
    n_scan = scan_dim.quantity
    n_us = us_dim.quantity
    scan_coords_mm = (scan_dim.offset + np.arange(n_scan, dtype=np.float64) * scan_dim.resolution) * 1000.0

    beam_axis = ds.axis_index("Beam")
    v_axis = ds.axis_index("VCoordinate")
    has_multi_v = v_axis is not None and v_axis != scan_axis and ds.dimensions[v_axis].quantity > 1
    beams = ds.dimensions[beam_axis].beams if beam_axis is not None else []
    has_multi_beam = beam_axis is not None and len(beams) > 1

    # 4D Raster PAUT (both VCoordinate > 1 and Beam > 1, e.g. HydroFORM / 0° Linear corrosion raster)
    if has_multi_v and has_multi_beam:
        res_4d = _compute_4d_raster_paut_cscan(
            reader,
            group,
            ds,
            scan_axis=scan_axis,
            v_axis=v_axis,
            beam_axis=beam_axis,
            us_axis=us_axis,
            scan_coords_mm=scan_coords_mm,
            gate=gate,
            gate_start_s=gate_start_s,
            gate_length_s=gate_length_s,
            chunk_steps=chunk_steps,
        )
        if corrected:
            res_4d.secondary_axis_kind = "corrected_v_mm"
            res_4d.secondary_label = "Index V — Weld Center = 0 (mm)"
            res_4d.is_corrected = True
        return res_4d

    # Volume-Corrected C-Scan (Index Axis Projection V = V0 + skew_sign * P(t) * sin(angle))
    if corrected and beam_axis is not None and not has_multi_v and beams:
        return _compute_corrected_paut_cscan(
            reader,
            group,
            ds,
            scan_axis=scan_axis,
            beam_axis=beam_axis,
            us_axis=us_axis,
            scan_coords_mm=scan_coords_mm,
            beams=beams,
            gate=gate,
            gate_start_s=gate_start_s,
            gate_length_s=gate_length_s,
            v_index=v_index,
            chunk_steps=chunk_steps,
            v_bounds_mm=v_bounds_mm,
            n_v_bins=n_v_bins,
        )

    # Determine secondary display axis: Beam (Sectorial Angle OR Linear Index V/U) or VCoordinate (Raster UT)
    if beam_axis is not None and not has_multi_v:
        sec_axis = beam_axis
        n_sec = len(beams)
        sec_coords, sec_label, sec_kind = _classify_beam_secondary_axis(beams)
    elif v_axis is not None and v_axis != scan_axis:
        sec_axis = v_axis
        v_dim = ds.dimensions[v_axis]
        n_sec = v_dim.quantity
        sec_coords = (v_dim.offset + np.arange(n_sec, dtype=np.float64) * v_dim.resolution) * 1000.0
        sec_label = "Index V (mm)"
        sec_kind = "v_mm"
        beams = []
    else:
        sec_axis = None
        n_sec = 1
        sec_coords = np.array([0.0], dtype=np.float64)
        sec_label = "Channel"
        sec_kind = "channel"
        beams = []

    # Compute per-secondary (per-beam) A-Scan origin times & gate sample windows [i0_b, i1_b]
    t0_per_sec = np.full(n_sec, us_dim.offset, dtype=np.float64)
    if beams:
        for b_i, b in enumerate(beams):
            t0_per_sec[b_i] = us_dim.offset + b.ultrasound_offset

    i0_per_sec, i1_per_sec, global_i0, global_i1, gate_mask = _build_gate_windows(
        n_sec=n_sec,
        n_us=n_us,
        t0_per_sec=t0_per_sec,
        us_res_s=us_dim.resolution,
        gate=gate,
        gate_start_s=gate_start_s,
        gate_length_s=gate_length_s,
    )
    n_win = global_i1 - global_i0 + 1

    polarity = gate.threshold_polarity if gate else "Positive"
    if ds.data_value.unit_min < 0.0 and gate is None:
        polarity = "Absolute"

    h5_amp = reader.get_hdf5_dataset(ds.path)
    status_ds = group.ascan_status_dataset
    h5_status = reader.get_hdf5_dataset(status_ds.path) if status_ds and status_ds.path in reader.h5 else None

    peak_amp = np.zeros((n_scan, n_sec), dtype=np.float32)
    peak_tof = np.zeros((n_scan, n_sec), dtype=np.float32)
    valid_mask = np.ones((n_scan, n_sec), dtype=bool)

    for start in range(0, n_scan, chunk_steps):
        stop = min(start + chunk_steps, n_scan)
        slices: list[int | slice] = []
        axis_order: list[str] = []
        for idx, dim in enumerate(ds.dimensions):
            if idx == scan_axis:
                slices.append(slice(start, stop))
                axis_order.append("scan")
            elif idx == sec_axis:
                slices.append(slice(None))
                axis_order.append("sec")
            elif idx == us_axis:
                slices.append(slice(global_i0, global_i1 + 1))
                axis_order.append("us")
            else:
                slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))

        raw_chunk = np.asarray(h5_amp[tuple(slices)])
        scaled = scale_values(raw_chunk, ds.data_value)

        # Normalize tensor axis order to (scan, sec, us)
        if "sec" not in axis_order:
            if axis_order == ["us", "scan"]:
                scaled = scaled.T
            scaled = scaled[:, None, :]
        else:
            perm = [axis_order.index("scan"), axis_order.index("sec"), axis_order.index("us")]
            if perm != [0, 1, 2]:
                scaled = np.transpose(scaled, perm)

        max_vals, argmax = _extract_gate_peaks(scaled, polarity=polarity, gate_mask=gate_mask, n_win=n_win)
        peak_amp[start:stop, :] = max_vals
        peak_tof[start:stop, :] = (
            (t0_per_sec[None, :] + (global_i0 + argmax) * us_dim.resolution) * 1e6
        ).astype(np.float32)

        # Read matching status chunk if present
        if h5_status is not None and status_ds is not None:
            st_slices: list[int | slice] = []
            st_order: list[str] = []
            st_scan = status_ds.scan_axis_index
            st_sec_name = ds.dimensions[sec_axis].axis if sec_axis is not None else None
            st_sec = status_ds.axis_index(st_sec_name) if st_sec_name else None
            for idx, dim in enumerate(status_ds.dimensions):
                if idx == st_scan:
                    st_slices.append(slice(start, stop))
                    st_order.append("scan")
                elif idx == st_sec:
                    st_slices.append(slice(None))
                    st_order.append("sec")
                else:
                    st_slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
            st_raw = np.asarray(h5_status[tuple(st_slices)])
            hd, _, _ = decode_status_flags(st_raw, status_ds.data_value)
            if "sec" not in st_order:
                hd = hd[:, None]
            elif st_order == ["sec", "scan"]:
                hd = hd.T
            if hd.shape == (stop - start, n_sec):
                valid_mask[start:stop, :] = hd

    peak_amp = np.where(valid_mask, peak_amp, np.nan)
    peak_tof = np.where(valid_mask, peak_tof, np.nan)

    return CScanResult(
        peak_amp_pct=peak_amp,
        peak_tof_us=peak_tof,
        has_data_mask=valid_mask,
        scan_coords_mm=scan_coords_mm,
        secondary_coords=sec_coords,
        secondary_label=sec_label,
        secondary_axis_kind=sec_kind,
        is_corrected=False,
    )


def _compute_corrected_paut_cscan(
    reader: NdeFileReader,
    group: GroupInfo,
    ds: DatasetInfo,
    *,
    scan_axis: int,
    beam_axis: int,
    us_axis: int,
    scan_coords_mm: np.ndarray,
    beams: list[BeamInfo],
    gate: GateInfo | None,
    gate_start_s: float | None,
    gate_length_s: float | None,
    v_index: int,
    chunk_steps: int,
    v_bounds_mm: tuple[float, float] | None,
    n_v_bins: int | None,
) -> CScanResult:
    """Compute Volume-Corrected C-Scan projected onto the physical Index Axis V (mm).

    Uses each beam's known refracted angle, skew angle, exit offset (vCoordinateOffset),
    velocity, and ultrasoundOffset to project every Gate A sample to:
        V(b, t) = V0_b + skew_sign_b * (0.5 * vel_b * t * 1000) * sin(theta_b)
    and aggregates peak amplitude, TOF, and dominant beam index across all beams using
    vectorized C-level `np.maximum.reduceat` with full `AScanStatus.hasData` masking.
    """
    us_dim = ds.dimensions[us_axis]
    n_scan = scan_coords_mm.size
    n_beam = len(beams)
    n_us = us_dim.quantity

    vel_b = np.array([b.velocity for b in beams], dtype=np.float64)
    ang_rad_b = np.deg2rad(np.array([b.refracted_angle for b in beams], dtype=np.float64))
    sin_b = np.sin(ang_rad_b)
    sign_b = np.array([skew_sign_for_angle(b.skew_angle) for b in beams], dtype=np.float64)
    v0_mm_b = np.array([b.v_offset * 1000.0 for b in beams], dtype=np.float64)
    t0_per_beam = np.array([us_dim.offset + b.ultrasound_offset for b in beams], dtype=np.float64)

    # Straight-beam (0°) Linear PAUT: sin(angle) ~ 0, so physical Index V equals beam exit v0_mm
    if float(np.max(np.abs(sin_b))) <= 0.05:
        uncorr = compute_cscan_chunked(
            reader,
            group,
            gate=gate,
            gate_start_s=gate_start_s,
            gate_length_s=gate_length_s,
            v_index=v_index,
            chunk_steps=chunk_steps,
            corrected=False,
        )
        if float(v0_mm_b.max() - v0_mm_b.min()) > 0.1:
            order = np.argsort(v0_mm_b, kind="mergesort")
            coords = v0_mm_b[order]
        else:
            order = np.arange(n_beam, dtype=np.int64)
            coords = uncorr.secondary_coords
        amp_s = uncorr.peak_amp_pct[:, order]
        tof_s = uncorr.peak_tof_us[:, order]
        mask_s = uncorr.has_data_mask[:, order]
        dom_b = np.where(mask_s, order[None, :].astype(np.int32), -1).astype(np.int32)
        return CScanResult(
            peak_amp_pct=amp_s,
            peak_tof_us=tof_s,
            has_data_mask=mask_s,
            scan_coords_mm=scan_coords_mm,
            secondary_coords=coords,
            secondary_label="Index V — Weld Center = 0 (mm)",
            secondary_axis_kind="corrected_v_mm",
            is_corrected=True,
            dominant_beam_idx=dom_b,
            fallback_beam_idx=order.astype(np.int32),
        )

    _, _, global_i0, global_i1, gate_mask = _build_gate_windows(
        n_sec=n_beam,
        n_us=n_us,
        t0_per_sec=t0_per_beam,
        us_res_s=us_dim.resolution,
        gate=gate,
        gate_start_s=gate_start_s,
        gate_length_s=gate_length_s,
    )
    n_win = global_i1 - global_i0 + 1
    k_rel = np.arange(n_win, dtype=np.float64)
    t_bk = t0_per_beam[:, None] + (global_i0 + k_rel[None, :]) * us_dim.resolution
    p_bk_mm = np.maximum(0.0, 0.5 * vel_b[:, None] * t_bk * 1000.0)
    v_bk_mm = v0_mm_b[:, None] + (sign_b * sin_b)[:, None] * p_bk_mm
    tof_bk_us = (t_bk * 1e6).astype(np.float32)

    valid_bk = gate_mask if gate_mask is not None else np.ones((n_beam, n_win), dtype=bool)
    if v_bounds_mm is not None:
        v_min, v_max = float(min(v_bounds_mm)), float(max(v_bounds_mm))
    elif np.any(valid_bk):
        v_min = float(v_bk_mm[valid_bk].min())
        v_max = float(v_bk_mm[valid_bk].max())
    else:
        v_min, v_max = -20.0, 20.0
    if v_max - v_min < 1.0:
        v_min -= 0.5
        v_max += 0.5

    # Guarantee zero interior gaps by keeping bin pitch >= 1.15x median per-sample lateral step
    dv_per_sample = 0.5 * vel_b * us_dim.resolution * 1000.0 * np.abs(sin_b)
    pos_steps = dv_per_sample[dv_per_sample > 1e-6]
    min_bin_dv = max(0.20, float(np.median(pos_steps)) * 1.15) if pos_steps.size else 0.25
    if n_v_bins is None:
        n_v = int(np.clip(round((v_max - v_min) / min_bin_dv) + 1, 64, 240))
    else:
        n_v = max(16, int(n_v_bins))

    v_grid = np.linspace(v_min, v_max, n_v, dtype=np.float64)
    dv = (v_max - v_min) / max(1, n_v - 1)

    in_bounds = valid_bk & (v_bk_mm >= v_min - 0.5 * dv) & (v_bk_mm <= v_max + 0.5 * dv)
    valid_b, valid_k = np.nonzero(in_bounds)

    peak_amp = np.full((n_scan, n_v), np.nan, dtype=np.float32)
    peak_tof = np.full((n_scan, n_v), np.nan, dtype=np.float32)
    valid_mask = np.zeros((n_scan, n_v), dtype=bool)
    dom_beam = np.full((n_scan, n_v), -1, dtype=np.int32)
    fallback_beam = np.full(n_v, -1, dtype=np.int32)

    if valid_b.size == 0:
        return CScanResult(
            peak_amp_pct=peak_amp,
            peak_tof_us=peak_tof,
            has_data_mask=valid_mask,
            scan_coords_mm=scan_coords_mm,
            secondary_coords=v_grid,
            secondary_label="Index V — Weld Center = 0 (mm)",
            secondary_axis_kind="corrected_v_mm",
            is_corrected=True,
            dominant_beam_idx=dom_beam,
            fallback_beam_idx=fallback_beam,
        )

    bin_ids = np.clip(np.round((v_bk_mm[valid_b, valid_k] - v_min) / dv).astype(np.int32), 0, n_v - 1)
    order = np.argsort(bin_ids, kind="mergesort")
    bin_sorted = bin_ids[order]
    b_sorted = valid_b[order].astype(np.int32)
    k_sorted = valid_k[order].astype(np.int32)
    tof_sorted = tof_bk_us[b_sorted, k_sorted]
    unique_bins, group_starts, group_counts = np.unique(bin_sorted, return_index=True, return_counts=True)

    for u_b, g_s, g_c in zip(unique_bins, group_starts, group_counts):
        fallback_beam[int(u_b)] = int(b_sorted[int(g_s) + int(g_c) // 2])

    polarity = gate.threshold_polarity if gate else "Positive"
    if ds.data_value.unit_min < 0.0 and gate is None:
        polarity = "Absolute"

    h5_amp = reader.get_hdf5_dataset(ds.path)
    status_ds = group.ascan_status_dataset
    h5_status = reader.get_hdf5_dataset(status_ds.path) if status_ds and status_ds.path in reader.h5 else None
    flat_pos = np.arange(b_sorted.size, dtype=np.int32)[None, :]

    for start in range(0, n_scan, chunk_steps):
        stop = min(start + chunk_steps, n_scan)
        c_len = stop - start
        slices: list[int | slice] = []
        axis_order: list[str] = []
        for idx, dim in enumerate(ds.dimensions):
            if idx == scan_axis:
                slices.append(slice(start, stop))
                axis_order.append("scan")
            elif idx == beam_axis:
                slices.append(slice(None))
                axis_order.append("beam")
            elif idx == us_axis:
                slices.append(slice(global_i0, global_i1 + 1))
                axis_order.append("us")
            else:
                slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))

        raw_chunk = np.asarray(h5_amp[tuple(slices)])
        scaled = scale_values(raw_chunk, ds.data_value)
        perm = [axis_order.index("scan"), axis_order.index("beam"), axis_order.index("us")]
        if perm != [0, 1, 2]:
            scaled = np.transpose(scaled, perm)

        hd_chunk = np.ones((c_len, n_beam), dtype=bool)
        if h5_status is not None and status_ds is not None:
            st_slices: list[int | slice] = []
            st_order: list[str] = []
            st_scan = status_ds.scan_axis_index
            st_beam = status_ds.axis_index("Beam")
            for idx, dim in enumerate(status_ds.dimensions):
                if idx == st_scan:
                    st_slices.append(slice(start, stop))
                    st_order.append("scan")
                elif idx == st_beam:
                    st_slices.append(slice(None))
                    st_order.append("beam")
                else:
                    st_slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
            st_raw = np.asarray(h5_status[tuple(st_slices)])
            hd, _, _ = decode_status_flags(st_raw, status_ds.data_value)
            if "beam" not in st_order:
                hd = np.broadcast_to(hd[:, None], (c_len, n_beam))
            elif st_order == ["beam", "scan"]:
                hd = hd.T
            if hd.shape == (c_len, n_beam):
                hd_chunk = hd

        if polarity == "Absolute":
            metric = np.abs(scaled)
        elif polarity == "Negative":
            metric = -scaled
        else:
            metric = scaled

        metric = np.where(hd_chunk[:, :, None], metric, -np.inf)
        vals = metric[:, b_sorted, k_sorted]
        max_v = np.maximum.reduceat(vals, group_starts, axis=1)
        has_any = np.isfinite(max_v)

        expanded_max = np.repeat(max_v, group_counts, axis=1)
        is_win = (vals == expanded_max) & np.isfinite(vals)
        win_pos = np.maximum.reduceat(np.where(is_win, flat_pos, -1), group_starts, axis=1)
        safe_pos = np.maximum(win_pos, 0)

        if polarity == "Negative":
            raw_vals = scaled[:, b_sorted, k_sorted]
            amp_out = np.where(has_any, np.abs(np.take_along_axis(raw_vals, safe_pos, axis=1)), np.nan)
        else:
            amp_out = np.where(has_any, max_v, np.nan)

        peak_amp[start:stop, unique_bins] = amp_out.astype(np.float32)
        peak_tof[start:stop, unique_bins] = np.where(has_any, tof_sorted[safe_pos], np.nan).astype(np.float32)
        valid_mask[start:stop, unique_bins] = has_any
        dom_beam[start:stop, unique_bins] = np.where(has_any, b_sorted[safe_pos], -1).astype(np.int32)

    return CScanResult(
        peak_amp_pct=peak_amp,
        peak_tof_us=peak_tof,
        has_data_mask=valid_mask,
        scan_coords_mm=scan_coords_mm,
        secondary_coords=v_grid,
        secondary_label="Index V — Weld Center = 0 (mm)",
        secondary_axis_kind="corrected_v_mm",
        is_corrected=True,
        dominant_beam_idx=dom_beam,
        fallback_beam_idx=fallback_beam,
    )


def _compute_4d_raster_paut_cscan(
    reader: NdeFileReader,
    group: GroupInfo,
    ds: DatasetInfo,
    *,
    scan_axis: int,
    v_axis: int,
    beam_axis: int,
    us_axis: int,
    scan_coords_mm: np.ndarray,
    gate: GateInfo | None,
    gate_start_s: float | None,
    gate_length_s: float | None,
    chunk_steps: int,
) -> CScanResult:
    """Compute C-Scan for 4D Raster PAUT [UCoordinate, VCoordinate, Beam, Ultrasound]."""
    us_dim = ds.dimensions[us_axis]
    v_dim = ds.dimensions[v_axis]
    beams = ds.dimensions[beam_axis].beams
    n_scan = scan_coords_mm.size
    n_v = v_dim.quantity
    n_beam = len(beams)
    n_us = us_dim.quantity

    v_stripes_mm = (v_dim.offset + np.arange(n_v, dtype=np.float64) * v_dim.resolution) * 1000.0
    angles = np.array([b.refracted_angle for b in beams], dtype=np.float64)
    beam_v_mm = np.array([b.v_offset * 1000.0 for b in beams], dtype=np.float64)
    is_linear_v = float(angles.max() - angles.min()) <= 0.5 and float(beam_v_mm.max() - beam_v_mm.min()) > 0.1

    t0_per_beam = np.array([us_dim.offset + b.ultrasound_offset for b in beams], dtype=np.float64)
    _, _, global_i0, global_i1, gate_mask = _build_gate_windows(
        n_sec=n_beam,
        n_us=n_us,
        t0_per_sec=t0_per_beam,
        us_res_s=us_dim.resolution,
        gate=gate,
        gate_start_s=gate_start_s,
        gate_length_s=gate_length_s,
    )
    n_win = global_i1 - global_i0 + 1
    polarity = gate.threshold_polarity if gate else ("Absolute" if ds.data_value.unit_min < 0.0 else "Positive")

    h5_amp = reader.get_hdf5_dataset(ds.path)
    status_ds = group.ascan_status_dataset
    h5_status = reader.get_hdf5_dataset(status_ds.path) if status_ds and status_ds.path in reader.h5 else None

    if is_linear_v:
        v_total_raw = (v_stripes_mm[:, None] + beam_v_mm[None, :]).ravel()
        col_order = np.argsort(v_total_raw)
        sec_coords = v_total_raw[col_order]
        n_sec = sec_coords.size
    else:
        col_order = None
        sec_coords = v_stripes_mm
        n_sec = n_v

    peak_amp = np.full((n_scan, n_sec), np.nan, dtype=np.float32)
    peak_tof = np.full((n_scan, n_sec), np.nan, dtype=np.float32)
    valid_mask = np.ones((n_scan, n_sec), dtype=bool)

    for start in range(0, n_scan, chunk_steps):
        stop = min(start + chunk_steps, n_scan)
        slices: list[int | slice] = []
        axis_order: list[str] = []
        for idx in range(len(ds.dimensions)):
            if idx == scan_axis:
                slices.append(slice(start, stop))
                axis_order.append("scan")
            elif idx == v_axis:
                slices.append(slice(None))
                axis_order.append("v")
            elif idx == beam_axis:
                slices.append(slice(None))
                axis_order.append("beam")
            elif idx == us_axis:
                slices.append(slice(global_i0, global_i1 + 1))
                axis_order.append("us")
            else:
                slices.append(0)

        raw_chunk = np.asarray(h5_amp[tuple(slices)])
        perm = [axis_order.index("scan"), axis_order.index("v"), axis_order.index("beam"), axis_order.index("us")]
        if perm != [0, 1, 2, 3]:
            raw_chunk = np.transpose(raw_chunk, perm)
        scaled = scale_values(raw_chunk, ds.data_value)  # (c, n_v, n_beam, n_win)
        c_len = stop - start

        # Flatten (c, n_v) so _extract_gate_peaks handles (batch, n_beam, n_win)
        flat_scaled = scaled.reshape(c_len * n_v, n_beam, n_win)
        max_v, arg_v = _extract_gate_peaks(flat_scaled, polarity=polarity, gate_mask=gate_mask, n_win=n_win)
        tof_v = ((t0_per_beam[None, :] + (global_i0 + arg_v) * us_dim.resolution) * 1e6).astype(np.float32)
        max_3d = max_v.reshape(c_len, n_v, n_beam)
        tof_3d = tof_v.reshape(c_len, n_v, n_beam)

        hd_3d = np.ones((c_len, n_v, n_beam), dtype=bool)
        if h5_status is not None and status_ds is not None:
            st_slices: list[int | slice] = []
            st_order: list[str] = []
            for idx, dim in enumerate(status_ds.dimensions):
                if dim.axis == ds.dimensions[scan_axis].axis:
                    st_slices.append(slice(start, stop))
                    st_order.append("scan")
                elif dim.axis == "VCoordinate":
                    st_slices.append(slice(None))
                    st_order.append("v")
                elif dim.axis == "Beam":
                    st_slices.append(slice(None))
                    st_order.append("beam")
                else:
                    st_slices.append(0)
            st_raw = np.asarray(h5_status[tuple(st_slices)])
            hd, _, _ = decode_status_flags(st_raw, status_ds.data_value)
            if set(st_order) == {"scan", "v", "beam"}:
                st_perm = [st_order.index("scan"), st_order.index("v"), st_order.index("beam")]
                if st_perm != [0, 1, 2]:
                    hd = np.transpose(hd, st_perm)
                if hd.shape == hd_3d.shape:
                    hd_3d = hd

        max_3d = np.where(hd_3d, max_3d, np.nan)
        tof_3d = np.where(hd_3d, tof_3d, np.nan)

        if is_linear_v and col_order is not None:
            peak_amp[start:stop, :] = max_3d.reshape(c_len, n_v * n_beam)[:, col_order]
            peak_tof[start:stop, :] = tof_3d.reshape(c_len, n_v * n_beam)[:, col_order]
            valid_mask[start:stop, :] = hd_3d.reshape(c_len, n_v * n_beam)[:, col_order]
        else:
            safe_m = np.where(hd_3d, max_3d, -np.inf)
            best_b = np.argmax(safe_m, axis=2)
            any_ok = np.any(hd_3d, axis=2)
            best_amp = np.take_along_axis(max_3d, best_b[:, :, None], axis=2)[:, :, 0]
            best_tof = np.take_along_axis(tof_3d, best_b[:, :, None], axis=2)[:, :, 0]
            peak_amp[start:stop, :] = np.where(any_ok, best_amp, np.nan)
            peak_tof[start:stop, :] = np.where(any_ok, best_tof, np.nan)
            valid_mask[start:stop, :] = any_ok

    if is_linear_v and col_order is not None:
        sec_to_v = (col_order // n_beam).astype(np.int32)
        sec_to_beam = (col_order % n_beam).astype(np.int32)
    else:
        sec_to_v = np.arange(n_v, dtype=np.int32)
        sec_to_beam = None

    return CScanResult(
        peak_amp_pct=peak_amp,
        peak_tof_us=peak_tof,
        has_data_mask=valid_mask,
        scan_coords_mm=scan_coords_mm,
        secondary_coords=sec_coords,
        secondary_label="Index V (mm)",
        secondary_axis_kind="v_mm",
        sec_to_v_idx=sec_to_v,
        sec_to_beam_idx=sec_to_beam,
    )


def _build_gate_windows(
    *,
    n_sec: int,
    n_us: int,
    t0_per_sec: np.ndarray,
    us_res_s: float,
    gate: GateInfo | None,
    gate_start_s: float | None,
    gate_length_s: float | None,
) -> tuple[np.ndarray, np.ndarray, int, int, np.ndarray | None]:
    i0_per_sec = np.zeros(n_sec, dtype=np.int32)
    i1_per_sec = np.full(n_sec, max(0, n_us - 1), dtype=np.int32)
    if us_res_s > 0.0 and n_us > 0:
        for s_i in range(n_sec):
            t0_s = float(t0_per_sec[s_i])
            g_start = (
                gate_start_s
                if gate_start_s is not None
                else (gate.start_for_beam(s_i) if gate is not None else t0_s)
            )
            g_len = (
                gate_length_s
                if gate_length_s is not None
                else (gate.length_for_beam(s_i) if gate is not None else n_us * us_res_s)
            )
            if g_len <= 0.0:
                g_start = t0_s
                g_len = n_us * us_res_s
            i0_b = int(np.clip(round((g_start - t0_s) / us_res_s), 0, n_us - 1))
            i1_b = int(np.clip(round((g_start + g_len - t0_s) / us_res_s), i0_b, n_us - 1))
            i0_per_sec[s_i] = i0_b
            i1_per_sec[s_i] = i1_b

    global_i0 = int(i0_per_sec.min()) if n_sec > 0 else 0
    global_i1 = int(i1_per_sec.max()) if n_sec > 0 else max(0, n_us - 1)
    varying_gate = bool(np.any(i0_per_sec != global_i0) or np.any(i1_per_sec != global_i1))
    if varying_gate:
        sample_idx = np.arange(global_i0, global_i1 + 1, dtype=np.int32)[None, :]
        gate_mask = (sample_idx >= i0_per_sec[:, None]) & (sample_idx <= i1_per_sec[:, None])
    else:
        gate_mask = None
    return i0_per_sec, i1_per_sec, global_i0, global_i1, gate_mask


def _extract_gate_peaks(
    scaled: np.ndarray,
    *,
    polarity: str,
    gate_mask: np.ndarray | None,
    n_win: int,
) -> tuple[np.ndarray, np.ndarray]:
    if polarity == "Absolute":
        metric = np.abs(scaled)
    elif polarity == "Negative":
        metric = -scaled
    else:
        metric = scaled

    if gate_mask is not None and metric.shape[2] == n_win:
        metric = np.where(gate_mask[None, :, :], metric, -np.inf)

    argmax = np.argmax(metric, axis=2)
    if polarity == "Negative":
        max_vals = np.abs(np.take_along_axis(scaled, argmax[:, :, None], axis=2)[:, :, 0])
    elif polarity == "Absolute":
        max_vals = np.take_along_axis(np.abs(scaled), argmax[:, :, None], axis=2)[:, :, 0]
    else:
        max_vals = np.take_along_axis(scaled, argmax[:, :, None], axis=2)[:, :, 0]
    return max_vals, argmax


@dataclass(slots=True)
class BScanResult:
    """Computed 2D B-Scan image with physical Scan and Ultrasound (Depth or Sound Path) axes."""

    data: np.ndarray  # Shape (n_scan, n_us), float32 (NaN where hasData == 0 or outside beam window)
    scan_mm: np.ndarray  # Length n_scan (mm)
    y_mm: np.ndarray  # Length n_us: TrueDepth (mm) or Sound Path PA (mm)
    y_axis_kind: str = "depth_mm"  # "depth_mm" | "sound_path_mm"
    us_per_mm: float = 0.0  # Scale factor converting left y_mm ticks to right Time (µs) ticks
    is_merged: bool = False
    is_sectorial: bool = False


def composite_bscan_results(results: list[BScanResult], *, is_bipolar: bool = False) -> BScanResult:
    """Composite multiple B-Scan results (e.g., Dual-Sided 90° + 270°) on a common physical grid."""
    if not results:
        raise ValueError("composite_bscan_results requires at least one BScanResult.")
    base = results[0]
    if len(results) == 1:
        return base

    # Check if all inputs share the exact same scan and Y axis grids
    same_grid = all(
        r.data.shape == base.data.shape
        and r.y_axis_kind == base.y_axis_kind
        and r.scan_mm.size == base.scan_mm.size
        and r.y_mm.size == base.y_mm.size
        and np.allclose(r.y_mm, base.y_mm, atol=1e-2)
        for r in results[1:]
    )
    if same_grid:
        acc = base.data.astype(np.float32, copy=True)
        for other in results[1:]:
            if is_bipolar:
                a_abs = np.where(np.isfinite(acc), np.abs(acc), -1.0)
                b_abs = np.where(np.isfinite(other.data), np.abs(other.data), -1.0)
                acc = np.where(b_abs > a_abs, other.data, acc)
            else:
                acc = np.fmax(acc, other.data)
        return BScanResult(
            data=acc.astype(np.float32, copy=False),
            scan_mm=base.scan_mm,
            y_mm=base.y_mm,
            y_axis_kind=base.y_axis_kind,
            us_per_mm=base.us_per_mm,
            is_merged=base.is_merged,
            is_sectorial=base.is_sectorial,
        )

    # Different Y spans or lengths: linearly resample onto union Y grid preserving finest resolution
    y_min = min(float(r.y_mm[0]) for r in results if r.y_mm.size)
    y_max = max(float(r.y_mm[-1]) for r in results if r.y_mm.size)
    steps = [
        (float(r.y_mm[-1]) - float(r.y_mm[0])) / max(1, r.y_mm.size - 1)
        for r in results
        if r.y_mm.size >= 2 and float(r.y_mm[-1]) > float(r.y_mm[0])
    ]
    max_orig = max(r.y_mm.size for r in results)
    if steps:
        min_dy = min(steps)
        n_y = int(np.clip(round((y_max - y_min) / max(min_dy, 1e-6)) + 1, max_orig, max_orig * 2))
    else:
        n_y = max_orig
    n_scan = base.data.shape[0]
    y_grid = np.linspace(y_min, max(y_max, y_min + 1e-3), n_y, dtype=np.float64)
    acc = np.full((n_scan, n_y), np.nan, dtype=np.float32)

    for r in results:
        if r.data.shape[0] != n_scan or r.y_mm.size < 2:
            continue
        step_r = (float(r.y_mm[-1]) - float(r.y_mm[0])) / max(1, r.y_mm.size - 1)
        if step_r <= 1e-9:
            continue
        idx_f = (y_grid - float(r.y_mm[0])) / step_r
        valid = (idx_f >= -1e-6) & (idx_f <= (r.y_mm.size - 1) + 1e-6)
        idx_c = np.clip(idx_f, 0.0, float(r.y_mm.size - 1))
        k0 = np.clip(np.floor(idx_c).astype(np.int32), 0, r.y_mm.size - 1)
        k1 = np.clip(k0 + 1, 0, r.y_mm.size - 1)
        frac = np.clip(idx_c - k0, 0.0, 1.0).astype(np.float32)
        interp = (1.0 - frac[None, :]) * r.data[:, k0] + frac[None, :] * r.data[:, k1]
        interp = np.where(valid[None, :], interp, np.nan).astype(np.float32)
        if is_bipolar:
            a_abs = np.where(np.isfinite(acc), np.abs(acc), -1.0)
            b_abs = np.where(np.isfinite(interp), np.abs(interp), -1.0)
            acc = np.where(b_abs > a_abs, interp, acc)
        else:
            acc = np.fmax(acc, interp)

    return BScanResult(
        data=acc,
        scan_mm=base.scan_mm,
        y_mm=y_grid,
        y_axis_kind=base.y_axis_kind,
        us_per_mm=base.us_per_mm,
        is_merged=base.is_merged,
        is_sectorial=base.is_sectorial,
    )


def compute_bscan_result(
    reader: NdeFileReader,
    group: GroupInfo,
    *,
    beam_index: int = 0,
    v_index: int = 0,
    merged: bool = False,
    chunk_steps: int = 64,
) -> BScanResult:
    """Compute scaled 2D B-Scan with Evident OmniScan/OmniPC Merged B-Scan fidelity & hasData masking.

    - **Single-Beam / Conventional UT (`merged=False` or `n_beams <= 1`)**:
      Returns TrueDepth `W(t) = 0.5 * v * t * cos(theta)` with `hasData == 0` masked to NaN.
    - **Multi-Beam Merged B-Scan (`merged=True`, `n_beams > 1`)**:
      Follows Evident OmniScan X3/X4 & OmniPC's official Merged B-Scan ("closing the fan"):
      merges valid beams along the aligned Ultrasound / Sound Path axis
      `r_b(k) = 0.5 * v_b * (t0_us + t0_beam_b + k * dt)` (lossless direct max when beams share
      the same ultrasound offset; linear interpolation along `r` when `ultrasoundOffset` varies).
      * For **Linear PAUT** (constant refracted angle, `angle_span <= 0.5°`): every beam shares the
        same `cos(theta)`, so `y_mm = r * cos(theta)` is exact **TrueDepth (`depth_mm`)**.
      * For **Sectorial PAUT** (sweeping angles, `angle_span > 0.5°`): avoids per-beam `cos(theta_b)`
        distortion that shatters one reflector into repeated horizontal zebra bands; returns exact
        uncompressed **Sound Path PA (`sound_path_mm`)** matching OmniPC `PA1` & A-Scan time (µs).
    """
    ds: DatasetInfo | None = group.primary_ascan_dataset
    if ds is None:
        raise ValueError(f"Group {group.name} has no AScanAmplitude dataset.")

    scan_axis = ds.scan_axis_index
    us_axis = ds.axis_index("Ultrasound")
    beam_axis = ds.axis_index("Beam")
    if scan_axis is None or us_axis is None:
        raise ValueError(f"Dataset {ds.path} lacks scan or Ultrasound axis.")

    scan_dim = ds.dimensions[scan_axis]
    us_dim = ds.dimensions[us_axis]
    n_scan = scan_dim.quantity
    n_us = us_dim.quantity
    scan_mm = (scan_dim.offset + np.arange(n_scan, dtype=np.float64) * scan_dim.resolution) * 1000.0
    is_bipolar = ds.data_value.unit_min < 0.0

    beams = ds.dimensions[beam_axis].beams if beam_axis is not None else []
    n_beams = len(beams)
    angles_all = np.array([b.refracted_angle for b in beams], dtype=np.float64) if beams else np.array([0.0])
    is_sectorial = n_beams >= 2 and float(angles_all.max() - angles_all.min()) > 0.5

    status_ds = group.ascan_status_dataset
    h5_status = reader.get_hdf5_dataset(status_ds.path) if status_ds and status_ds.path in reader.h5 else None

    # --- Single-Beam or Non-Beam B-Scan (TrueDepth) ---
    if not merged or beam_axis is None or n_beams <= 1:
        raw_bscan = reader.read_bscan_volume_slice(
            ds, beam_index=beam_index, v_index=v_index, merged=False
        )
        scaled = scale_values(raw_bscan, ds.data_value).astype(np.float32, copy=False)

        angle_deg = 0.0
        vel = group.velocity
        beam_t0 = 0.0
        if beams:
            b_idx = int(np.clip(beam_index, 0, n_beams - 1))
            b = beams[b_idx]
            angle_deg = b.refracted_angle
            vel = b.velocity
            beam_t0 = b.ultrasound_offset
        cos_ang = max(abs(float(np.cos(np.deg2rad(angle_deg)))), 0.05)
        t_s = us_dim.offset + beam_t0 + np.arange(n_us, dtype=np.float64) * us_dim.resolution
        depth_mm = 0.5 * vel * t_s * cos_ang * 1000.0
        us_per_mm = 2000.0 / max(vel * cos_ang, 1e-6)

        if h5_status is not None and status_ds is not None:
            hd_col = _read_status_1d_for_bscan(
                h5_status, status_ds, n_scan=n_scan, beam_index=beam_index, v_index=v_index
            )
            if hd_col is not None and not np.all(hd_col):
                scaled = np.where(hd_col[:, None], scaled, np.nan).astype(np.float32)

        return BScanResult(
            data=scaled,
            scan_mm=scan_mm,
            y_mm=depth_mm,
            y_axis_kind="depth_mm",
            us_per_mm=us_per_mm,
            is_merged=False,
            is_sectorial=is_sectorial,
        )

    # --- Multi-Beam Merged B-Scan (Aligned Ultrasound / Sound Path Axis — Zero Zebra Splitting!) ---
    r_starts = np.empty(n_beams, dtype=np.float64)
    r_ends = np.empty(n_beams, dtype=np.float64)
    span_t = max(0, n_us - 1) * us_dim.resolution
    for b_i, b in enumerate(beams):
        t0 = us_dim.offset + b.ultrasound_offset
        r_starts[b_i] = 0.5 * b.velocity * t0 * 1000.0
        r_ends[b_i] = 0.5 * b.velocity * (t0 + span_t) * 1000.0

    dr0 = abs(r_ends[0] - r_starts[0]) / max(1, n_us - 1)
    tol_r = max(0.5 * dr0, 1e-4)
    same_grid = (
        float(np.max(np.abs(r_starts - r_starts[0]))) <= tol_r
        and float(np.max(np.abs(r_ends - r_ends[0]))) <= tol_r
    )

    if same_grid:
        r_grid = np.linspace(float(r_starts[0]), float(r_ends[0]), n_us, dtype=np.float64)
        k0_map = None
        k1_map = None
        frac_map = None
        valid_map = None
    else:
        r_min = float(np.min(r_starts))
        r_max = float(np.max(r_ends))
        if r_max <= r_min:
            r_max = r_min + 1.0
        r_grid = np.linspace(r_min, r_max, n_us, dtype=np.float64)
        k0_map = np.zeros((n_beams, n_us), dtype=np.int32)
        k1_map = np.zeros((n_beams, n_us), dtype=np.int32)
        frac_map = np.zeros((n_beams, n_us), dtype=np.float32)
        valid_map = np.zeros((n_beams, n_us), dtype=bool)
        for b_i in range(n_beams):
            step_b = (r_ends[b_i] - r_starts[b_i]) / max(1, n_us - 1)
            if step_b <= 1e-9:
                continue
            idx_f = (r_grid - r_starts[b_i]) / step_b
            valid_map[b_i, :] = (idx_f >= -1e-6) & (idx_f <= (n_us - 1) + 1e-6)
            idx_c = np.clip(idx_f, 0.0, float(n_us - 1))
            k0 = np.clip(np.floor(idx_c).astype(np.int32), 0, n_us - 1)
            k1 = np.clip(k0 + 1, 0, n_us - 1)
            k0_map[b_i, :] = k0
            k1_map[b_i, :] = k1
            frac_map[b_i, :] = np.clip(idx_c - k0, 0.0, 1.0).astype(np.float32)

    h5_amp = reader.get_hdf5_dataset(ds.path)
    out = np.full((n_scan, n_us), np.nan, dtype=np.float32)

    for start in range(0, n_scan, chunk_steps):
        stop = min(start + chunk_steps, n_scan)
        c_len = stop - start
        slices: list[int | slice] = []
        axis_order: list[str] = []
        for idx, dim in enumerate(ds.dimensions):
            if idx == scan_axis:
                slices.append(slice(start, stop))
                axis_order.append("scan")
            elif idx == beam_axis:
                slices.append(slice(None))
                axis_order.append("beam")
            elif idx == us_axis:
                slices.append(slice(None))
                axis_order.append("us")
            else:
                slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))

        raw_chunk = np.asarray(h5_amp[tuple(slices)])
        perm = [axis_order.index("scan"), axis_order.index("beam"), axis_order.index("us")]
        if perm != [0, 1, 2]:
            raw_chunk = np.transpose(raw_chunk, perm)
        scaled_chunk = scale_values(raw_chunk, ds.data_value).astype(np.float32, copy=False)

        # Mask out invalid (hasData == 0) beam slices before merging!
        if h5_status is not None and status_ds is not None:
            hd_2d = _read_status_2d_for_bscan_chunk(
                h5_status, status_ds, start=start, stop=stop, n_beams=n_beams, v_index=v_index
            )
            if hd_2d is not None and not np.all(hd_2d):
                scaled_chunk = np.where(hd_2d[:, :, None], scaled_chunk, np.nan)

        if same_grid:
            if is_bipolar:
                abs_c = np.where(np.isfinite(scaled_chunk), np.abs(scaled_chunk), -1.0)
                best_b = np.argmax(abs_c, axis=1)
                any_ok = np.any(np.isfinite(scaled_chunk), axis=1)
                picked = np.take_along_axis(scaled_chunk, best_b[:, None, :], axis=1)[:, 0, :]
                out[start:stop, :] = np.where(any_ok, picked, np.nan)
            else:
                any_ok = np.any(np.isfinite(scaled_chunk), axis=1)
                safe = np.where(np.isfinite(scaled_chunk), scaled_chunk, -np.inf)
                red = np.max(safe, axis=1)
                out[start:stop, :] = np.where(any_ok, red, np.nan)
        else:
            assert k0_map is not None and k1_map is not None and frac_map is not None and valid_map is not None
            acc = np.full((c_len, n_us), np.nan, dtype=np.float32)
            if is_bipolar:
                acc_abs = np.full((c_len, n_us), -1.0, dtype=np.float32)
                for b_i in range(n_beams):
                    v_mask = valid_map[b_i]
                    if not np.any(v_mask):
                        continue
                    f_b = frac_map[b_i]
                    interp_b = (1.0 - f_b[None, :]) * scaled_chunk[:, b_i, k0_map[b_i]] + (
                        f_b[None, :] * scaled_chunk[:, b_i, k1_map[b_i]]
                    )
                    b_vals = np.where(v_mask[None, :], interp_b, np.nan)
                    b_abs = np.where(np.isfinite(b_vals), np.abs(b_vals), -1.0)
                    take = b_abs > acc_abs
                    acc = np.where(take, b_vals, acc)
                    acc_abs = np.where(take, b_abs, acc_abs)
            else:
                for b_i in range(n_beams):
                    v_mask = valid_map[b_i]
                    if not np.any(v_mask):
                        continue
                    f_b = frac_map[b_i]
                    interp_b = (1.0 - f_b[None, :]) * scaled_chunk[:, b_i, k0_map[b_i]] + (
                        f_b[None, :] * scaled_chunk[:, b_i, k1_map[b_i]]
                    )
                    b_vals = np.where(v_mask[None, :], interp_b, np.nan)
                    acc = np.fmax(acc, b_vals)
            out[start:stop, :] = acc

    mean_vel = float(np.mean([b.velocity for b in beams])) if beams else group.velocity
    if not is_sectorial:
        # Linear / constant-angle PAUT: exact TrueDepth W = r * cos(theta)
        cos_const = max(abs(float(np.cos(np.deg2rad(float(np.mean(angles_all)))))), 0.05)
        y_mm = r_grid * cos_const
        y_axis_kind = "depth_mm"
        us_per_mm = 2000.0 / max(mean_vel * cos_const, 1e-6)
    else:
        # Sectorial PAUT Merged B-Scan: exact Sound Path PA (mm) matching OmniPC / OmniScan
        y_mm = r_grid
        y_axis_kind = "sound_path_mm"
        us_per_mm = 2000.0 / max(mean_vel, 1e-6)

    return BScanResult(
        data=out,
        scan_mm=scan_mm,
        y_mm=y_mm,
        y_axis_kind=y_axis_kind,
        us_per_mm=us_per_mm,
        is_merged=True,
        is_sectorial=is_sectorial,
    )


def compute_bscan_scaled(
    reader: NdeFileReader,
    group: GroupInfo,
    *,
    beam_index: int = 0,
    v_index: int = 0,
    merged: bool = False,
    chunk_steps: int = 64,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return `(data_2d, scan_mm, y_mm)` from `compute_bscan_result`."""
    res = compute_bscan_result(
        reader,
        group,
        beam_index=beam_index,
        v_index=v_index,
        merged=merged,
        chunk_steps=chunk_steps,
    )
    return res.data, res.scan_mm, res.y_mm


def _read_status_1d_for_bscan(
    h5_status,
    status_ds: DatasetInfo,
    *,
    n_scan: int,
    beam_index: int,
    v_index: int,
) -> np.ndarray | None:
    st_scan = status_ds.scan_axis_index
    if st_scan is None:
        return None
    st_beam = status_ds.axis_index("Beam")
    slices: list[int | slice] = []
    for idx, dim in enumerate(status_ds.dimensions):
        if idx == st_scan:
            slices.append(slice(0, n_scan))
        elif idx == st_beam:
            slices.append(int(np.clip(beam_index, 0, max(0, dim.quantity - 1))))
        else:
            slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
    st_raw = np.asarray(h5_status[tuple(slices)])
    hd, _, _ = decode_status_flags(st_raw, status_ds.data_value)
    hd = hd.ravel()
    return hd if hd.size == n_scan else None


def _read_status_2d_for_bscan_chunk(
    h5_status,
    status_ds: DatasetInfo,
    *,
    start: int,
    stop: int,
    n_beams: int,
    v_index: int,
) -> np.ndarray | None:
    st_scan = status_ds.scan_axis_index
    st_beam = status_ds.axis_index("Beam")
    if st_scan is None or st_beam is None:
        return None
    slices: list[int | slice] = []
    order: list[str] = []
    for idx, dim in enumerate(status_ds.dimensions):
        if idx == st_scan:
            slices.append(slice(start, stop))
            order.append("scan")
        elif idx == st_beam:
            slices.append(slice(None))
            order.append("beam")
        else:
            slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
    st_raw = np.asarray(h5_status[tuple(slices)])
    hd, _, _ = decode_status_flags(st_raw, status_ds.data_value)
    if order == ["beam", "scan"]:
        hd = hd.T
    return hd if hd.shape == (stop - start, n_beams) else None
