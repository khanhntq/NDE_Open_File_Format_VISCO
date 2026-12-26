"""4-Pane Linked Analysis Workspace in OmniPC layout (TL: C-Scan, BL: B-Scan, TR: S-Scan, BR: Vertical A-Scan)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from opennde_studio.dsp import (
    DEFAULT_PALETTE_NAME,
    CScanResult,
    OmniPcReadout,
    SScanReconstructor,
    composite_bscan_results,
    compute_bscan_result,
    compute_cscan_chunked,
    compute_cscan_index_bounds,
    compute_gate_readout,
    compute_weld_overlay,
    scale_values,
    skew_sign_for_angle,
)
from opennde_studio.i18n import i18n, tr
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import GateInfo, GroupInfo, NdeDocument
from opennde_studio.ui.views.ascan_view import AScanView
from opennde_studio.ui.views.bscan_view import BScanView
from opennde_studio.ui.views.cscan_view import CScanView
from opennde_studio.ui.views.sscan_view import SScanView


class AnalysisWorkspace(QWidget):
    """Synchronized OmniPC-style A-B-C-S inspection workspace with 4-way linked viewport zoom."""

    readout_updated = Signal(object, object)  # (OmniPcReadout, gain_db: float | None)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reader: NdeFileReader | None = None
        self._doc: NdeDocument | None = None
        self._group: GroupInfo | None = None
        self._dual_groups: list[GroupInfo] = []
        self._reconstructors: list[SScanReconstructor] = []
        self._cscan: CScanResult | None = None
        self._cscan_source_group_idx: np.ndarray | None = None

        self._scan_idx = 0
        self._beam_idx = 0
        self._v_idx = 0
        self._cscan_sec_idx = 0
        self._merged_bscan = True
        self._bscan_y_axis_kind = "depth_mm"
        self._corrected_cscan = False
        self._corrected_v_cursor_mm: float | None = None
        self._cursor_depth_mm: float | None = None
        self._palette_name = DEFAULT_PALETTE_NAME
        self._gate_a_start_s = 8.0e-6
        self._gate_a_len_s = 20.0e-6
        self._gate_a_thresh = 20.0
        self._native_gate_a: GateInfo | None = None
        self._gate_a_custom = False

        self._syncing_splitters = False
        self._syncing_zoom = False
        self._last_sscan_target_range: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._last_sscan_view_range: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._last_status_kwargs: dict[str, object] | None = None

        self._build_ui()
        self._wire_linked_zoom()
        i18n.language_changed.connect(self._reemit_status_message)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(0)

        self.cscan_view = CScanView()
        self.sscan_view = SScanView()
        self.bscan_view = BScanView()
        self.ascan_view = AScanView()

        for view in (self.cscan_view, self.sscan_view, self.bscan_view, self.ascan_view):
            view.setMinimumWidth(180)

        # OmniPC 4-Pane Layout:
        #   Top-Left: C-Scan    | Top-Right: S-Scan
        #   Bot-Left: B-Scan    | Bot-Right: A-Scan (Vertical: Y=Depth/Time, X=Amplitude %)
        self.top_split = QSplitter(Qt.Orientation.Horizontal)
        self.top_split.setChildrenCollapsible(False)
        self.top_split.addWidget(self.cscan_view)
        self.top_split.addWidget(self.sscan_view)
        self.top_split.setSizes([620, 440])

        self.bot_split = QSplitter(Qt.Orientation.Horizontal)
        self.bot_split.setChildrenCollapsible(False)
        self.bot_split.addWidget(self.bscan_view)
        self.bot_split.addWidget(self.ascan_view)
        self.bot_split.setSizes([620, 440])

        # Keep C-Scan & B-Scan left columns pixel-aligned whenever user drags either horizontal divider
        self.top_split.splitterMoved.connect(self._on_top_splitter_moved)
        self.bot_split.splitterMoved.connect(self._on_bot_splitter_moved)

        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.addWidget(self.top_split)
        self.main_split.addWidget(self.bot_split)
        self.main_split.setSizes([380, 360])

        lay.addWidget(self.main_split)

        self.cscan_view.cursor_selected.connect(self._on_cscan_cursor)
        self.bscan_view.scan_index_selected.connect(self._on_scan_selected)
        self.bscan_view.depth_selected.connect(self._on_bscan_depth_selected)
        self.sscan_view.beam_clicked.connect(self._on_beam_selected)
        self.sscan_view.point_clicked.connect(self._on_sscan_point_clicked)
        self.ascan_view.depth_selected.connect(self._on_ascan_depth_selected)

    def _sync_splitter_columns(self) -> None:
        if self._syncing_splitters:
            return
        sizes = self.top_split.sizes()
        if sum(sizes) <= 0:
            return
        if self.bot_split.sizes() == sizes:
            return
        self._syncing_splitters = True
        try:
            self.bot_split.setSizes(sizes)
        finally:
            self._syncing_splitters = False

    def showEvent(self, event) -> None:  # type: ignore[override]
        self._syncing_zoom = True
        try:
            super().showEvent(event)
            self._sync_splitter_columns()
        finally:
            self._syncing_zoom = False

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        self._syncing_zoom = True
        try:
            super().resizeEvent(event)
            self._sync_splitter_columns()
        finally:
            self._syncing_zoom = False

    def _on_top_splitter_moved(self, _pos: int, _index: int) -> None:
        if self._syncing_splitters or not self.bot_split.isVisible():
            return
        if self.cscan_view.isVisible() and self.sscan_view.isVisible() and self.bscan_view.isVisible() and self.ascan_view.isVisible():
            self._syncing_splitters = True
            self.bot_split.setSizes(self.top_split.sizes())
            self._syncing_splitters = False

    def _on_bot_splitter_moved(self, _pos: int, _index: int) -> None:
        if self._syncing_splitters or not self.top_split.isVisible():
            return
        if self.cscan_view.isVisible() and self.sscan_view.isVisible() and self.bscan_view.isVisible() and self.ascan_view.isVisible():
            self._syncing_splitters = True
            self.top_split.setSizes(self.bot_split.sizes())
            self._syncing_splitters = False

    # ------------------------------------------------------------------
    # 4-Way Linked Viewport Zooming (A-Scan <-> B-Scan <-> C-Scan <-> S-Scan)
    # ------------------------------------------------------------------

    def _wire_linked_zoom(self) -> None:
        c_vb = self.cscan_view.plot.plotItem.vb
        b_vb = self.bscan_view.plot.plotItem.vb
        s_vb = self.sscan_view.plot.plotItem.vb
        a_vb = self.ascan_view.plot.plotItem.vb

        c_vb.sigXRangeChanged.connect(self._on_cscan_x_zoomed)
        c_vb.sigYRangeChanged.connect(self._on_cscan_y_zoomed)
        b_vb.sigXRangeChanged.connect(self._on_bscan_x_zoomed)
        b_vb.sigYRangeChanged.connect(self._on_bscan_y_zoomed)
        s_vb.sigRangeChanged.connect(self._on_sscan_zoomed)
        a_vb.sigYRangeChanged.connect(self._on_ascan_y_zoomed)

    def _snapshot_sscan_target_range(self) -> tuple[tuple[float, float], tuple[float, float]]:
        vb = self.sscan_view.plot.plotItem.vb
        tr = vb.state.get("targetRange")
        if tr and len(tr) >= 2 and len(tr[0]) >= 2 and len(tr[1]) >= 2:
            return ((float(tr[0][0]), float(tr[0][1])), (float(tr[1][0]), float(tr[1][1])))
        vr = self.sscan_view.plot.viewRange()
        return ((float(vr[0][0]), float(vr[0][1])), (float(vr[1][0]), float(vr[1][1])))

    def _snapshot_sscan_view_range(self) -> tuple[tuple[float, float], tuple[float, float]]:
        vr = self.sscan_view.plot.viewRange()
        return ((float(vr[0][0]), float(vr[0][1])), (float(vr[1][0]), float(vr[1][1])))

    def _record_sscan_range(self) -> None:
        self._last_sscan_target_range = self._snapshot_sscan_target_range()
        self._last_sscan_view_range = self._snapshot_sscan_view_range()

    @staticmethod
    def _sscan_target_matches(
        a: tuple[tuple[float, float], tuple[float, float]],
        b: tuple[tuple[float, float], tuple[float, float]] | None,
    ) -> bool:
        if b is None:
            return False
        return (
            abs(a[0][0] - b[0][0]) <= 1e-6
            and abs(a[0][1] - b[0][1]) <= 1e-6
            and abs(a[1][0] - b[1][0]) <= 1e-6
            and abs(a[1][1] - b[1][1]) <= 1e-6
        )

    def reset_all_zoom(self) -> None:
        """Reset all 4 linked viewports (C-Scan, B-Scan, S-Scan, A-Scan) to their full data bounds."""
        self._syncing_zoom = True
        try:
            self.cscan_view.reset_zoom()
            self.bscan_view.reset_zoom()
            self.sscan_view.reset_zoom()
            self.ascan_view.reset_zoom()
            self._record_sscan_range()
        finally:
            self._syncing_zoom = False

    def _on_cscan_x_zoomed(self, _vb, x_range: tuple[float, float]) -> None:
        if self._syncing_zoom:
            return
        x0, x1 = float(min(x_range)), float(max(x_range))
        if x1 - x0 <= 1e-6:
            return
        self._syncing_zoom = True
        try:
            self.bscan_view.plot.setXRange(x0, x1, padding=0.0)
        finally:
            self._syncing_zoom = False

    def _on_cscan_y_zoomed(self, _vb, y_range: tuple[float, float]) -> None:
        if self._syncing_zoom or not self._reconstructors or self._cscan is None:
            return
        kind = self._cscan.secondary_axis_kind
        scale = self._bscan_to_depth_factor()
        if kind in ("v_mm", "corrected_v_mm"):
            # Linear PAUT or Volume-Corrected C-Scan: C-Scan Y (Index V mm) maps 1:1 to S-Scan X (Index V mm)
            # AND frames the overlapping TrueDepth W band on S-Scan, B-Scan, and A-Scan.
            v_lo, v_hi = float(min(y_range)), float(max(y_range))
            if v_hi - v_lo <= 1e-6:
                return
            w_bounds = self._sscan_w_bounds_for_v_band(v_lo, v_hi)
            need_slice_refresh = False
            self._syncing_zoom = True
            try:
                self.sscan_view.plot.setXRange(v_lo, v_hi, padding=0.0)
                if w_bounds is not None:
                    sync_w0 = max(0.0, w_bounds[0])
                    sync_w1 = max(sync_w0 + 0.5, w_bounds[1])
                    self.sscan_view.plot.setYRange(sync_w0, sync_w1, padding=0.0)
                    self.bscan_view.plot.setYRange(sync_w0 / scale, sync_w1 / scale, padding=0.0)
                    self.ascan_view.plot.setYRange(sync_w0, sync_w1, padding=0.0)
                self._record_sscan_range()
                svx0, svx1 = self._last_sscan_view_range[0]
                swy0, swy1 = self._last_sscan_view_range[1]
                need_slice_refresh = self._maybe_sync_beam_from_sscan_box(svx0, svx1, swy0, swy1)
            finally:
                self._syncing_zoom = False
            if need_slice_refresh:
                self._refresh_slice_views(reset_range=False)
            return
        if kind != "angle":
            return
        ang_lo, ang_hi = float(min(y_range)), float(max(y_range))
        bounds = self._sscan_bounds_for_angle_band(ang_lo, ang_hi)
        if bounds is None:
            return
        v_lo, v_hi, w_lo, w_hi = bounds
        sync_w0 = max(0.0, w_lo)
        sync_w1 = max(sync_w0 + 0.5, w_hi)
        need_slice_refresh = self._maybe_sync_beam_to_angle_band(ang_lo, ang_hi)
        scale = self._bscan_to_depth_factor()
        self._syncing_zoom = True
        try:
            self.sscan_view.plot.setXRange(v_lo, v_hi, padding=0.0)
            self.sscan_view.plot.setYRange(sync_w0, sync_w1, padding=0.0)
            self._record_sscan_range()
            self.bscan_view.plot.setYRange(sync_w0 / scale, sync_w1 / scale, padding=0.0)
            self.ascan_view.plot.setYRange(sync_w0, sync_w1, padding=0.0)
        finally:
            self._syncing_zoom = False
        if need_slice_refresh:
            self._refresh_slice_views(reset_range=False)

    def _bscan_to_depth_factor(self) -> float:
        """Conversion factor mapping B-Scan Y coordinates to active-beam TrueDepth W (mm)."""
        if self._bscan_y_axis_kind != "sound_path_mm":
            return 1.0
        ds = self._group.primary_ascan_dataset if self._group else None
        if ds is None or ds.beam_dimension is None or not ds.beam_dimension.beams:
            return 1.0
        beams = ds.beam_dimension.beams
        b = beams[int(np.clip(self._beam_idx, 0, len(beams) - 1))]
        return max(abs(float(np.cos(np.deg2rad(b.refracted_angle)))), 0.05)

    def _on_bscan_x_zoomed(self, _vb, x_range: tuple[float, float]) -> None:
        if self._syncing_zoom:
            return
        x0, x1 = float(min(x_range)), float(max(x_range))
        if x1 - x0 <= 1e-6:
            return
        self._syncing_zoom = True
        try:
            self.cscan_view.plot.setXRange(x0, x1, padding=0.0)
        finally:
            self._syncing_zoom = False

    def _on_bscan_y_zoomed(self, _vb, y_range: tuple[float, float]) -> None:
        if self._syncing_zoom:
            return
        y0, y1 = float(min(y_range)), float(max(y_range))
        if y1 - y0 <= 1e-6:
            return
        scale = self._bscan_to_depth_factor()
        w0, w1 = y0 * scale, y1 * scale
        self._syncing_zoom = True
        try:
            self.ascan_view.plot.setYRange(w0, w1, padding=0.0)
            # Center aspect-locked S-Scan X on the active beam segment inside [w0, w1]
            # so the indication stays dead-center instead of drifting to the fan midpoint.
            v_bounds = self._sscan_v_bounds_for_depth_band(w0, w1, single_beam_only=True)
            if v_bounds is not None:
                self.sscan_view.plot.setXRange(v_bounds[0], v_bounds[1], padding=0.0)
            self.sscan_view.plot.setYRange(w0, w1, padding=0.0)
            self._record_sscan_range()
            self._sync_cscan_y_from_sscan_view()
        finally:
            self._syncing_zoom = False

    def _on_sscan_zoomed(self, _vb, ranges: list[list[float]]) -> None:
        if self._syncing_zoom or not self.isVisible() or len(ranges) < 2:
            return
        cur_view = (
            (float(min(ranges[0])), float(max(ranges[0]))),
            (float(min(ranges[1])), float(max(ranges[1]))),
        )
        cur_target = self._snapshot_sscan_target_range()
        if (
            self._sscan_target_matches(cur_view, self._last_sscan_view_range)
            and self._sscan_target_matches(cur_target, self._last_sscan_target_range)
        ):
            return
        self._last_sscan_target_range = cur_target
        self._last_sscan_view_range = cur_view
        vx0, vx1 = cur_view[0]
        wy0, wy1 = cur_view[1]
        if wy1 - wy0 <= 1e-6:
            return
        # Clamp synced B-Scan & A-Scan depth to physical >= 0 mm (avoid negative air padding from 1:1 aspect lock)
        sync_y0 = max(0.0, wy0)
        sync_y1 = max(sync_y0 + 0.5, wy1)
        scale = self._bscan_to_depth_factor()
        need_slice_refresh = False
        self._syncing_zoom = True
        try:
            self.bscan_view.plot.setYRange(sync_y0 / scale, sync_y1 / scale, padding=0.0)
            self.ascan_view.plot.setYRange(sync_y0, sync_y1, padding=0.0)
            self._sync_cscan_y_from_sscan_box(vx0, vx1, wy0, wy1)
            need_slice_refresh = self._maybe_sync_beam_from_sscan_box(vx0, vx1, wy0, wy1)
        finally:
            self._syncing_zoom = False
        if need_slice_refresh:
            self._refresh_slice_views(reset_range=False)

    def _on_ascan_y_zoomed(self, _vb, y_range: tuple[float, float]) -> None:
        if self._syncing_zoom:
            return
        y0, y1 = float(min(y_range)), float(max(y_range))
        if y1 - y0 <= 1e-6:
            return
        scale = self._bscan_to_depth_factor()
        self._syncing_zoom = True
        try:
            self.bscan_view.plot.setYRange(y0 / scale, y1 / scale, padding=0.0)
            v_bounds = self._sscan_v_bounds_for_depth_band(y0, y1, single_beam_only=True)
            if v_bounds is not None:
                self.sscan_view.plot.setXRange(v_bounds[0], v_bounds[1], padding=0.0)
            self.sscan_view.plot.setYRange(y0, y1, padding=0.0)
            self._record_sscan_range()
            self._sync_cscan_y_from_sscan_view()
        finally:
            self._syncing_zoom = False

    @staticmethod
    def _sample_beam_vw(
        recon: SScanReconstructor, beam_idx: int, n_pts: int = 20
    ) -> tuple[np.ndarray, np.ndarray]:
        """Sample (Index V mm, TrueDepth W mm) along a beam ray within its recorded ultrasound range."""
        b = recon.beams[beam_idx]
        sign = skew_sign_for_angle(b.skew_angle)
        v0 = recon.beam_exit_v_mm(beam_idx)
        ang_r = np.deg2rad(b.refracted_angle)
        t_min = recon.us_offset_s + b.ultrasound_offset
        t_max = t_min + max(1, recon.n_samples - 1) * recon.us_res_s
        r_min = max(0.0, 0.5 * b.velocity * t_min * 1000.0)
        r_max = max(r_min + 0.5, 0.5 * b.velocity * t_max * 1000.0)
        rs = np.linspace(r_min, r_max, n_pts)
        vs = v0 + sign * rs * float(np.sin(ang_r))
        ws = rs * float(np.cos(ang_r))
        return vs, ws

    def _sscan_v_bounds_for_depth_band(
        self, w_lo: float, w_hi: float, *, single_beam_only: bool = False
    ) -> tuple[float, float] | None:
        """Compute Index V (mm) extent covering the active beam (or all beams) inside TrueDepth [w_lo, w_hi]."""
        v_pts: list[float] = []
        for recon in self._reconstructors:
            if not recon.enabled or not recon.beams:
                continue
            indices = (
                [int(np.clip(self._beam_idx, 0, len(recon.beams) - 1))]
                if single_beam_only
                else range(len(recon.beams))
            )
            for bi in indices:
                b = recon.beams[bi]
                sign = skew_sign_for_angle(b.skew_angle)
                v0 = recon.beam_exit_v_mm(bi)
                ang_r = np.deg2rad(b.refracted_angle)
                cos_a = float(np.cos(ang_r))
                if abs(cos_a) < 0.05:
                    continue
                t_min = recon.us_offset_s + b.ultrasound_offset
                t_max = t_min + max(1, recon.n_samples - 1) * recon.us_res_s
                bw_min = max(0.0, 0.5 * b.velocity * t_min * 1000.0 * cos_a)
                bw_max = max(bw_min + 0.2, 0.5 * b.velocity * t_max * 1000.0 * cos_a)
                lo = max(bw_min, w_lo)
                hi = min(bw_max, w_hi)
                if hi < lo:
                    continue
                tan_a = float(np.tan(ang_r))
                v_pts.extend([v0 + sign * lo * tan_a, v0 + sign * hi * tan_a])
        if len(v_pts) < 2:
            return None
        v_lo, v_hi = min(v_pts), max(v_pts)
        if v_hi - v_lo < 1.0:
            mid = 0.5 * (v_lo + v_hi)
            v_lo, v_hi = mid - 1.5, mid + 1.5
        return (v_lo, v_hi)

    def _sscan_w_bounds_for_v_band(self, v_lo: float, v_hi: float) -> tuple[float, float] | None:
        """Compute TrueDepth W (mm) extent of beam samples falling inside Index V [v_lo, v_hi]."""
        w_pts: list[float] = []
        for recon in self._reconstructors:
            if not recon.enabled or not recon.beams:
                continue
            for bi in range(len(recon.beams)):
                vs, ws = self._sample_beam_vw(recon, bi, n_pts=24)
                mask = (vs >= v_lo) & (vs <= v_hi)
                if np.any(mask):
                    w_sel = ws[mask]
                    w_pts.extend([float(w_sel.min()), float(w_sel.max())])
        if len(w_pts) < 2:
            return None
        w_lo, w_hi = max(0.0, min(w_pts)), max(w_pts)
        if w_hi - w_lo < 0.5:
            w_hi = w_lo + 1.0
        return (w_lo, w_hi)

    def _sscan_bounds_for_angle_band(
        self, ang_lo: float, ang_hi: float
    ) -> tuple[float, float, float, float] | None:
        """Compute physical (v_min, v_max, w_min, w_max) in mm covered by beams inside [ang_lo, ang_hi]."""
        v_pts: list[float] = []
        w_pts: list[float] = []
        for recon in self._reconstructors:
            if not recon.enabled or not recon.beams:
                continue
            for bi, b in enumerate(recon.beams):
                if not (ang_lo - 0.5 <= b.refracted_angle <= ang_hi + 0.5):
                    continue
                vs, ws = self._sample_beam_vw(recon, bi, n_pts=2)
                v_pts.extend([float(vs[0]), float(vs[-1])])
                w_pts.extend([float(ws[0]), float(ws[-1])])
        if len(v_pts) < 2 or len(w_pts) < 2:
            return None
        v_lo, v_hi = min(v_pts), max(v_pts)
        w_lo, w_hi = min(w_pts), max(w_pts)
        if v_hi - v_lo < 1.0:
            v_lo -= 2.0
            v_hi += 2.0
        if w_hi - w_lo < 1.0:
            w_lo = max(0.0, w_lo - 1.0)
            w_hi += 1.0
        return (v_lo, v_hi, w_lo, w_hi)

    def _maybe_sync_beam_to_angle_band(self, ang_lo: float, ang_hi: float) -> bool:
        """Keep active A-Scan beam inside the visible C-Scan angle band."""
        if not self._reconstructors or not self._reconstructors[0].beams:
            return False
        beams = self._reconstructors[0].beams
        cur_b = beams[int(np.clip(self._beam_idx, 0, len(beams) - 1))]
        if ang_lo - 0.5 <= cur_b.refracted_angle <= ang_hi + 0.5:
            return False
        in_band = [i for i, b in enumerate(beams) if ang_lo - 0.5 <= b.refracted_angle <= ang_hi + 0.5]
        if not in_band:
            return False
        mid_ang = 0.5 * (ang_lo + ang_hi)
        best_i = min(in_band, key=lambda idx: abs(beams[idx].refracted_angle - mid_ang))
        if best_i != self._beam_idx:
            self._beam_idx = best_i
            return True
        return False

    def _maybe_sync_beam_from_sscan_box(
        self, vx0: float, vx1: float, wy0: float, wy1: float
    ) -> bool:
        """Switch active A-Scan beam to the nearest visible beam if S-Scan zoom/pan excludes current beam."""
        if not self._reconstructors or not self._reconstructors[0].beams:
            return False
        recon = self._reconstructors[0]
        beams = recon.beams
        cur_idx = int(np.clip(self._beam_idx, 0, len(beams) - 1))
        vs_c, ws_c = self._sample_beam_vw(recon, cur_idx, n_pts=20)
        if np.any((vs_c >= vx0) & (vs_c <= vx1) & (ws_c >= wy0) & (ws_c <= wy1)):
            return False
        vc, wc = 0.5 * (vx0 + vx1), 0.5 * (wy0 + wy1)
        best_idx = cur_idx
        best_dist = float("inf")
        for bi in range(len(beams)):
            vs, ws = self._sample_beam_vw(recon, bi, n_pts=20)
            mask = (vs >= vx0) & (vs <= vx1) & (ws >= wy0) & (ws <= wy1)
            if np.any(mask):
                d = float(np.min((vs[mask] - vc) ** 2 + (ws[mask] - wc) ** 2))
                if d < best_dist:
                    best_dist = d
                    best_idx = bi
        if best_idx != self._beam_idx:
            self._beam_idx = best_idx
            return True
        return False

    def _sync_cscan_y_from_sscan_view(self) -> None:
        """Sync C-Scan Y-range from the actual visible S-Scan viewport box."""
        if self._cscan is None or not self._reconstructors:
            return
        vr = self._snapshot_sscan_view_range()
        self._sync_cscan_y_from_sscan_box(vr[0][0], vr[0][1], vr[1][0], vr[1][1])

    def _sync_cscan_y_from_sscan_box(
        self, vx0: float, vx1: float, wy0: float, wy1: float
    ) -> None:
        """Sync C-Scan Y-range (Beam Angle for Sectorial or Index V for Linear/Corrected) from S-Scan box."""
        if self._cscan is None or not self._reconstructors:
            return

        if self._cscan.secondary_axis_kind in ("v_mm", "corrected_v_mm"):
            if vx1 - vx0 >= 0.5:
                self.cscan_view.plot.setYRange(vx0, vx1, padding=0.0)
            return

        if self._cscan.secondary_axis_kind != "angle":
            return

        visible_angles: list[float] = []
        for recon in self._reconstructors:
            if not recon.enabled or not recon.beams:
                continue
            for bi, b in enumerate(recon.beams):
                vs, ws = self._sample_beam_vw(recon, bi, n_pts=16)
                if np.any((vs >= vx0) & (vs <= vx1) & (ws >= wy0) & (ws <= wy1)):
                    visible_angles.append(b.refracted_angle)

        if len(visible_angles) >= 2:
            a_lo, a_hi = min(visible_angles), max(visible_angles)
            if a_hi - a_lo >= 0.5:
                self.cscan_view.plot.setYRange(a_lo, a_hi, padding=0.0)

    # ------------------------------------------------------------------
    # Group & Layout Management
    # ------------------------------------------------------------------

    @staticmethod
    def find_dual_sided_paut_groups(doc: NdeDocument) -> list[GroupInfo]:
        """Return complementary opposite-skew PAUT groups (e.g. 90° & 270°) if present."""
        paut_groups: list[tuple[float, int, GroupInfo]] = []
        for g in doc.groups:
            ds = g.primary_ascan_dataset
            if ds and ds.beam_dimension and ds.beam_dimension.beams:
                skew = ds.beam_dimension.beams[0].skew_angle % 360.0
                paut_groups.append((skew, len(ds.beam_dimension.beams), g))
        if len(paut_groups) < 2:
            return []
        # Require opposite skews (~180° apart) with compatible beam count so Linear 0° + Sectorial 90° aren't merged
        for i in range(len(paut_groups)):
            sk_a, nb_a, g_a = paut_groups[i]
            matched = [g_a]
            for j in range(i + 1, len(paut_groups)):
                sk_b, nb_b, g_b = paut_groups[j]
                diff = abs(((sk_a - sk_b) % 360.0) - 180.0)
                if diff <= 25.0 and nb_a == nb_b:
                    matched.append(g_b)
            if len(matched) >= 2:
                return matched
        return []

    def set_layout_preset(self, preset: str) -> None:
        if preset == "A-B-C-S":
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
            self.cscan_view.setVisible(True)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(True)
            self.ascan_view.setVisible(True)
        elif preset == "A-C-S":
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
            self.cscan_view.setVisible(True)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(False)
            self.ascan_view.setVisible(True)
        elif preset == "B-S-A":
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
            self.cscan_view.setVisible(False)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(True)
            self.ascan_view.setVisible(True)
        elif preset == "C-Scan":
            self.top_split.setVisible(True)
            self.bot_split.setVisible(False)
            self.cscan_view.setVisible(True)
            self.sscan_view.setVisible(False)
            self.bscan_view.setVisible(False)
            self.ascan_view.setVisible(False)

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self.cscan_view.set_palette(palette_name)
        self.sscan_view.set_palette(palette_name)
        self.ascan_view.set_palette(palette_name)
        is_bip = (
            self._group is not None
            and self._group.primary_ascan_dataset is not None
            and self._group.primary_ascan_dataset.data_value.unit_min < 0.0
        )
        self.bscan_view.set_palette(palette_name, is_bipolar=is_bip)

    def set_video_smooth(self, enabled: bool) -> None:
        """Toggle viewport-adaptive bicubic Video Smooth on B/C/S-Scan (A-Scan stays 100% raw)."""
        self.cscan_view.set_video_smooth(enabled)
        self.bscan_view.set_video_smooth(enabled)
        self.sscan_view.set_video_smooth(enabled)

    def set_smooth_model(self, model: str) -> None:
        """Select bicubic interpolation model ('catmull_rom_clamped' or 'bspline_sigg_hadwiger') for B/C/S-Scan."""
        self.cscan_view.set_smooth_model(model)
        self.bscan_view.set_smooth_model(model)
        self.sscan_view.set_smooth_model(model)

    def flush_viewport_resamples(self) -> None:
        """Immediately synchronize viewport-adaptive bicubic images across C, B, and S views."""
        self.cscan_view.flush_viewport_resample()
        self.bscan_view.flush_viewport_resample()
        self.sscan_view.flush_viewport_resample()

    def set_merged_bscan(self, merged: bool) -> None:
        self._merged_bscan = bool(merged)
        if self._reader is None or self._group is None:
            return
        cur_x = self.bscan_view.plot.viewRange()[0]
        self._syncing_zoom = True
        try:
            self._refresh_bscan(reset_range=True)
            if cur_x[1] > cur_x[0]:
                self.bscan_view.plot.setXRange(float(cur_x[0]), float(cur_x[1]), padding=0.0)
        finally:
            self._syncing_zoom = False

    def set_corrected_cscan(self, corrected: bool) -> None:
        """Switch C-Scan between Uncorrected (Angle / VPA) and Volume-Corrected (Index Axis V mm)."""
        self._corrected_cscan = bool(corrected)
        self._corrected_v_cursor_mm = None
        if self._reader is None or self._group is None:
            return
        cur_x = self.cscan_view.plot.viewRange()[0]
        self._syncing_zoom = True
        try:
            self._refresh_cscan(reset_range=True)
            if cur_x[1] > cur_x[0]:
                self.cscan_view.plot.setXRange(float(cur_x[0]), float(cur_x[1]), padding=0.0)
            self._refresh_slice_views(reset_range=False)
        finally:
            self._syncing_zoom = False

    def set_weld_overlay_visible(self, visible: bool) -> None:
        self.sscan_view.set_weld_overlay_visible(visible)
        self.cscan_view.set_weld_overlay_visible(visible)

    def set_cscan_mode(self, mode: str) -> None:
        self.cscan_view.set_display_mode(mode)

    def _refresh_sscan_gate_a(self) -> None:
        """Compute physical (V, W) Gate A start/end curves for every active S-Scan reconstructor."""
        if not self._reconstructors or self._group is None:
            self.sscan_view.set_gate_a_curves([])
            return
        gate_a = self._active_gate_a()
        groups = self._dual_groups if len(self._dual_groups) >= 2 else [self._group]
        curves: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        for grp_i, recon in zip(groups, self._reconstructors):
            if not recon.enabled or not recon.beams:
                continue
            ds_i = grp_i.primary_ascan_dataset
            us_dim = ds_i.ultrasound_dimension if ds_i else None
            if us_dim is None:
                continue
            g_use = gate_a if (self._gate_a_custom or grp_i is self._group) else (grp_i.primary_gate or gate_a)
            vs_s, ws_s, vs_e, ws_e = [], [], [], []
            for bi, b in enumerate(recon.beams):
                sign = skew_sign_for_angle(b.skew_angle)
                v0 = recon.beam_exit_v_mm(bi)
                ang_r = np.deg2rad(b.refracted_angle)
                sin_a = float(np.sin(ang_r))
                cos_a = float(np.cos(ang_r))
                t_min = recon.us_offset_s + b.ultrasound_offset
                t_max = t_min + max(1, recon.n_samples - 1) * recon.us_res_s
                if self._gate_a_custom:
                    t_s = self._gate_a_start_s
                    t_len = self._gate_a_len_s
                else:
                    t_s = g_use.start_for_beam(bi)
                    t_len = g_use.length_for_beam(bi)
                if t_len <= 0.0:
                    t_s = t_min
                    t_len = max(0.0, t_max - t_min)
                t_e = t_s + t_len
                r_s = max(0.0, 0.5 * b.velocity * max(t_min, min(t_max, t_s)) * 1000.0)
                r_e = max(r_s, 0.5 * b.velocity * max(t_min, min(t_max, t_e)) * 1000.0)
                vs_s.append(v0 + sign * r_s * sin_a)
                ws_s.append(r_s * cos_a)
                vs_e.append(v0 + sign * r_e * sin_a)
                ws_e.append(r_e * cos_a)
            if len(vs_s) >= 2:
                curves.append(
                    (
                        np.asarray(vs_s, dtype=np.float64),
                        np.asarray(ws_s, dtype=np.float64),
                        np.asarray(vs_e, dtype=np.float64),
                        np.asarray(ws_e, dtype=np.float64),
                    )
                )
        self.sscan_view.set_gate_a_curves(curves)

    def set_gate_a(self, start_us: float, length_us: float, threshold_pct: float) -> None:
        self._gate_a_custom = True
        self._gate_a_start_s = start_us * 1e-6
        self._gate_a_len_s = length_us * 1e-6
        self._gate_a_thresh = threshold_pct
        self._corrected_v_cursor_mm = None
        self._refresh_sscan_gate_a()
        self._refresh_cscan(reset_range=self._corrected_cscan)
        self._refresh_slice_views(reset_range=False)

    def load_reader(
        self,
        reader: NdeFileReader,
        group_index: int = 0,
        *,
        dual_sided_combined: bool = False,
    ) -> tuple[float, float, float]:
        self._reader = reader
        self._doc = reader.document
        if dual_sided_combined:
            return self.select_dual_sided_combined()
        return self.select_group(group_index)

    def select_dual_sided_combined(self) -> tuple[float, float, float]:
        """Display opposite-skew PAUT groups (e.g. 90° + 270°) simultaneously on one S-Scan weld view."""
        if self._reader is None or self._doc is None:
            return (8.0, 20.0, 20.0)
        dual = self.find_dual_sided_paut_groups(self._doc)
        if len(dual) < 2:
            return self.select_group(0)

        self._dual_groups = dual
        self._group = dual[0]
        self._corrected_v_cursor_mm = None
        self._cursor_depth_mm = None
        ds0 = self._group.primary_ascan_dataset
        if ds0 is None:
            return (8.0, 20.0, 20.0)

        self._syncing_zoom = True
        try:
            self._init_gate_from_group(self._group)
            thickness_mm = (
                self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
            )

            probes_recons = [
                SScanReconstructor(g.primary_ascan_dataset, nx=16, ny=16, thickness_mm=thickness_mm)
                for g in dual
                if g.primary_ascan_dataset is not None
            ]
            shared_bounds = (
                min(r.v_min_mm for r in probes_recons),
                max(r.v_max_mm for r in probes_recons),
                min(r.w_min_mm for r in probes_recons),
                max(r.w_max_mm for r in probes_recons),
            )
            self._reconstructors = [
                SScanReconstructor(
                    g.primary_ascan_dataset,
                    nx=360,
                    ny=240,
                    thickness_mm=thickness_mm,
                    bounds_mm=shared_bounds,
                )
                for g in dual
                if g.primary_ascan_dataset is not None
            ]
            overlay = compute_weld_overlay(self._doc.primary_specimen, max_depth_mm=shared_bounds[3])
            self.cscan_view.set_weld_overlay(overlay)
            skews_str = " + ".join(
                f"{g.primary_ascan_dataset.beam_dimension.beams[0].skew_angle:.0f}°"
                for g in dual
                if g.primary_ascan_dataset and g.primary_ascan_dataset.beam_dimension
            )
            self.sscan_view.configure_multi_geometry(
                self._reconstructors,
                overlay,
                title_text=f"S-SCAN  (Dual-Sided Combined: {skews_str})",
            )
            self._refresh_sscan_gate_a()

            self._refresh_cscan(reset_range=True)
            self._pick_initial_cursor()
            self._refresh_bscan(reset_range=True)
            self._refresh_slice_views(reset_range=True)
            self._record_sscan_range()
        finally:
            self._syncing_zoom = False
        return (self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh)

    def select_group(self, group_index: int) -> tuple[float, float, float]:
        if self._reader is None or self._doc is None or not self._doc.groups:
            return (8.0, 20.0, 20.0)

        self._dual_groups = []
        self._corrected_v_cursor_mm = None
        self._cursor_depth_mm = None
        idx = int(np.clip(group_index, 0, len(self._doc.groups) - 1))
        self._group = self._doc.groups[idx]
        ds = self._group.primary_ascan_dataset
        if ds is None:
            self.status_message.emit(f"Group {self._group.name} không có dataset AScanAmplitude.")
            return (8.0, 20.0, 20.0)

        self._syncing_zoom = True
        try:
            self._init_gate_from_group(self._group)
            thickness_mm = (
                self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
            )
            recon = SScanReconstructor(ds, nx=320, ny=240, thickness_mm=thickness_mm)
            self._reconstructors = [recon]
            overlay = compute_weld_overlay(self._doc.primary_specimen, max_depth_mm=recon.w_max_mm)
            self.cscan_view.set_weld_overlay(overlay)
            self.sscan_view.configure_geometry(
                recon,
                overlay,
                group_name=self._group.name,
                modality_label=self._group.modality_label,
            )
            self._refresh_sscan_gate_a()

            self._refresh_cscan(reset_range=True)
            self._pick_initial_cursor()
            self._refresh_bscan(reset_range=True)
            self._refresh_slice_views(reset_range=True)
            self._record_sscan_range()
        finally:
            self._syncing_zoom = False
        return (self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh)

    def _init_gate_from_group(self, group: GroupInfo) -> None:
        ds = group.primary_ascan_dataset
        us_dim = ds.ultrasound_dimension if ds else None
        beams = ds.beam_dimension.beams if (ds and ds.beam_dimension) else []
        mid_beam = len(beams) // 2 if beams else 0
        beam_t0 = beams[mid_beam].ultrasound_offset if beams else 0.0
        t0_mid = (us_dim.offset if us_dim is not None else 0.0) + beam_t0
        full_len = (us_dim.quantity * us_dim.resolution) if us_dim is not None else 20.0e-6

        self._gate_a_custom = False
        g0 = group.primary_gate
        if g0 is not None:
            self._native_gate_a = g0
            g_start = g0.start_for_beam(mid_beam)
            g_len = g0.length_for_beam(mid_beam)
            if g_len <= 0.0:
                g_start = t0_mid
                g_len = full_len
            self._gate_a_start_s = g_start
            self._gate_a_len_s = g_len
            self._gate_a_thresh = g0.threshold
        else:
            self._native_gate_a = None
            self._gate_a_start_s = t0_mid
            self._gate_a_len_s = full_len
            self._gate_a_thresh = 20.0

    def _pick_initial_cursor(self) -> None:
        ds = self._group.primary_ascan_dataset if self._group else None
        if self._cscan is not None and np.any(np.isfinite(self._cscan.peak_amp_pct)):
            flat_best = int(np.nanargmax(self._cscan.peak_amp_pct))
            best_s, best_sec = np.unravel_index(flat_best, self._cscan.peak_amp_pct.shape)
            self._scan_idx = int(best_s)
            self._cscan_sec_idx = int(best_sec)
            if self._cscan.is_corrected:
                self._corrected_v_cursor_mm = float(self._cscan.secondary_coords[best_sec])
                if self._cscan.dominant_beam_idx is not None:
                    b_win = int(self._cscan.dominant_beam_idx[best_s, best_sec])
                    if b_win >= 0:
                        self._beam_idx = b_win
                    elif self._cscan.fallback_beam_idx is not None and best_sec < self._cscan.fallback_beam_idx.size:
                        fb = int(self._cscan.fallback_beam_idx[best_sec])
                        if fb >= 0:
                            self._beam_idx = fb
            elif self._cscan.sec_to_v_idx is not None and best_sec < self._cscan.sec_to_v_idx.size:
                self._v_idx = int(self._cscan.sec_to_v_idx[best_sec])
                if self._cscan.sec_to_beam_idx is not None and best_sec < self._cscan.sec_to_beam_idx.size:
                    self._beam_idx = int(self._cscan.sec_to_beam_idx[best_sec])
                else:
                    self._beam_idx = 0
            elif ds and ds.beam_dimension:
                self._beam_idx = int(np.clip(best_sec, 0, max(0, len(ds.beam_dimension.beams) - 1)))
            else:
                self._beam_idx = 0
                self._v_idx = int(best_sec)
        elif ds:
            self._scan_idx = (ds.scan_dimension.quantity // 2) if ds.scan_dimension else 0
            self._beam_idx = (len(ds.beam_dimension.beams) // 2) if ds.beam_dimension else 0
            self._cscan_sec_idx = self._beam_idx

    def _active_gate_a(self) -> GateInfo:
        if not self._gate_a_custom and self._native_gate_a is not None:
            return self._native_gate_a
        is_bipolar = (
            self._group is not None
            and self._group.primary_ascan_dataset is not None
            and self._group.primary_ascan_dataset.data_value.unit_min < 0.0
        )
        return GateInfo(
            gate_id=0,
            name="Gate A",
            geometry="SoundPath",
            threshold=self._gate_a_thresh,
            threshold_polarity="Absolute" if is_bipolar else "Positive",
            start=self._gate_a_start_s,
            length=self._gate_a_len_s,
        )

    def _refresh_cscan(self, *, reset_range: bool = True) -> None:
        if self._reader is None or self._group is None:
            return
        gate_a = self._active_gate_a()
        custom_start = self._gate_a_start_s if self._gate_a_custom else None
        custom_len = self._gate_a_len_s if self._gate_a_custom else None
        if len(self._dual_groups) >= 2:
            v_bounds_shared: tuple[float, float] | None = None
            n_v_shared: int | None = None
            if self._corrected_cscan:
                b_list = [
                    b
                    for g in self._dual_groups
                    if (
                        b := compute_cscan_index_bounds(
                            g,
                            gate=gate_a,
                            gate_start_s=custom_start,
                            gate_length_s=custom_len,
                        )
                    )
                    is not None
                ]
                if b_list:
                    v_min_u = min(b[0] for b in b_list)
                    v_max_u = max(b[1] for b in b_list)
                    v_bounds_shared = (v_min_u, v_max_u)
                    n_v_shared = int(np.clip(round((v_max_u - v_min_u) / 0.25) + 1, 80, 240))

            results = [
                compute_cscan_chunked(
                    self._reader,
                    g,
                    gate=gate_a,
                    gate_start_s=custom_start,
                    gate_length_s=custom_len,
                    v_index=self._v_idx,
                    corrected=self._corrected_cscan,
                    v_bounds_mm=v_bounds_shared,
                    n_v_bins=n_v_shared,
                )
                for g in self._dual_groups
            ]
            base = results[0]
            comp_amp = base.peak_amp_pct.copy()
            comp_tof = base.peak_tof_us.copy()
            comp_mask = base.has_data_mask.copy()
            comp_dom = base.dominant_beam_idx.copy() if base.dominant_beam_idx is not None else None
            comp_fb = base.fallback_beam_idx.copy() if base.fallback_beam_idx is not None else None
            src_idx = np.zeros(comp_amp.shape, dtype=np.int32)
            for g_i, r_other in enumerate(results[1:], start=1):
                if r_other.peak_amp_pct.shape == comp_amp.shape:
                    take = np.nan_to_num(r_other.peak_amp_pct, nan=-1.0) > np.nan_to_num(comp_amp, nan=-1.0)
                    comp_amp = np.where(take, r_other.peak_amp_pct, comp_amp)
                    comp_tof = np.where(take, r_other.peak_tof_us, comp_tof)
                    src_idx = np.where(take, g_i, src_idx)
                    comp_mask |= r_other.has_data_mask
                    if comp_dom is not None and r_other.dominant_beam_idx is not None:
                        comp_dom = np.where(take, r_other.dominant_beam_idx, comp_dom)
                    if comp_fb is not None and r_other.fallback_beam_idx is not None:
                        comp_fb = np.where(comp_fb < 0, r_other.fallback_beam_idx, comp_fb)
            self._cscan_source_group_idx = src_idx
            self._cscan = CScanResult(
                peak_amp_pct=comp_amp,
                peak_tof_us=comp_tof,
                has_data_mask=comp_mask,
                scan_coords_mm=base.scan_coords_mm,
                secondary_coords=base.secondary_coords,
                secondary_label=base.secondary_label,
                secondary_axis_kind=base.secondary_axis_kind,
                is_corrected=base.is_corrected,
                sec_to_v_idx=base.sec_to_v_idx,
                sec_to_beam_idx=base.sec_to_beam_idx,
                dominant_beam_idx=comp_dom,
                fallback_beam_idx=comp_fb,
            )
            title_grp = "Dual 90°+270°"
        else:
            self._cscan_source_group_idx = None
            self._cscan = compute_cscan_chunked(
                self._reader,
                self._group,
                gate=gate_a,
                gate_start_s=custom_start,
                gate_length_s=custom_len,
                v_index=self._v_idx,
                corrected=self._corrected_cscan,
            )
            title_grp = self._group.name

        if not self._gate_a_custom and gate_a.starts:
            gate_desc = "Gate A (TD)" if gate_a.geometry == "TrueDepth" else f"Gate A ({gate_a.geometry})"
        else:
            gate_desc = f"Gate A [{self._gate_a_start_s * 1e6:.1f}–{(self._gate_a_start_s + self._gate_a_len_s) * 1e6:.1f} µs]"
        self.cscan_view.set_cscan(
            self._cscan, group_name=title_grp, gate_desc=gate_desc, reset_range=reset_range
        )

    def _refresh_bscan(self, *, reset_range: bool = True) -> None:
        if self._reader is None or self._group is None or self._group.primary_ascan_dataset is None:
            return
        ds = self._group.primary_ascan_dataset
        is_bipolar = ds.data_value.unit_min < 0.0
        res = compute_bscan_result(
            self._reader,
            self._group,
            beam_index=self._beam_idx,
            v_index=self._v_idx,
            merged=self._merged_bscan,
        )
        if len(self._dual_groups) >= 2 and self._merged_bscan:
            results = [res]
            for other_g in self._dual_groups[1:]:
                if other_g.primary_ascan_dataset is not None:
                    results.append(
                        compute_bscan_result(
                            self._reader, other_g, beam_index=self._beam_idx, v_index=self._v_idx, merged=True
                        )
                    )
            res = composite_bscan_results(results, is_bipolar=is_bipolar)

        self._bscan_y_axis_kind = res.y_axis_kind
        ang = (
            ds.beam_dimension.beams[int(np.clip(self._beam_idx, 0, len(ds.beam_dimension.beams) - 1))].refracted_angle
            if ds.beam_dimension and ds.beam_dimension.beams
            else 0.0
        )
        grp_lbl = "Dual-Sided Combined" if len(self._dual_groups) >= 2 else self._group.name
        self.bscan_view.set_bscan_data(
            res.data,
            res.scan_mm,
            res.y_mm,
            group_name=grp_lbl,
            merged=self._merged_bscan,
            angle_deg=ang,
            y_axis_kind=res.y_axis_kind,
            us_per_mm=res.us_per_mm,
            is_bipolar=is_bipolar,
            palette_name=self._palette_name,
            reset_range=reset_range,
        )

    def _refresh_slice_views(self, *, reset_range: bool = False) -> None:
        if self._reader is None or self._doc is None or self._group is None:
            return
        ds0 = self._group.primary_ascan_dataset
        if ds0 is None or ds0.scan_dimension is None or ds0.ultrasound_dimension is None:
            return

        scan_dim = ds0.scan_dimension
        self._scan_idx = int(np.clip(self._scan_idx, 0, max(0, scan_dim.quantity - 1)))
        scan_mm = (scan_dim.offset + self._scan_idx * scan_dim.resolution) * 1000.0

        # S-Scan update (single or Dual-Sided Combined, directly from raw polar slices for sharp deep zoom!)
        if len(self._dual_groups) >= 2 and len(self._reconstructors) == len(self._dual_groups):
            recon_slices = []
            b_indices = []
            for grp_i, recon in zip(self._dual_groups, self._reconstructors):
                g_ds = grp_i.primary_ascan_dataset
                if g_ds is None:
                    continue
                r_slice = self._reader.read_scan_slice(g_ds, self._scan_idx, self._v_idx)
                recon_slices.append((recon, r_slice))
                n_b = len(g_ds.beam_dimension.beams) if g_ds.beam_dimension else 1
                b_indices.append(int(np.clip(self._beam_idx, 0, max(0, n_b - 1))))
            self.sscan_view.update_multi_sscan_polar(
                recon_slices, b_indices, use_full_bounds=reset_range
            )
        elif self._reconstructors:
            raw_slice = self._reader.read_scan_slice(ds0, self._scan_idx, self._v_idx)
            self.sscan_view.update_sscan_polar(
                self._reconstructors[0],
                raw_slice,
                self._beam_idx,
                use_full_bounds=reset_range,
            )

        # In Dual-Sided Combined mode, display A-Scan & Readout from whichever side produced the C-Scan peak!
        active_group = self._group
        if (
            len(self._dual_groups) >= 2
            and self._cscan_source_group_idx is not None
            and self._scan_idx < self._cscan_source_group_idx.shape[0]
        ):
            raw_sec_i = self._cscan_sec_idx if (self._cscan is not None and self._cscan.is_corrected) else self._beam_idx
            sec_i = int(np.clip(raw_sec_i, 0, self._cscan_source_group_idx.shape[1] - 1))
            dom_idx = int(self._cscan_source_group_idx[self._scan_idx, sec_i])
            if 0 <= dom_idx < len(self._dual_groups):
                active_group = self._dual_groups[dom_idx]

        ds = active_group.primary_ascan_dataset or ds0
        us_dim = ds.ultrasound_dimension
        if us_dim is None:
            return

        raw_slice = self._reader.read_scan_slice(ds, self._scan_idx, self._v_idx)
        beam = None
        if ds.beam_dimension and ds.beam_dimension.beams and raw_slice.ndim >= 2:
            self._beam_idx = int(np.clip(self._beam_idx, 0, len(ds.beam_dimension.beams) - 1))
            beam = ds.beam_dimension.beams[self._beam_idx]
            raw_1d = raw_slice[self._beam_idx]
        else:
            raw_1d = raw_slice.ravel()

        ascan_scaled = scale_values(raw_1d, ds.data_value)
        t0_s = us_dim.offset + (beam.ultrasound_offset if beam else 0.0)
        time_us = (t0_s + np.arange(us_dim.quantity, dtype=np.float64) * us_dim.resolution) * 1e6

        vel = beam.velocity if beam else active_group.velocity
        ang_deg = beam.refracted_angle if beam else 0.0
        cos_ang = abs(float(np.cos(np.deg2rad(ang_deg))))
        if cos_ang < 0.05:
            cos_ang = 1.0
        mm_per_us = 0.5 * vel * cos_ang * 1e-3
        us_per_mm = 1.0 / max(mm_per_us, 1e-9)
        depth_mm = time_us * mm_per_us

        status_val: int | None = None
        status_dv = None
        st_ds = active_group.ascan_status_dataset
        if st_ds is not None and st_ds.path in self._reader.h5:
            st_slice = self._reader.read_status_slice(st_ds, self._scan_idx, self._v_idx)
            status_dv = st_ds.data_value
            if st_slice.ndim >= 1 and st_slice.size > self._beam_idx:
                status_val = int(st_slice.ravel()[self._beam_idx])
            elif st_slice.size > 0:
                status_val = int(st_slice.ravel()[0])

        thickness_mm = (
            self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
        )
        gate_a = self._active_gate_a()
        custom_start = self._gate_a_start_s if self._gate_a_custom else None
        custom_len = self._gate_a_len_s if self._gate_a_custom else None
        ro: OmniPcReadout = compute_gate_readout(
            ascan_scaled,
            us_dim.offset,
            us_dim.resolution,
            vel,
            scan_mm=scan_mm,
            index_mm=0.0,
            thickness_mm=thickness_mm,
            beam=beam,
            gate=gate_a,
            gate_start_s=custom_start,
            gate_length_s=custom_len,
            beam_idx=self._beam_idx,
            status_val=status_val,
            status_dv=status_dv,
        )

        ga_start_s = self._gate_a_start_s if self._gate_a_custom else gate_a.start_for_beam(self._beam_idx)
        ga_len_s = self._gate_a_len_s if self._gate_a_custom else gate_a.length_for_beam(self._beam_idx)
        if ga_len_s <= 0.0:
            ga_start_s = t0_s
            ga_len_s = us_dim.quantity * us_dim.resolution
        gate_a_depth = (
            ga_start_s * 1e6 * mm_per_us,
            (ga_start_s + ga_len_s) * 1e6 * mm_per_us,
            gate_a.threshold,
        )

        gate_b_depth = None
        gb = active_group.secondary_gate
        if gb is not None:
            gb_start = gb.start_for_beam(self._beam_idx)
            gb_len = gb.length_for_beam(self._beam_idx)
            if gb_len > 0.0:
                gate_b_depth = (
                    gb_start * 1e6 * mm_per_us,
                    (gb_start + gb_len) * 1e6 * mm_per_us,
                    gb.threshold,
                )

        peak_pt = (
            (float(ascan_scaled[ro.peak_sample_idx]), float(depth_mm[ro.peak_sample_idx]))
            if ro.has_data and depth_mm.size > ro.peak_sample_idx
            else None
        )
        self.ascan_view.update_waveform(
            depth_mm,
            ascan_scaled,
            group_name=active_group.name,
            angle_deg=ro.angle_deg,
            scan_mm=scan_mm,
            us_per_mm=us_per_mm,
            gate_a_depth=gate_a_depth,
            gate_b_depth=gate_b_depth,
            peak_pt=peak_pt,
            is_bipolar=ds.data_value.unit_min < 0.0,
            has_data=ro.has_data,
            reset_range=reset_range,
        )

        # Compute synchronized TrueDepth W cursor & active beam Index V on S-Scan
        d_min = float(depth_mm[0]) if depth_mm.size else 0.0
        d_max = float(depth_mm[-1]) if depth_mm.size > 1 else d_min + 1.0
        if d_max < d_min:
            d_min, d_max = d_max, d_min
        if self._cursor_depth_mm is not None:
            cursor_w_mm = float(np.clip(self._cursor_depth_mm, d_min, d_max))
        elif ro.has_data:
            cursor_w_mm = float(np.clip(ro.da1_mm, d_min, d_max))
        else:
            cursor_w_mm = float(np.clip(0.5 * (gate_a_depth[0] + gate_a_depth[1]), d_min, d_max))

        # Project active beam (Index V) at cursor_w_mm for S-Scan & Corrected C-Scan
        v_cursor_mm = 0.0
        if self._reconstructors:
            recon_idx = 0
            if active_group is not self._group and active_group in self._dual_groups:
                recon_idx = min(self._dual_groups.index(active_group), len(self._reconstructors) - 1)
            recon_act = self._reconstructors[recon_idx]
            if recon_act.beams:
                b_i = int(np.clip(self._beam_idx, 0, len(recon_act.beams) - 1))
                b_act = recon_act.beams[b_i]
                v0_mm = recon_act.beam_exit_v_mm(b_i)
                sign_act = skew_sign_for_angle(b_act.skew_angle)
                v_cursor_mm = v0_mm + sign_act * cursor_w_mm * float(np.tan(np.deg2rad(b_act.refracted_angle)))
        elif beam is not None and ro.has_data:
            v_cursor_mm = beam.v_offset * 1000.0 + skew_sign_for_angle(beam.skew_angle) * ro.sa1_mm

        sec_val = 0.0
        if self._cscan is not None and self._cscan.secondary_coords.size:
            if self._cscan.is_corrected:
                if self._corrected_v_cursor_mm is not None:
                    sec_val = self._corrected_v_cursor_mm
                elif beam is not None:
                    sec_val = v_cursor_mm
                else:
                    sec_val = float(np.mean(self._cscan.secondary_coords))
            elif self._cscan.sec_to_v_idx is not None:
                if self._cscan.sec_to_beam_idx is not None:
                    matches = np.nonzero(
                        (self._cscan.sec_to_v_idx == self._v_idx)
                        & (self._cscan.sec_to_beam_idx == self._beam_idx)
                    )[0]
                else:
                    matches = np.nonzero(self._cscan.sec_to_v_idx == self._v_idx)[0]
                c_i = int(matches[0]) if matches.size else 0
                sec_val = float(self._cscan.secondary_coords[c_i])
            elif ds.beam_dimension:
                sec_val = float(
                    self._cscan.secondary_coords[min(self._beam_idx, len(self._cscan.secondary_coords) - 1)]
                )
            else:
                sec_val = float(
                    self._cscan.secondary_coords[min(self._v_idx, len(self._cscan.secondary_coords) - 1)]
                )

        # Sample exact A-Scan amplitude at the current cursor depth for A% (Gate A) & cursor badge
        cursor_amp_pct: float | None = None
        display_ro = ro
        if ro.has_data and depth_mm.size > 0 and ascan_scaled.size == depth_mm.size:
            cursor_idx = int(np.argmin(np.abs(depth_mm - cursor_w_mm)))
            cursor_amp_pct = float(ascan_scaled[cursor_idx])
            if self._cursor_depth_mm is not None:
                cursor_tof_us = float(time_us[cursor_idx])
                cursor_pa_mm = 0.5 * vel * cursor_tof_us * 1e-3
                cursor_sa_mm = cursor_pa_mm * abs(float(np.sin(np.deg2rad(ang_deg))))
                cursor_da_mm = float(depth_mm[cursor_idx])
                display_ro = replace(
                    ro,
                    amp_pct=cursor_amp_pct,
                    da1_mm=cursor_da_mm,
                    pa1_mm=cursor_pa_mm,
                    sa1_mm=cursor_sa_mm,
                    tof_us=cursor_tof_us,
                    peak_sample_idx=cursor_idx,
                    is_saturated=(abs(cursor_amp_pct) >= 99.5),
                )
            else:
                cursor_amp_pct = float(ro.amp_pct)

        b_scale = self._bscan_to_depth_factor()
        self.cscan_view.set_cursor(scan_mm, sec_val)
        self.bscan_view.set_scan_position_mm(scan_mm)
        self.bscan_view.set_depth_position_mm(cursor_w_mm / b_scale)
        self.ascan_view.set_depth_position_mm(cursor_w_mm, amp_pct=cursor_amp_pct)
        if self._reconstructors:
            self.sscan_view.set_cursor_vw(v_cursor_mm, cursor_w_mm)

        proc = active_group.primary_acquisition_process
        self.readout_updated.emit(display_ro, proc.gain_db if proc else None)
        mode_tag = f"Dual-Sided ({active_group.name})" if len(self._dual_groups) >= 2 else active_group.name
        self._last_status_kwargs = {
            "idx": self._scan_idx + 1,
            "total": scan_dim.quantity,
            "scan": scan_mm,
            "amp": display_ro.amp_pct,
            "da1": display_ro.da1_mm,
            "mode": mode_tag,
        }
        self._reemit_status_message()

    def _reemit_status_message(self, _lang: str = "") -> None:
        if self._last_status_kwargs is not None:
            self.status_message.emit(tr("status.frame", **self._last_status_kwargs))

    def _on_cscan_cursor(self, scan_idx: int, sec_idx: int) -> None:
        old_beam = self._beam_idx
        old_v = self._v_idx
        self._scan_idx = scan_idx
        self._cscan_sec_idx = sec_idx
        self._cursor_depth_mm = None
        if self._cscan is not None and self._cscan.is_corrected:
            if sec_idx < self._cscan.secondary_coords.size:
                self._corrected_v_cursor_mm = float(self._cscan.secondary_coords[sec_idx])
            if (
                self._cscan.dominant_beam_idx is not None
                and scan_idx < self._cscan.dominant_beam_idx.shape[0]
                and sec_idx < self._cscan.dominant_beam_idx.shape[1]
            ):
                b_win = int(self._cscan.dominant_beam_idx[scan_idx, sec_idx])
                if b_win >= 0:
                    self._beam_idx = b_win
                elif (
                    self._cscan.fallback_beam_idx is not None
                    and sec_idx < self._cscan.fallback_beam_idx.size
                    and int(self._cscan.fallback_beam_idx[sec_idx]) >= 0
                ):
                    self._beam_idx = int(self._cscan.fallback_beam_idx[sec_idx])
        elif self._cscan is not None and self._cscan.sec_to_v_idx is not None and sec_idx < self._cscan.sec_to_v_idx.size:
            self._v_idx = int(self._cscan.sec_to_v_idx[sec_idx])
            if self._cscan.sec_to_beam_idx is not None and sec_idx < self._cscan.sec_to_beam_idx.size:
                self._beam_idx = int(self._cscan.sec_to_beam_idx[sec_idx])
        elif self._group and self._group.primary_ascan_dataset and self._group.primary_ascan_dataset.beam_dimension:
            n_b = len(self._group.primary_ascan_dataset.beam_dimension.beams)
            self._beam_idx = int(np.clip(sec_idx, 0, max(0, n_b - 1)))
        else:
            self._v_idx = sec_idx
        if (self._beam_idx != old_beam and not self._merged_bscan) or (self._v_idx != old_v):
            self._refresh_bscan(reset_range=False)
        self._refresh_slice_views(reset_range=False)

    def _on_scan_selected(self, scan_idx: int) -> None:
        self._scan_idx = scan_idx
        self._corrected_v_cursor_mm = None
        self._refresh_slice_views(reset_range=False)

    def _on_bscan_depth_selected(self, y_val_mm: float) -> None:
        scale = self._bscan_to_depth_factor()
        self._cursor_depth_mm = max(0.0, float(y_val_mm) * scale)
        self._corrected_v_cursor_mm = None
        self._refresh_slice_views(reset_range=False)

    def _on_beam_selected(self, beam_idx: int) -> None:
        if beam_idx != self._beam_idx:
            self._beam_idx = beam_idx
            self._corrected_v_cursor_mm = None
            if not self._merged_bscan:
                self._refresh_bscan(reset_range=False)
            self._refresh_slice_views(reset_range=False)

    def _on_sscan_point_clicked(self, v_mm: float, w_mm: float) -> None:
        self._cursor_depth_mm = max(0.0, float(w_mm))
        if self._cscan is not None and self._cscan.is_corrected:
            self._corrected_v_cursor_mm = float(v_mm)
        self._refresh_slice_views(reset_range=False)

    def _on_ascan_depth_selected(self, depth_mm: float) -> None:
        self._cursor_depth_mm = max(0.0, float(depth_mm))
        self._corrected_v_cursor_mm = None
        self._refresh_slice_views(reset_range=False)
