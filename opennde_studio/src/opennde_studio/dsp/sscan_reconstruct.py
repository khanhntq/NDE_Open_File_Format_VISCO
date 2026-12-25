"""High-speed Polar-to-Cartesian PAUT S-Scan reconstructor with cached bilinear lookup tables.

Supports:
- Single-sided PAUT Sectorial/Linear fans (Skew 90° or 270°).
- Runtime skew override (mirroring vCoordinateOffset when switching 90° ↔ 270°).
- Shared Cartesian bounds for simultaneous Dual-Sided (90° + 270°) S-Scan compositing!
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opennde_studio.dsp.scaling import scale_values
from opennde_studio.models import BeamInfo, DatasetInfo


def skew_sign_for_angle(skew_deg: float) -> float:
    """Return +1.0 for +V shooting (e.g. Skew 90°) and -1.0 for -V shooting (e.g. Skew 270°)."""
    norm = skew_deg % 360.0
    return -1.0 if (180.0 < norm < 360.0) else 1.0


def skew_flips_v_axis(orig_skew_deg: float, target_skew_deg: float) -> bool:
    """True when changing skew crosses between +V side (e.g. 90°) and -V side (e.g. 270°)."""
    return skew_sign_for_angle(orig_skew_deg) != skew_sign_for_angle(target_skew_deg)


@dataclass(slots=True)
class SScanImage:
    """Reconstructed Cartesian S-Scan image ready for PyQtGraph ImageItem."""

    image: np.ndarray  # Shape (nx, ny) -> x = V lateral (mm), y = W depth (mm), NaN outside fan
    v_min_mm: float
    v_max_mm: float
    w_min_mm: float
    w_max_mm: float


def composite_sscan_images(images: list[SScanImage]) -> SScanImage:
    """Composite multiple same-grid S-Scan images (e.g. Skew 90° + Skew 270°) via NaN-safe max."""
    if not images:
        return SScanImage(np.zeros((10, 10), dtype=np.float32), -40.0, 40.0, 0.0, 50.0)
    base = images[0]
    if len(images) == 1:
        return base
    acc = base.image.copy()
    for other in images[1:]:
        acc = np.fmax(acc, other.image)
    return SScanImage(
        image=acc.astype(np.float32),
        v_min_mm=base.v_min_mm,
        v_max_mm=base.v_max_mm,
        w_min_mm=base.w_min_mm,
        w_max_mm=base.w_max_mm,
    )


class SScanReconstructor:
    """Fast LUT-based PAUT Sectorial/Linear S-Scan reconstructor."""

    def __init__(
        self,
        dataset: DatasetInfo,
        *,
        nx: int = 320,
        ny: int = 240,
        thickness_mm: float = 25.0,
        skew_override_deg: float | None = None,
        bounds_mm: tuple[float, float, float, float] | None = None,
    ) -> None:
        self.dataset = dataset
        self.nx = nx
        self.ny = ny
        self.thickness_mm = thickness_mm
        self._explicit_bounds = bounds_mm

        beam_dim = dataset.beam_dimension
        us_dim = dataset.ultrasound_dimension
        if beam_dim is None or not beam_dim.beams or us_dim is None:
            self._enabled = False
            if bounds_mm:
                self.v_min_mm, self.v_max_mm, self.w_min_mm, self.w_max_mm = bounds_mm
            else:
                self.v_min_mm, self.v_max_mm = -40.0, 40.0
                self.w_min_mm, self.w_max_mm = 0.0, max(50.0, 2.0 * thickness_mm)
            self.beams: list[BeamInfo] = []
            return

        self._enabled = True
        self.beams = self._apply_skew_override(beam_dim.beams, skew_override_deg)
        self.us_offset_s = us_dim.offset
        self.us_res_s = us_dim.resolution
        self.n_samples = us_dim.quantity
        self._build_lookup_table()

    @staticmethod
    def _apply_skew_override(
        orig_beams: list[BeamInfo],
        skew_override_deg: float | None,
    ) -> list[BeamInfo]:
        if skew_override_deg is None:
            return list(orig_beams)
        out: list[BeamInfo] = []
        for b in orig_beams:
            flip_v = skew_flips_v_axis(b.skew_angle, skew_override_deg)
            out.append(
                BeamInfo(
                    beam_id=b.beam_id,
                    velocity=b.velocity,
                    skew_angle=skew_override_deg,
                    refracted_angle=b.refracted_angle,
                    u_offset=b.u_offset,
                    v_offset=(-b.v_offset if flip_v else b.v_offset),
                    ultrasound_offset=b.ultrasound_offset,
                    beam_delay=b.beam_delay,
                    ascan_start=b.ascan_start,
                    ascan_length=b.ascan_length,
                    gain_offset=b.gain_offset,
                )
            )
        return out

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def bounds_mm(self) -> tuple[float, float, float, float]:
        return (self.v_min_mm, self.v_max_mm, self.w_min_mm, self.w_max_mm)

    def _build_lookup_table(self) -> None:
        beams = self.beams
        n_beams = len(beams)

        angles_deg = np.array([b.refracted_angle for b in beams], dtype=np.float64)
        skew_signs = np.array([skew_sign_for_angle(b.skew_angle) for b in beams], dtype=np.float64)
        v_exits_mm = np.array([b.v_offset * 1000.0 for b in beams], dtype=np.float64)
        velocities_mm_s = np.array([b.velocity * 1000.0 for b in beams], dtype=np.float64)
        t_beam_off = np.array([b.ultrasound_offset for b in beams], dtype=np.float64)

        t_min_beam = self.us_offset_s + t_beam_off
        t_max_beam = self.us_offset_s + t_beam_off + (self.n_samples - 1) * self.us_res_s
        r_min_mm = np.maximum(0.0, 0.5 * velocities_mm_s * t_min_beam)
        r_max_mm = np.maximum(1.0, 0.5 * velocities_mm_s * t_max_beam)

        ang_rad = np.deg2rad(angles_deg)
        v_near = v_exits_mm + skew_signs * r_min_mm * np.sin(ang_rad)
        v_far = v_exits_mm + skew_signs * r_max_mm * np.sin(ang_rad)
        w_far = r_max_mm * np.cos(ang_rad)

        if self._explicit_bounds is not None:
            self.v_min_mm, self.v_max_mm, self.w_min_mm, self.w_max_mm = self._explicit_bounds
        else:
            pad_v = 5.0
            self.v_min_mm = float(min(v_exits_mm.min(), v_near.min(), v_far.min(), -10.0) - pad_v)
            self.v_max_mm = float(max(v_exits_mm.max(), v_near.max(), v_far.max(), 10.0) + pad_v)
            self.w_min_mm = 0.0
            self.w_max_mm = float(max(w_far.max() * 1.05, 5.0))

        v_grid = np.linspace(self.v_min_mm, self.v_max_mm, self.nx, dtype=np.float64)
        w_grid = np.linspace(self.w_min_mm, self.w_max_mm, self.ny, dtype=np.float64)
        VV, WW = np.meshgrid(v_grid, w_grid, indexing="ij")

        angle_span = float(angles_deg.max() - angles_deg.min())
        self.is_sectorial = n_beams >= 2 and angle_span > 1.0

        if self.is_sectorial:
            order = np.argsort(angles_deg)
            ang_sorted = angles_deg[order]
            v0_sorted = v_exits_mm[order]
            vel_sorted = velocities_mm_s[order]
            t0_sorted = t_beam_off[order]
            sign_mean = float(np.sign(np.mean(skew_signs))) or 1.0

            v0_mean = float(np.mean(v0_sorted))
            dv = (VV - v0_mean) * sign_mean
            theta_est = np.rad2deg(np.arctan2(dv, np.maximum(WW, 1e-6)))
            v0_pixel = np.interp(theta_est, ang_sorted, v0_sorted)
            dv = (VV - v0_pixel) * sign_mean
            theta_deg = np.rad2deg(np.arctan2(dv, np.maximum(WW, 1e-6)))
            radius_mm = np.hypot(dv, WW)

            beam_frac = np.interp(
                theta_deg,
                ang_sorted,
                np.arange(n_beams, dtype=np.float64),
                left=-1.0,
                right=-1.0,
            )
            valid = (beam_frac >= 0.0) & (beam_frac <= n_beams - 1) & (WW >= 0.0)

            b_lo_s = np.clip(np.floor(beam_frac).astype(np.int32), 0, n_beams - 1)
            b_hi_s = np.clip(b_lo_s + 1, 0, n_beams - 1)
            wb = np.clip(beam_frac - b_lo_s, 0.0, 1.0).astype(np.float32)

            vel_a = vel_sorted[b_lo_s]
            t0_a = t0_sorted[b_lo_s]
            t_a = 2.0 * radius_mm / np.maximum(vel_a, 1.0)
            s_frac_a = (t_a - (self.us_offset_s + t0_a)) / max(self.us_res_s, 1e-12)

            vel_b = vel_sorted[b_hi_s]
            t0_b = t0_sorted[b_hi_s]
            t_b = 2.0 * radius_mm / np.maximum(vel_b, 1.0)
            s_frac_b = (t_b - (self.us_offset_s + t0_b)) / max(self.us_res_s, 1e-12)

            valid &= (
                (s_frac_a >= 0.0)
                & (s_frac_a <= self.n_samples - 1)
                & (s_frac_b >= 0.0)
                & (s_frac_b <= self.n_samples - 1)
            )
            s0_a = np.clip(np.floor(s_frac_a).astype(np.int32), 0, self.n_samples - 1)
            s1_a = np.clip(s0_a + 1, 0, self.n_samples - 1)
            ws_a = np.clip(s_frac_a - s0_a, 0.0, 1.0).astype(np.float32)

            s0_b = np.clip(np.floor(s_frac_b).astype(np.int32), 0, self.n_samples - 1)
            s1_b = np.clip(s0_b + 1, 0, self.n_samples - 1)
            ws_b = np.clip(s_frac_b - s0_b, 0.0, 1.0).astype(np.float32)

            self._b0 = order[b_lo_s]
            self._b1 = order[b_hi_s]
            self._wb = wb
            self._s0_a = s0_a
            self._s1_a = s1_a
            self._ws_a = ws_a
            self._s0_b = s0_b
            self._s1_b = s1_b
            self._ws_b = ws_b
            self._valid = valid
        else:
            # Linear PAUT / constant-angle beams: check lateral coordinate (V, or U fallback, or uniform spacing)
            lat_mm = v_exits_mm.copy()
            if n_beams >= 2 and float(lat_mm.max() - lat_mm.min()) <= 0.1:
                u_exits_mm = np.array([b.u_offset * 1000.0 for b in beams], dtype=np.float64)
                if float(u_exits_mm.max() - u_exits_mm.min()) > 0.1:
                    lat_mm = u_exits_mm
                else:
                    lat_mm = np.arange(n_beams, dtype=np.float64) - 0.5 * (n_beams - 1)
                if self._explicit_bounds is None:
                    v_near_l = lat_mm + skew_signs * r_min_mm * np.sin(ang_rad)
                    v_far_l = lat_mm + skew_signs * r_max_mm * np.sin(ang_rad)
                    self.v_min_mm = float(min(lat_mm.min(), v_near_l.min(), v_far_l.min(), -10.0) - 5.0)
                    self.v_max_mm = float(max(lat_mm.max(), v_near_l.max(), v_far_l.max(), 10.0) + 5.0)
                    v_grid = np.linspace(self.v_min_mm, self.v_max_mm, self.nx, dtype=np.float64)
                    VV, WW = np.meshgrid(v_grid, w_grid, indexing="ij")

            self._linear_lat_mm = lat_mm
            order = np.argsort(lat_mm)
            v0_sorted = lat_mm[order]
            vel_sorted = velocities_mm_s[order]
            t0_sorted = t_beam_off[order]
            ang_rad_0 = float(np.deg2rad(angles_deg[0]))
            sign_0 = float(skew_signs[0])

            v_proj = VV - sign_0 * WW * np.tan(ang_rad_0)
            if n_beams == 1:
                beam_frac = np.where(np.abs(v_proj - v0_sorted[0]) <= 3.0, 0.0, -1.0)
            else:
                beam_frac = np.interp(
                    v_proj,
                    v0_sorted,
                    np.arange(n_beams, dtype=np.float64),
                    left=-1.0,
                    right=-1.0,
                )

            b_lo_s = np.clip(np.floor(beam_frac).astype(np.int32), 0, n_beams - 1)
            b_hi_s = np.clip(b_lo_s + 1, 0, n_beams - 1)
            wb = np.clip(beam_frac - b_lo_s, 0.0, 1.0).astype(np.float32)

            # Use independent per-beam velocity & ultrasoundOffset for BOTH bracketing beams b0 and b1!
            radius_mm = WW / max(abs(np.cos(ang_rad_0)), 1e-3)
            vel_a = vel_sorted[b_lo_s]
            t0_a = t0_sorted[b_lo_s]
            s_frac_a = (2.0 * radius_mm / np.maximum(vel_a, 1.0) - (self.us_offset_s + t0_a)) / max(
                self.us_res_s, 1e-12
            )

            vel_b = vel_sorted[b_hi_s]
            t0_b = t0_sorted[b_hi_s]
            s_frac_b = (2.0 * radius_mm / np.maximum(vel_b, 1.0) - (self.us_offset_s + t0_b)) / max(
                self.us_res_s, 1e-12
            )

            valid = (
                (beam_frac >= 0.0)
                & (beam_frac <= n_beams - 1)
                & (s_frac_a >= 0.0)
                & (s_frac_a <= self.n_samples - 1)
                & (s_frac_b >= 0.0)
                & (s_frac_b <= self.n_samples - 1)
                & (WW >= 0.0)
            )
            self._b0 = order[b_lo_s]
            self._b1 = order[b_hi_s]
            self._wb = wb
            self._s0_a = np.clip(np.floor(s_frac_a).astype(np.int32), 0, self.n_samples - 1)
            self._s1_a = np.clip(self._s0_a + 1, 0, self.n_samples - 1)
            self._ws_a = np.clip(s_frac_a - self._s0_a, 0.0, 1.0).astype(np.float32)
            self._s0_b = np.clip(np.floor(s_frac_b).astype(np.int32), 0, self.n_samples - 1)
            self._s1_b = np.clip(self._s0_b + 1, 0, self.n_samples - 1)
            self._ws_b = np.clip(s_frac_b - self._s0_b, 0.0, 1.0).astype(np.float32)
            self._valid = valid

    def reconstruct(self, raw_beam_slice: np.ndarray) -> SScanImage:
        """Reconstruct a single 2D [Beam, Ultrasound] raw slice into a Cartesian S-Scan."""
        if not self._enabled:
            return SScanImage(
                image=np.full((self.nx, self.ny), np.nan, dtype=np.float32),
                v_min_mm=self.v_min_mm,
                v_max_mm=self.v_max_mm,
                w_min_mm=self.w_min_mm,
                w_max_mm=self.w_max_mm,
            )

        scaled = scale_values(raw_beam_slice, self.dataset.data_value)
        if scaled.ndim == 1:
            scaled = scaled[None, :]
        if self.dataset.data_value.unit_min < 0.0:
            scaled = np.abs(scaled)

        v00 = scaled[self._b0, self._s0_a]
        v01 = scaled[self._b0, self._s1_a]
        v10 = scaled[self._b1, self._s0_b]
        v11 = scaled[self._b1, self._s1_b]

        top = (1.0 - self._ws_a) * v00 + self._ws_a * v01
        bot = (1.0 - self._ws_b) * v10 + self._ws_b * v11
        img = (1.0 - self._wb) * top + self._wb * bot
        img = np.where(self._valid, img, np.nan).astype(np.float32)

        return SScanImage(
            image=img,
            v_min_mm=self.v_min_mm,
            v_max_mm=self.v_max_mm,
            w_min_mm=self.w_min_mm,
            w_max_mm=self.w_max_mm,
        )

    def beam_exit_v_mm(self, beam_idx: int) -> float:
        idx = int(np.clip(beam_idx, 0, len(self.beams) - 1))
        if not getattr(self, "is_sectorial", True) and hasattr(self, "_linear_lat_mm"):
            return float(self._linear_lat_mm[idx])
        return float(self.beams[idx].v_offset * 1000.0)

    def beam_ray_polyline_mm(self, beam_idx: int) -> tuple[np.ndarray, np.ndarray]:
        """Return (v_mm, w_mm) line endpoints for highlighting the active beam on S-Scan."""
        if not self._enabled or not self.beams:
            return np.array([]), np.array([])
        idx = int(np.clip(beam_idx, 0, len(self.beams) - 1))
        b = self.beams[idx]
        sign = skew_sign_for_angle(b.skew_angle)
        v0 = self.beam_exit_v_mm(idx)
        ang = np.deg2rad(b.refracted_angle)
        t_max = self.us_offset_s + b.ultrasound_offset + (self.n_samples - 1) * self.us_res_s
        r_max = max(1.0, 0.5 * b.velocity * t_max * 1000.0)
        return np.array([v0, v0 + sign * r_max * np.sin(ang)]), np.array([0.0, r_max * np.cos(ang)])

    def fan_boundary_polylines_mm(self) -> list[tuple[np.ndarray, np.ndarray]]:
        """Return boundary lines (outer rays & far arc/base) for S-Scan frame overlay."""
        if not self._enabled or len(self.beams) < 2:
            return []
        if getattr(self, "is_sectorial", True):
            order = np.argsort([b.refracted_angle for b in self.beams])
        else:
            order = np.argsort([self.beam_exit_v_mm(i) for i in range(len(self.beams))])
        first_ray = self.beam_ray_polyline_mm(int(order[0]))
        last_ray = self.beam_ray_polyline_mm(int(order[-1]))
        arc_v: list[float] = []
        arc_w: list[float] = []
        for idx in order:
            rv, rw = self.beam_ray_polyline_mm(int(idx))
            arc_v.append(float(rv[-1]))
            arc_w.append(float(rw[-1]))
        return [first_ray, last_ray, (np.array(arc_v), np.array(arc_w))]
