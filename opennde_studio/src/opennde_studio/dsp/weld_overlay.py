"""Weld cross-section (V/U bevel) & skip-leg overlay generator for Evident OmniPC-style S-Scan."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from opennde_studio.models import SpecimenInfo, WeldGeometryInfo


@dataclass(slots=True)
class WeldOverlayGeometry:
    """2D polylines in millimeters (v_mm, w_mm) for S-Scan weld bevel & skip-line overlay."""

    thickness_mm: float
    weld_center_v_mm: float
    specimen_label: str = "Plate"
    skip_depths_mm: list[float] = field(default_factory=list)  # [T, 2T, 3T]
    bevel_polylines_leg1: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    bevel_polylines_leg2: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    cap_polylines: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    haz_polylines: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)


def compute_weld_overlay(
    specimen: SpecimenInfo | None,
    *,
    max_depth_mm: float = 60.0,
) -> WeldOverlayGeometry:
    """Generate V/U-groove bevel overlay lines in Leg 1 (0..T) and mirrored Leg 2 (T..2T)."""
    thickness_mm = (specimen.thickness * 1000.0) if specimen else 25.0
    if thickness_mm <= 0.0:
        thickness_mm = 25.0

    spec_label = "Plate"
    if specimen is not None:
        if specimen.geometry_type == "pipeGeometry":
            if specimen.outer_radius and specimen.outer_radius > 0:
                spec_label = f"Pipe OD={specimen.outer_radius * 2000.0:.1f} mm,"
            else:
                spec_label = "Pipe"
        elif specimen.geometry_type == "barGeometry":
            spec_label = "Bar"

    skip_depths = [k * thickness_mm for k in (1, 2, 3, 4) if k * thickness_mm <= max_depth_mm * 1.05]

    if specimen is None or specimen.weld is None:
        return WeldOverlayGeometry(
            thickness_mm=thickness_mm,
            weld_center_v_mm=0.0,
            specimen_label=spec_label,
            skip_depths_mm=skip_depths,
        )

    weld: WeldGeometryInfo = specimen.weld
    cx = 0.0  # NDE weld coordinate frame places weld centerline at V = 0
    t_mm = thickness_mm
    land_h = min(weld.land_height * 1000.0, t_mm * 0.4)
    # In OmniScan/Evident weldGeometry, `offset` specifies the root opening (gap) at the weld root.
    if weld.offset > 0.0:
        root_gap_half = min(max(0.3, weld.offset * 500.0), max(1.5, t_mm * 0.35))
    else:
        root_gap_half = min(1.5, max(0.4, t_mm * 0.2))

    # Build right half-profile from bottom (w = T) up to top surface (w = 0)
    right_v: list[float] = []
    right_w: list[float] = []

    curr_w = t_mm
    curr_v = root_gap_half
    right_v.append(curr_v)
    right_w.append(curr_w)

    if land_h > 0.05:
        curr_w = max(0.0, t_mm - land_h)
        right_v.append(curr_v)
        right_w.append(curr_w)

    # Collect progressive bevel segments (root, hotPass, fills) or fallback to weldAngle
    segments: list[tuple[float, float]] = []
    if weld.root_height > 0 and weld.root_angle is not None:
        segments.append((weld.root_angle, weld.root_height * 1000.0))
    if weld.hot_pass_height > 0 and weld.hot_pass_angle is not None:
        segments.append((weld.hot_pass_angle, weld.hot_pass_height * 1000.0))
    for fill_ang, fill_h in weld.fills:
        if fill_h > 0:
            segments.append((fill_ang, fill_h * 1000.0))

    if not segments:
        segments = [(weld.weld_angle, curr_w)]

    if weld.bevel_shape == "U":
        # Smooth J/U-bevel curve using 10 sample points
        angle_rad = np.deg2rad(max(5.0, min(weld.weld_angle, 75.0)))
        top_v = curr_v + curr_w * np.tan(angle_rad)
        u_t = np.linspace(0.0, 1.0, 12)[1:]
        for frac in u_t:
            w_pt = curr_w * (1.0 - frac)
            v_pt = curr_v + (top_v - curr_v) * (frac**0.65)
            right_v.append(float(v_pt))
            right_w.append(float(w_pt))
    else:
        for seg_ang, seg_h in segments:
            step_h = min(seg_h, curr_w)
            if step_h <= 1e-4:
                break
            ang_rad = np.deg2rad(max(0.0, min(seg_ang, 75.0)))
            curr_v += step_h * float(np.tan(ang_rad))
            curr_w -= step_h
            right_v.append(curr_v)
            right_w.append(curr_w)
        if curr_w > 0.05:
            ang_rad = np.deg2rad(max(0.0, min(weld.weld_angle, 75.0)))
            curr_v += curr_w * float(np.tan(ang_rad))
            curr_w = 0.0
            right_v.append(curr_v)
            right_w.append(curr_w)

    rv_arr = np.array(right_v, dtype=np.float64)
    rw_arr = np.array(right_w, dtype=np.float64)

    # Apply symmetry (Symmetric, StraightLeft, StraightRight)
    if weld.symmetry == "StraightLeft":
        lv_arr = np.full_like(rv_arr, -root_gap_half)
    else:
        lv_arr = -rv_arr

    if weld.symmetry == "StraightRight":
        rv_arr = np.full_like(rv_arr, root_gap_half)

    leg1_lines = [
        (cx + lv_arr, rw_arr),
        (cx + rv_arr, rw_arr),
        (np.array([cx, cx]), np.array([0.0, t_mm])),  # Weld centerline
    ]

    # Mirror weld cross-section into 2nd leg (T..2T) so reflected bevel echoes align directly
    leg2_lines: list[tuple[np.ndarray, np.ndarray]] = []
    if 2.0 * t_mm <= max_depth_mm * 1.15:
        rw_leg2 = 2.0 * t_mm - rw_arr
        leg2_lines = [
            (cx + lv_arr, rw_leg2),
            (cx + rv_arr, rw_leg2),
            (np.array([cx, cx]), np.array([t_mm, 2.0 * t_mm])),
        ]

    # Upper cap & lower cap arcs (drawn subtly above w=0 and below w=T)
    cap_lines: list[tuple[np.ndarray, np.ndarray]] = []
    if weld.upper_cap_height > 0:
        cap_w = max(weld.upper_cap_width * 1000.0, float(rv_arr[-1] - lv_arr[-1]) + 2.0)
        cap_h = weld.upper_cap_height * 1000.0
        th = np.linspace(0.0, np.pi, 16)
        cap_lines.append((cx + 0.5 * cap_w * np.cos(th), -cap_h * np.sin(th)))

    # Heat Affected Zone (HAZ) parallel outer guides
    haz_lines: list[tuple[np.ndarray, np.ndarray]] = []
    if weld.haz_width > 0:
        hz = weld.haz_width * 1000.0
        haz_lines.append((cx + lv_arr - hz, rw_arr))
        haz_lines.append((cx + rv_arr + hz, rw_arr))

    return WeldOverlayGeometry(
        thickness_mm=t_mm,
        weld_center_v_mm=cx,
        specimen_label=spec_label,
        skip_depths_mm=skip_depths,
        bevel_polylines_leg1=leg1_lines,
        bevel_polylines_leg2=leg2_lines,
        cap_polylines=cap_lines,
        haz_polylines=haz_lines,
    )
