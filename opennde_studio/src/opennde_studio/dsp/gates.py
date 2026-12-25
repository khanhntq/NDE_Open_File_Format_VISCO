"""Chunked C-Scan (Amplitude Peak & TOF/Depth) and Merged B-Scan DSP engine."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opennde_studio.dsp.scaling import decode_status_flags, scale_values
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import DatasetInfo, GateInfo, GroupInfo


@dataclass(slots=True)
class CScanResult:
    """Computed 2D C-Scan image with physical coordinate bounds."""

    peak_amp_pct: np.ndarray  # Shape (n_scan, n_secondary)
    peak_tof_us: np.ndarray  # Shape (n_scan, n_secondary)
    has_data_mask: np.ndarray  # Shape (n_scan, n_secondary), bool
    scan_coords_mm: np.ndarray  # Length n_scan
    secondary_coords: np.ndarray  # Angles (deg) for PAUT OneLine, or V (mm) for Raster
    secondary_label: str  # e.g. "Beam Angle (°)" or "Index V (mm)"


def compute_cscan_chunked(
    reader: NdeFileReader,
    group: GroupInfo,
    *,
    gate: GateInfo | None = None,
    gate_start_s: float | None = None,
    gate_length_s: float | None = None,
    v_index: int = 0,
    chunk_steps: int = 128,
) -> CScanResult:
    """Compute C-Scan Peak Amplitude (%) and TOF (µs) in memory-bounded HDF5 chunks."""
    # Fast path if file already stores precomputed CScanPeak dataset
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

    # Determine secondary display axis: Beam (for OneLine PAUT) or VCoordinate (for Raster / UT)
    beam_axis = ds.axis_index("Beam")
    v_axis = ds.axis_index("VCoordinate")
    if beam_axis is not None and (v_axis is None or ds.dimensions[v_axis].quantity <= 1):
        sec_axis = beam_axis
        beams = ds.dimensions[beam_axis].beams
        n_sec = len(beams)
        sec_coords = np.array([b.refracted_angle for b in beams], dtype=np.float64)
        sec_label = "Beam Angle (°)"
    elif v_axis is not None and v_axis != scan_axis:
        sec_axis = v_axis
        v_dim = ds.dimensions[v_axis]
        n_sec = v_dim.quantity
        sec_coords = (v_dim.offset + np.arange(n_sec, dtype=np.float64) * v_dim.resolution) * 1000.0
        sec_label = "Index V (mm)"
    else:
        sec_axis = None
        n_sec = 1
        sec_coords = np.array([0.0], dtype=np.float64)
        sec_label = "Channel"

    # Compute gate sample window [i0, i1]
    g_start = gate_start_s if gate_start_s is not None else (gate.start if gate else us_dim.offset)
    g_len = (
        gate_length_s
        if gate_length_s is not None
        else (gate.length if gate else n_us * us_dim.resolution)
    )
    if us_dim.resolution > 0.0:
        i0 = int(np.clip(round((g_start - us_dim.offset) / us_dim.resolution), 0, n_us - 1))
        i1 = int(np.clip(round((g_start + g_len - us_dim.offset) / us_dim.resolution), i0, n_us - 1))
    else:
        i0, i1 = 0, n_us - 1

    polarity = gate.threshold_polarity if gate else "Positive"
    # For bipolar signals (e.g. TOFD RF), default to Absolute envelope for C-Scan map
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
                slices.append(slice(i0, i1 + 1))
                axis_order.append("us")
            else:
                slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))

        raw_chunk = np.asarray(h5_amp[tuple(slices)])
        scaled = scale_values(raw_chunk, ds.data_value)

        # Normalize tensor axis order to (scan, sec, us)
        if "sec" not in axis_order:
            # 2D (scan, us) -> insert sec dim of size 1
            if axis_order == ["us", "scan"]:
                scaled = scaled.T
            scaled = scaled[:, None, :]
        else:
            perm = [axis_order.index("scan"), axis_order.index("sec"), axis_order.index("us")]
            if perm != [0, 1, 2]:
                scaled = np.transpose(scaled, perm)

        if polarity == "Absolute":
            abs_vals = np.abs(scaled)
            argmax = np.argmax(abs_vals, axis=2)
            max_vals = np.take_along_axis(abs_vals, argmax[:, :, None], axis=2)[:, :, 0]
        elif polarity == "Negative":
            argmax = np.argmin(scaled, axis=2)
            max_vals = np.abs(np.take_along_axis(scaled, argmax[:, :, None], axis=2)[:, :, 0])
        else:
            argmax = np.argmax(scaled, axis=2)
            max_vals = np.take_along_axis(scaled, argmax[:, :, None], axis=2)[:, :, 0]

        peak_amp[start:stop, :] = max_vals
        peak_tof[start:stop, :] = ((us_dim.offset + (i0 + argmax) * us_dim.resolution) * 1e6).astype(
            np.float32
        )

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

    # Zero out invalid (no-data) cells in peak map so they can be cleanly distinguished
    peak_amp = np.where(valid_mask, peak_amp, np.nan)
    peak_tof = np.where(valid_mask, peak_tof, np.nan)

    return CScanResult(
        peak_amp_pct=peak_amp,
        peak_tof_us=peak_tof,
        has_data_mask=valid_mask,
        scan_coords_mm=scan_coords_mm,
        secondary_coords=sec_coords,
        secondary_label=sec_label,
    )


def compute_bscan_scaled(
    reader: NdeFileReader,
    group: GroupInfo,
    *,
    beam_index: int = 0,
    v_index: int = 0,
    merged: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute scaled 2D B-Scan (n_scan, n_us) plus scan_coords_mm and depth_mm axes."""
    ds: DatasetInfo | None = group.primary_ascan_dataset
    if ds is None:
        raise ValueError(f"Group {group.name} has no AScanAmplitude dataset.")

    raw_bscan = reader.read_bscan_volume_slice(
        ds, beam_index=beam_index, v_index=v_index, merged=merged
    )
    scaled = scale_values(raw_bscan, ds.data_value)

    scan_dim = ds.scan_dimension
    us_dim = ds.ultrasound_dimension
    assert scan_dim is not None and us_dim is not None

    scan_mm = (scan_dim.offset + np.arange(scan_dim.quantity, dtype=np.float64) * scan_dim.resolution) * 1000.0
    t_s = us_dim.offset + np.arange(us_dim.quantity, dtype=np.float64) * us_dim.resolution

    # Use active beam's refracted angle to convert ultrasound time to TrueDepth (mm)
    angle_deg = 0.0
    vel = group.velocity
    if ds.beam_dimension and ds.beam_dimension.beams:
        b = ds.beam_dimension.beams[int(np.clip(beam_index, 0, len(ds.beam_dimension.beams) - 1))]
        angle_deg = b.refracted_angle
        vel = b.velocity
    depth_mm = 0.5 * vel * t_s * float(np.cos(np.deg2rad(angle_deg))) * 1000.0

    return scaled, scan_mm, depth_mm
