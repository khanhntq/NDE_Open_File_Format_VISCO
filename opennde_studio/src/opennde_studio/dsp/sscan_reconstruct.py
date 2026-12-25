"""High-speed Polar-to-Cartesian PAUT S-Scan reconstructor with cached bilinear lookup tables.

Precomputes the (beam, sample) bilinear gather coordinates once per group geometry so every
cursor movement along the weld renders a full antialiased sectorial/linear S-Scan fan in < 1.5 ms.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opennde_studio.dsp.scaling import scale_values
from opennde_studio.models import BeamInfo, DatasetInfo


@dataclass(slots=True)
class SScanImage:
    """Reconstructed Cartesian S-Scan image ready for PyQtGraph ImageItem."""

    image: np.ndarray  # Shape (nx, ny) -> x = V lateral (mm), y = W depth (mm), NaN outside fan
    v_min_mm: float
    v_max_mm: float
    w_min_mm: float
    w_max_mm: float


class SScanReconstructor:
    """Fast LUT-based PAUT Sectorial/Linear S-Scan reconstructor."""

    def __init__(
        self,
        dataset: DatasetInfo,
        *,
        nx: int = 320,
        ny: int = 240,
        thickness_mm: float = 25.0,
    ) -> None:
        self.dataset = dataset
        self.nx = nx
        self.ny = ny
        self.thickness_mm = thickness_mm

        beam_dim = dataset.beam_dimension
        us_dim = dataset.ultrasound_dimension
        if beam_dim is None or not beam_dim.beams or us_dim is None:
            self._enabled = False
            self.v_min_mm, self.v_max_mm = -40.0, 40.0
            self.w_min_mm, self.w_max_mm = 0.0, max(50.0, 2.0 * thickness_mm)
            return

        self._enabled = True
        self.beams: list[BeamInfo] = beam_dim.beams
        self.us_offset_s = us_dim.offset
        self.us_res_s = us_dim.resolution
        self.n_samples = us_dim.quantity
        self._build_lookup_table()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _build_lookup_table(self) -> None:
        beams = self.beams
        n_beams = len(beams)

        angles_deg = np.array([b.refracted_angle for b in beams], dtype=np.float64)
        # Skew sign: 90° shoots in +V direction, 270° shoots in -V direction
        skew_signs = np.array(
            [-1.0 if (180.0 < (b.skew_angle % 360.0) < 360.0) else 1.0 for b in beams],
            dtype=np.float64,
        )
        v_exits_mm = np.array([b.v_offset * 1000.0 for b in beams], dtype=np.float64)
        velocities_mm_s = np.array([b.velocity * 1000.0 for b in beams], dtype=np.float64)
        t_beam_off = np.array([b.ultrasound_offset for b in beams], dtype=np.float64)

        t_min = self.us_offset_s
        t_max = self.us_offset_s + (self.n_samples - 1) * self.us_res_s
        r_min_mm = np.maximum(0.0, 0.5 * velocities_mm_s * (t_min - t_beam_off))
        r_max_mm = np.maximum(1.0, 0.5 * velocities_mm_s * (t_max - t_beam_off))

        # Compute bounding box of the acoustic fan in (V, W) mm
        ang_rad = np.deg2rad(angles_deg)
        v_near = v_exits_mm + skew_signs * r_min_mm * np.sin(ang_rad)
        v_far = v_exits_mm + skew_signs * r_max_mm * np.sin(ang_rad)
        w_near = r_min_mm * np.cos(ang_rad)
        w_far = r_max_mm * np.cos(ang_rad)

        pad_v = 8.0
        self.v_min_mm = float(min(v_exits_mm.min(), v_near.min(), v_far.min(), -25.0) - pad_v)
        self.v_max_mm = float(max(v_exits_mm.max(), v_near.max(), v_far.max(), 25.0) + pad_v)
        self.w_min_mm = 0.0
        self.w_max_mm = float(max(w_far.max(), self.thickness_mm * 2.1, 30.0))

        # Build Cartesian grid (nx, ny)
        v_grid = np.linspace(self.v_min_mm, self.v_max_mm, self.nx, dtype=np.float64)
        w_grid = np.linspace(self.w_min_mm, self.w_max_mm, self.ny, dtype=np.float64)
        VV, WW = np.meshgrid(v_grid, w_grid, indexing="ij")  # shape (nx, ny)

        # Detect sectorial vs linear formation
        angle_span = float(angles_deg.max() - angles_deg.min())
        is_sectorial = n_beams >= 2 and angle_span > 1.0

        if is_sectorial:
            # Sort beam indices by increasing refracted angle
            order = np.argsort(angles_deg)
            ang_sorted = angles_deg[order]
            v0_sorted = v_exits_mm[order]
            vel_sorted = velocities_mm_s[order]
            t0_sorted = t_beam_off[order]
            sign_mean = float(np.sign(np.mean(skew_signs))) or 1.0

            # Effective virtual origin (average exit point; refined iteratively in 1 step for high precision)
            v0_mean = float(np.mean(v0_sorted))
            dv = (VV - v0_mean) * sign_mean
            theta_est = np.rad2deg(np.arctan2(dv, np.maximum(WW, 1e-6)))
            # Refine exit point v0(theta) for wedge curvature / aperture shift
            v0_pixel = np.interp(theta_est, ang_sorted, v0_sorted)
            dv = (VV - v0_pixel) * sign_mean
            theta_deg = np.rad2deg(np.arctan2(dv, np.maximum(WW, 1e-6)))
            radius_mm = np.hypot(dv, WW)

            # Map theta_deg -> fractional sorted beam index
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

            vel_px = vel_sorted[b_lo_s]
            t0_px = t0_sorted[b_lo_s]
            t_px = (2.0 * radius_mm / np.maximum(vel_px, 1.0)) + t0_px
            s_frac = (t_px - self.us_offset_s) / max(self.us_res_s, 1e-12)

            valid &= (s_frac >= 0.0) & (s_frac <= self.n_samples - 1)
            s_lo = np.clip(np.floor(s_frac).astype(np.int32), 0, self.n_samples - 1)
            s_hi = np.clip(s_lo + 1, 0, self.n_samples - 1)
            ws = np.clip(s_frac - s_lo, 0.0, 1.0).astype(np.float32)

            # Map back to original unsorted beam indices
            self._b0 = order[b_lo_s]
            self._b1 = order[b_hi_s]
            self._wb = wb
            self._s0 = s_lo
            self._s1 = s_hi
            self._ws = ws
            self._valid = valid
        else:
            # Linear PAUT formation (constant angle, beams translated along V)
            order = np.argsort(v_exits_mm)
            v0_sorted = v_exits_mm[order]
            ang_rad_0 = float(np.deg2rad(angles_deg[0]))
            sign_0 = float(skew_signs[0])
            vel_0 = float(velocities_mm_s[0])
            t0_0 = float(t_beam_off[0])

            # Project (VV, WW) back to surface exit coordinate v_exit = VV - sign * WW * tan(angle)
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
            radius_mm = WW / max(np.cos(ang_rad_0), 1e-3)
            t_px = (2.0 * radius_mm / max(vel_0, 1.0)) + t0_0
            s_frac = (t_px - self.us_offset_s) / max(self.us_res_s, 1e-12)

            valid = (
                (beam_frac >= 0.0)
                & (beam_frac <= n_beams - 1)
                & (s_frac >= 0.0)
                & (s_frac <= self.n_samples - 1)
                & (WW >= 0.0)
            )
            b_lo_s = np.clip(np.floor(beam_frac).astype(np.int32), 0, n_beams - 1)
            b_hi_s = np.clip(b_lo_s + 1, 0, n_beams - 1)
            self._b0 = order[b_lo_s]
            self._b1 = order[b_hi_s]
            self._wb = np.clip(beam_frac - b_lo_s, 0.0, 1.0).astype(np.float32)
            self._s0 = np.clip(np.floor(s_frac).astype(np.int32), 0, self.n_samples - 1)
            self._s1 = np.clip(self._s0 + 1, 0, self.n_samples - 1)
            self._ws = np.clip(s_frac - self._s0, 0.0, 1.0).astype(np.float32)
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
        # Use magnitude for bipolar RF signals in sectorial display
        if self.dataset.data_value.unit_min < 0.0:
            scaled = np.abs(scaled)

        v00 = scaled[self._b0, self._s0]
        v01 = scaled[self._b0, self._s1]
        v10 = scaled[self._b1, self._s0]
        v11 = scaled[self._b1, self._s1]

        top = (1.0 - self._ws) * v00 + self._ws * v01
        bot = (1.0 - self._ws) * v10 + self._ws * v11
        img = (1.0 - self._wb) * top + self._wb * bot
        img = np.where(self._valid, img, np.nan).astype(np.float32)

        return SScanImage(
            image=img,
            v_min_mm=self.v_min_mm,
            v_max_mm=self.v_max_mm,
            w_min_mm=self.w_min_mm,
            w_max_mm=self.w_max_mm,
        )

    def beam_ray_polyline_mm(self, beam_idx: int) -> tuple[np.ndarray, np.ndarray]:
        """Return (v_mm, w_mm) line endpoints for highlighting the active beam angle on S-Scan."""
        if not self._enabled or not self.beams:
            return np.array([]), np.array([])
        b = self.beams[int(np.clip(beam_idx, 0, len(self.beams) - 1))]
        sign = -1.0 if (180.0 < (b.skew_angle % 360.0) < 360.0) else 1.0
        v0 = b.v_offset * 1000.0
        ang = np.deg2rad(b.refracted_angle)
        t_max = self.us_offset_s + (self.n_samples - 1) * self.us_res_s - b.ultrasound_offset
        r_max = max(1.0, 0.5 * b.velocity * t_max * 1000.0)
        return np.array([v0, v0 + sign * r_max * np.sin(ang)]), np.array([0.0, r_max * np.cos(ang)])

    def fan_boundary_polylines_mm(self) -> list[tuple[np.ndarray, np.ndarray]]:
        """Return boundary lines (min-angle ray, max-angle ray, far arc) for S-Scan frame overlay."""
        if not self._enabled or len(self.beams) < 2:
            return []
        order = np.argsort([b.refracted_angle for b in self.beams])
        first_ray = self.beam_ray_polyline_mm(int(order[0]))
        last_ray = self.beam_ray_polyline_mm(int(order[-1]))
        arc_v: list[float] = []
        arc_w: list[float] = []
        for idx in order:
            rv, rw = self.beam_ray_polyline_mm(int(idx))
            arc_v.append(float(rv[-1]))
            arc_w.append(float(rw[-1]))
        return [first_ray, last_ray, (np.array(arc_v), np.array(arc_w))]
