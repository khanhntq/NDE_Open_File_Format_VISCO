"""Physical value scaling, bitfield status decoding, and OmniPC-style measurement readouts."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opennde_studio.models import BeamInfo, DataValueInfo, GateInfo


@dataclass(slots=True)
class OmniPcReadout:
    """Instantaneous measurement readouts matching Evident OmniPC right-side readout strip."""

    scan_mm: float
    index_mm: float
    angle_deg: float
    amp_pct: float
    da1_mm: float  # True depth inside specimen (folded for 2nd leg)
    pa1_mm: float  # Sound path distance
    sa1_mm: float  # Surface distance from probe exit point
    tof_us: float  # Time of flight in microseconds
    peak_sample_idx: int
    has_data: bool = True
    is_saturated: bool = False
    no_synchro: bool = False


def scale_values(raw: np.ndarray, data_value: DataValueInfo) -> np.ndarray:
    """Map raw integer/float HDF5 samples from [min, max] to physical [unitMin, unitMax]."""
    denom = data_value.max_val - data_value.min_val
    if abs(denom) < 1e-12:
        return np.zeros(raw.shape, dtype=np.float32)
    scale = (data_value.unit_max - data_value.unit_min) / denom
    out = (raw.astype(np.float32) - np.float32(data_value.min_val)) * np.float32(scale) + np.float32(
        data_value.unit_min
    )
    return out


def apply_gain_offset_raw(
    raw: np.ndarray,
    data_value: DataValueInfo,
    delta_gain_db: float,
) -> np.ndarray:
    """Apply gain compensation (dB) in physical amplitude space and re-quantize to raw dtype."""
    if abs(delta_gain_db) < 1e-6:
        return raw
    factor = float(10.0 ** (delta_gain_db / 20.0))
    scaled = scale_values(raw, data_value) * np.float32(factor)
    scaled = np.clip(scaled, data_value.unit_min, data_value.unit_max)
    denom = data_value.unit_max - data_value.unit_min
    if abs(denom) < 1e-12:
        return raw
    norm = (scaled - np.float32(data_value.unit_min)) / np.float32(denom)
    raw_f = norm * np.float32(data_value.max_val - data_value.min_val) + np.float32(data_value.min_val)
    if np.issubdtype(raw.dtype, np.integer):
        info = np.iinfo(raw.dtype)
        return np.round(np.clip(raw_f, info.min, info.max)).astype(raw.dtype)
    return raw_f.astype(raw.dtype)


def decode_status_flags(
    status: np.ndarray,
    data_value: DataValueInfo,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode bitfield status array into (has_data, saturated, no_synchro) boolean masks."""
    st_int = status.astype(np.int64, copy=False)
    has_data = (st_int & data_value.has_data_mask) != 0
    saturated = (st_int & data_value.saturated_mask) != 0
    no_synchro = (st_int & data_value.no_synchro_mask) != 0
    return has_data, saturated, no_synchro


def fold_depth(unfolded_depth_mm: float, thickness_mm: float) -> float:
    """Fold unfolded ultrasonic depth into physical part depth [0, thickness] across skip legs."""
    if thickness_mm <= 0.0:
        return unfolded_depth_mm
    leg = int(unfolded_depth_mm // thickness_mm)
    rem = unfolded_depth_mm - leg * thickness_mm
    return rem if (leg % 2 == 0) else (thickness_mm - rem)


def compute_gate_readout(
    ascan_scaled: np.ndarray,
    us_offset_s: float,
    us_resolution_s: float,
    velocity_m_s: float,
    *,
    scan_mm: float,
    index_mm: float,
    thickness_mm: float,
    beam: BeamInfo | None = None,
    gate: GateInfo | None = None,
    gate_start_s: float | None = None,
    gate_length_s: float | None = None,
    beam_idx: int = 0,
    status_val: int | None = None,
    status_dv: DataValueInfo | None = None,
) -> OmniPcReadout:
    """Compute OmniPC-equivalent peak amplitude, depth (DA1), sound path (PA1), and surface dist (SA1)."""
    n_samples = ascan_scaled.shape[0]
    angle_deg = beam.refracted_angle if beam is not None else 0.0
    ultrasound_beam_offset = beam.ultrasound_offset if beam is not None else 0.0

    has_data = True
    is_sat = False
    no_sync = False
    if status_val is not None and status_dv is not None:
        has_data = bool(int(status_val) & status_dv.has_data_mask)
        is_sat = bool(int(status_val) & status_dv.saturated_mask)
        no_sync = bool(int(status_val) & status_dv.no_synchro_mask)

    if n_samples == 0 or not has_data:
        return OmniPcReadout(
            scan_mm=scan_mm,
            index_mm=index_mm,
            angle_deg=angle_deg,
            amp_pct=0.0,
            da1_mm=0.0,
            pa1_mm=0.0,
            sa1_mm=0.0,
            tof_us=0.0,
            peak_sample_idx=0,
            has_data=has_data,
            is_saturated=is_sat,
            no_synchro=no_sync,
        )

    t0_s = us_offset_s + ultrasound_beam_offset
    g_start = gate_start_s if gate_start_s is not None else (gate.start_for_beam(beam_idx) if gate else t0_s)
    g_len = (
        gate_length_s
        if gate_length_s is not None
        else (gate.length_for_beam(beam_idx) if gate else n_samples * us_resolution_s)
    )
    if g_len <= 0.0:
        g_start = t0_s
        g_len = n_samples * us_resolution_s

    if us_resolution_s > 0.0:
        i0 = int(np.clip(round((g_start - t0_s) / us_resolution_s), 0, n_samples - 1))
        i1 = int(np.clip(round((g_start + g_len - t0_s) / us_resolution_s), i0, n_samples - 1))
    else:
        i0, i1 = 0, n_samples - 1

    window = ascan_scaled[i0 : i1 + 1]
    if window.size == 0:
        peak_idx = i0
        amp_pct = 0.0
    else:
        polarity = gate.threshold_polarity if gate else "Positive"
        if polarity == "Absolute":
            rel = int(np.argmax(np.abs(window)))
            amp_pct = float(np.abs(window[rel]))
        elif polarity == "Negative":
            rel = int(np.argmin(window))
            amp_pct = float(abs(window[rel]))
        else:
            rel = int(np.argmax(window))
            amp_pct = float(window[rel])
        peak_idx = i0 + rel

    t_peak = max(0.0, t0_s + peak_idx * us_resolution_s)
    pa_mm = 0.5 * velocity_m_s * t_peak * 1000.0
    ang_rad = np.deg2rad(angle_deg)
    unfolded_depth_mm = pa_mm * float(np.cos(ang_rad))
    da_mm = fold_depth(unfolded_depth_mm, thickness_mm)
    sa_mm = pa_mm * float(np.sin(ang_rad))

    return OmniPcReadout(
        scan_mm=scan_mm,
        index_mm=index_mm,
        angle_deg=angle_deg,
        amp_pct=amp_pct,
        da1_mm=da_mm,
        pa1_mm=pa_mm,
        sa1_mm=sa_mm,
        tof_us=t_peak * 1e6,
        peak_sample_idx=peak_idx,
        has_data=has_data,
        is_saturated=is_sat,
        no_synchro=no_sync,
    )
