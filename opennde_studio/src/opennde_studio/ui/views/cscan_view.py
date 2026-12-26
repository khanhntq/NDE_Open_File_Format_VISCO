"""OmniPC-style C-Scan (Top View / Weld Map) viewport with Video Smooth, Linear PAUT support & VI/EN i18n."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import DEFAULT_PALETTE_NAME, get_lut, is_light_palette
from opennde_studio.dsp.gates import CScanResult
from opennde_studio.dsp.interpolation import (
    DEFAULT_SMOOTH_MODEL,
    SMOOTH_MODEL_BSPLINE,
    compute_viewport_resample_grid,
    normalize_smooth_model,
    resample_2d_bicubic,
)
from opennde_studio.dsp.weld_overlay import WeldOverlayGeometry
from opennde_studio.i18n import i18n, tr
from opennde_studio.ui.views.olympus_axis import (
    BOTTOM_AXIS_HEIGHT_PX,
    CURSOR_HOVER_COLOR,
    LEFT_AXIS_WIDTH_PX,
    OlympusAxisItem,
    cursor_color,
    format_cursor_value,
    make_cursor_badge,
    style_cursor_badge,
)

_AXIS_KIND_TO_I18N: dict[str, str] = {
    "angle": "axis.beam_angle",
    "v_mm": "axis.index_v_mm",
    "corrected_v_mm": "axis.index_v_cscan",
    "u_mm": "axis.offset_u_mm",
    "beam_index": "axis.beam_num",
    "channel": "axis.channel",
}


class CScanView(QWidget):
    """Top-view C-Scan weld amplitude/TOF map with Uncorrected/Corrected toggle, Video Smooth & linked crosshairs."""

    cursor_selected = Signal(int, int)  # (scan_idx, secondary_idx)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cscan: CScanResult | None = None
        self._group_name = ""
        self._gate_desc = "Gate A"
        self._mode = "peak"  # "peak" | "tof"
        self._palette_name = DEFAULT_PALETTE_NAME
        self._video_smooth = True
        self._smooth_model = DEFAULT_SMOOTH_MODEL
        self._prepared_raw: np.ndarray | None = None
        self._levels: tuple[float, float] = (0.0, 100.0)
        self._nan_fill: float = 0.0
        self._weld_overlay: WeldOverlayGeometry | None = None
        self._weld_overlay_visible = True
        self._weld_lines: list[pg.InfiniteLine] = []
        self._full_bounds: tuple[float, float, float, float] | None = None
        self._updating_image = False
        self._last_render_key: tuple[object, ...] | None = None
        self._last_vp_render_ts = 0.0
        self._vp_debounce = QTimer(self)
        self._vp_debounce.setSingleShot(True)
        self._vp_debounce.setInterval(20)
        self._vp_debounce.timeout.connect(self._on_vp_debounce_timeout)
        self._build_ui()
        i18n.language_changed.connect(self.retranslate_ui)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QWidget()
        hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hdr.setStyleSheet("background-color: #101D2E; border-bottom: 1px solid #223854;")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(8, 3, 8, 3)
        self.title_label = QLabel(tr("view.cscan_default"))
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self._left_axis = OlympusAxisItem("left", role="vpa")
        self._bottom_axis = OlympusAxisItem("bottom", role="scan")
        self.plot = pg.PlotWidget(
            axisItems={"left": self._left_axis, "bottom": self._bottom_axis}
        )
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.showAxis("right", False)
        self.plot.showAxis("top", False)
        self._left_axis.setWidth(LEFT_AXIS_WIDTH_PX)
        self._bottom_axis.setHeight(BOTTOM_AXIS_HEIGHT_PX)
        self.plot.plotItem.layout.setContentsMargins(0, 1, 2, 1)
        self.plot.getViewBox().setDefaultPadding(0.0)

        self.img_item = pg.ImageItem()
        self.img_item.setLevels((0.0, 100.0))
        self.plot.addItem(self.img_item)

        self.v_line = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=True,
            pen=pg.mkPen(cursor_color(True), width=1.6),
            hoverPen=pg.mkPen(CURSOR_HOVER_COLOR, width=2.2),
        )
        self.h_line = pg.InfiniteLine(
            pos=55.0,
            angle=0,
            movable=True,
            pen=pg.mkPen(cursor_color(True), width=1.4),
            hoverPen=pg.mkPen(CURSOR_HOVER_COLOR, width=2.0),
        )
        self.v_line.sigPositionChanged.connect(self._on_crosshair_moved)
        self.h_line.sigPositionChanged.connect(self._on_crosshair_moved)
        self.plot.addItem(self.v_line)
        self.plot.addItem(self.h_line)

        self.scan_badge = make_cursor_badge("scan", anchor=(0.5, 1.0), z_value=25.0)
        self.sec_badge = make_cursor_badge("vpa", anchor=(0.0, 0.5), z_value=25.0)
        self.plot.addItem(self.scan_badge)
        self.plot.addItem(self.sec_badge)

        self._apply_theme(self._palette_name)
        self.plot.plotItem.vb.sigRangeChanged.connect(self._on_view_range_changed)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _secondary_axis_text(self) -> str:
        if self._cscan is None:
            return tr("axis.beam_angle")
        key = _AXIS_KIND_TO_I18N.get(self._cscan.secondary_axis_kind)
        return tr(key) if key else self._cscan.secondary_label

    def _secondary_axis_role(self) -> str:
        if self._cscan is not None and self._cscan.secondary_axis_kind in (
            "v_mm",
            "corrected_v_mm",
            "u_mm",
        ):
            return "index"
        return "vpa"

    def _apply_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        sec_label = self._secondary_axis_text()
        scan_label = tr("axis.scan_mm")
        sec_role = self._secondary_axis_role()
        self._left_axis.set_olympus_role(sec_role)
        self._bottom_axis.set_olympus_role("scan")
        style_cursor_badge(self.sec_badge, sec_role)
        style_cursor_badge(self.scan_badge, "scan")
        self.plot.setLabel("left", sec_label)
        self.plot.setLabel("bottom", scan_label)
        cur_col = cursor_color(light)
        self.plot.setBackground("#FFFFFF" if light else "#000000")
        self.v_line.setPen(pg.mkPen(cur_col, width=1.6))
        self.h_line.setPen(pg.mkPen(cur_col, width=1.4))
        self.img_item.setLookupTable(get_lut(palette_name))
        self._rebuild_weld_lines()

    def set_weld_overlay(self, overlay: WeldOverlayGeometry | None) -> None:
        self._weld_overlay = overlay
        self._rebuild_weld_lines()

    def set_weld_overlay_visible(self, visible: bool) -> None:
        self._weld_overlay_visible = bool(visible)
        self._rebuild_weld_lines()

    def _rebuild_weld_lines(self) -> None:
        for line in self._weld_lines:
            self.plot.removeItem(line)
        self._weld_lines.clear()

        if (
            not self._weld_overlay_visible
            or self._cscan is None
            or not self._cscan.is_corrected
        ):
            return

        light = is_light_palette(self._palette_name)
        center_color = "#334155" if light else "#94A3B8"
        crown_color = "#111827" if light else "#E2E8F0"
        haz_color = "#B45309" if light else "#F59E0B"

        center_v = self._weld_overlay.weld_center_v_mm if self._weld_overlay is not None else 0.0
        cl = pg.InfiniteLine(
            pos=center_v,
            angle=0,
            movable=False,
            pen=pg.mkPen(center_color, width=1.1, style=Qt.PenStyle.DashDotLine),
        )
        cl.setZValue(5)
        self.plot.addItem(cl)
        self._weld_lines.append(cl)

        if self._weld_overlay is None:
            return

        # Draw Weld Crown / Bevel outer edges & HAZ boundaries projected onto top-down Index Axis V
        if self._weld_overlay.bevel_polylines_leg1:
            all_v = np.concatenate([pts[0] for pts in self._weld_overlay.bevel_polylines_leg1 if pts[0].size])
            if all_v.size:
                for edge_v in (float(all_v.min()), float(all_v.max())):
                    el = pg.InfiniteLine(
                        pos=edge_v,
                        angle=0,
                        movable=False,
                        pen=pg.mkPen(crown_color, width=1.0, style=Qt.PenStyle.DashLine),
                    )
                    el.setZValue(5)
                    self.plot.addItem(el)
                    self._weld_lines.append(el)

        if self._weld_overlay.haz_polylines:
            haz_v = np.concatenate([pts[0] for pts in self._weld_overlay.haz_polylines if pts[0].size])
            if haz_v.size:
                for edge_v in (float(haz_v.min()), float(haz_v.max())):
                    hl = pg.InfiniteLine(
                        pos=edge_v,
                        angle=0,
                        movable=False,
                        pen=pg.mkPen(haz_color, width=0.9, style=Qt.PenStyle.DotLine),
                    )
                    hl.setZValue(4)
                    self.plot.addItem(hl)
                    self._weld_lines.append(hl)

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_theme(self._palette_name)
        if self._cscan is None:
            self.title_label.setText(tr("view.cscan_default"))
        else:
            self._refresh_header()

    def _smooth_tag_text(self) -> str:
        if not self._video_smooth:
            return ""
        if self._smooth_model == SMOOTH_MODEL_BSPLINE:
            return tr("view.smooth_tag_bs")
        return tr("view.smooth_tag_cr")

    def _refresh_header(self) -> None:
        if self._cscan is None:
            return
        cs = self._cscan
        dropouts = int(np.sum(~np.any(cs.has_data_mask, axis=1))) if cs.has_data_mask.size else 0
        corr_tag = " [Corrected]" if cs.is_corrected else ""
        smooth_tag = self._smooth_tag_text()
        self.title_label.setText(f"C-SCAN ({self._group_name} — {self._gate_desc}){corr_tag}{smooth_tag}")
        span_mm = abs(float(cs.scan_coords_mm[-1] - cs.scan_coords_mm[0])) if cs.scan_coords_mm.size > 1 else 0.0
        self.info_label.setText(tr("view.cscan_info", length=span_mm, dropouts=dropouts))

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_theme(palette_name)

    def set_video_smooth(self, enabled: bool) -> None:
        self._video_smooth = bool(enabled)
        self._last_render_key = None
        if self._cscan is not None:
            self._refresh_header()
            self._render_for_viewport(use_full_bounds=False)

    def set_smooth_model(self, model: str) -> None:
        norm = normalize_smooth_model(model)
        if norm == self._smooth_model:
            return
        self._smooth_model = norm
        self._last_render_key = None
        if self._cscan is not None:
            self._refresh_header()
            if self._video_smooth:
                self._render_for_viewport(use_full_bounds=False)

    def set_display_mode(self, mode: str) -> None:
        self._mode = mode
        if self._cscan is not None:
            self._prepare_source_array()
            self._render_for_viewport(use_full_bounds=False)

    def set_cscan(
        self,
        cscan: CScanResult,
        *,
        group_name: str,
        gate_desc: str = "Gate A",
        reset_range: bool = True,
    ) -> None:
        self._cscan = cscan
        self._group_name = group_name
        self._gate_desc = gate_desc
        self._apply_theme(self._palette_name)
        self._refresh_header()
        self._prepare_source_array()
        self._last_vp_render_ts = 0.0
        if reset_range:
            self._render_for_viewport(use_full_bounds=True)
            self.reset_zoom()
        else:
            self._render_for_viewport(use_full_bounds=False)

    def _prepare_source_array(self) -> None:
        assert self._cscan is not None
        cs = self._cscan
        if self._mode == "tof":
            raw = np.asarray(cs.peak_tof_us, dtype=np.float32)
            finite = raw[np.isfinite(raw)]
            lo, hi = (float(np.percentile(finite, 2)), float(np.percentile(finite, 98))) if finite.size else (0.0, 30.0)
            if hi <= lo:
                hi = lo + 1.0
            self._levels = (lo, hi)
            self._nan_fill = lo
        else:
            raw = np.asarray(cs.peak_amp_pct, dtype=np.float32)
            self._levels = (0.0, 100.0)
            self._nan_fill = 0.0

        x0 = float(cs.scan_coords_mm[0])
        x1 = float(cs.scan_coords_mm[-1]) if cs.scan_coords_mm.size > 1 else x0 + 1.0
        if x1 < x0:
            raw = raw[::-1, :]
            x0, x1 = x1, x0
        if abs(x1 - x0) < 1e-6:
            x0, x1 = x0 - 0.5, x0 + 0.5

        y0 = float(cs.secondary_coords[0])
        y1 = float(cs.secondary_coords[-1]) if cs.secondary_coords.size > 1 else y0 + 1.0
        # Handle descending Linear/Sectorial secondary coords (e.g. +15 mm -> -15 mm) cleanly!
        if y1 < y0:
            raw = raw[:, ::-1]
            y0, y1 = y1, y0
        if abs(y1 - y0) < 1e-6:
            y0, y1 = y0 - 0.5, y0 + 0.5

        self._prepared_raw = np.ascontiguousarray(raw, dtype=np.float32)
        self._full_bounds = (x0, x1, y0, y1)
        self._last_render_key = None
        vb = self.plot.getViewBox()
        vb.setLimits(
            xMin=x0,
            xMax=x1,
            maxXRange=max(1e-6, x1 - x0),
            yMin=y0,
            yMax=y1,
            maxYRange=max(1e-6, y1 - y0),
        )

    def _canvas_px(self) -> tuple[int, int]:
        rect = self.plot.plotItem.vb.sceneBoundingRect()
        return (int(round(rect.width())), int(round(rect.height())))

    def _current_view_bounds(self) -> tuple[float, float, float, float]:
        vr = self.plot.viewRange()
        return (float(vr[0][0]), float(vr[0][1]), float(vr[1][0]), float(vr[1][1]))

    def _render_for_viewport(self, *, use_full_bounds: bool = False) -> None:
        if self._prepared_raw is None or self._full_bounds is None:
            return
        self._vp_debounce.stop()
        x0, x1, y0, y1 = self._full_bounds

        if not self._video_smooth:
            key = ("raw", self._mode, self._full_bounds)
            if key == self._last_render_key:
                return
            img = np.nan_to_num(self._prepared_raw, nan=self._nan_fill)
            self._apply_image_rect(img, (x0, x1, y0, y1))
            self._last_render_key = key
            return

        vb = None if use_full_bounds else self._current_view_bounds()
        grid = compute_viewport_resample_grid(
            self._full_bounds,
            vb,
            self._prepared_raw.shape,
            self._canvas_px(),
        )
        if grid is None:
            return
        u_coords, v_coords, sub_bounds = grid
        key = (
            self._smooth_model,
            self._mode,
            tuple(round(c, 4) for c in sub_bounds),
            u_coords.size,
            v_coords.size,
        )
        if key == self._last_render_key:
            return

        disp = resample_2d_bicubic(
            self._prepared_raw, u_coords, v_coords, method=self._smooth_model
        )
        img = np.nan_to_num(disp, nan=self._nan_fill)
        self._apply_image_rect(img, sub_bounds)
        self._last_render_key = key

    def _apply_image_rect(
        self, img: np.ndarray, bounds: tuple[float, float, float, float]
    ) -> None:
        sx0, sx1, sy0, sy1 = bounds
        self._updating_image = True
        try:
            self.img_item.setImage(img, autoLevels=False)
            self.img_item.setLevels(self._levels)
            self.img_item.setRect(QRectF(sx0, sy0, max(1e-6, sx1 - sx0), max(1e-6, sy1 - sy0)))
        finally:
            self._updating_image = False

    def _on_view_range_changed(self, *_args) -> None:
        self._position_cursor_badges()
        if not self._video_smooth or self._updating_image or self._prepared_raw is None:
            return
        now = time.monotonic()
        if (now - self._last_vp_render_ts) >= 0.025 and not self._vp_debounce.isActive():
            self._last_vp_render_ts = now
            self._render_for_viewport(use_full_bounds=False)
        else:
            self._vp_debounce.start()

    def _on_vp_debounce_timeout(self) -> None:
        if self._video_smooth and self._prepared_raw is not None:
            self._last_vp_render_ts = time.monotonic()
            self._render_for_viewport(use_full_bounds=False)

    def flush_viewport_resample(self) -> None:
        """Immediately synchronize the bicubic image to the current ViewBox bounds."""
        if self._prepared_raw is not None:
            self._render_for_viewport(use_full_bounds=False)

    def reset_zoom(self) -> None:
        if self._full_bounds is None:
            return
        x0, x1, y0, y1 = self._full_bounds
        self._updating_image = True
        try:
            self.plot.setXRange(x0, x1, padding=0.0)
            self.plot.setYRange(y0, y1, padding=0.0)
        finally:
            self._updating_image = False
        if self._video_smooth and self._prepared_raw is not None:
            self._render_for_viewport(use_full_bounds=True)
        self._position_cursor_badges()

    def _position_cursor_badges(self) -> None:
        if self._cscan is None:
            self.scan_badge.setVisible(False)
            self.sec_badge.setVisible(False)
            return
        vr = self.plot.viewRange()
        x0, x1 = float(min(vr[0])), float(max(vr[0]))
        y0, y1 = float(min(vr[1])), float(max(vr[1]))
        sx = float(self.v_line.value())
        sy = float(self.h_line.value())
        sec_role = self._secondary_axis_role()
        # Anchor Scan pill right above bottom edge; VPA/Index pill flush at left edge (C-Scan Y not inverted: y0 is bottom!)
        self.scan_badge.setText(format_cursor_value(sx, "scan"))
        self.scan_badge.setPos(float(np.clip(sx, x0, x1)), y0)
        self.scan_badge.setVisible(True)
        self.sec_badge.setText(format_cursor_value(sy, sec_role))
        self.sec_badge.setPos(x0, float(np.clip(sy, y0, y1)))
        self.sec_badge.setVisible(True)

    def set_cursor(self, scan_mm: float, sec_val: float) -> None:
        self.v_line.blockSignals(True)
        self.h_line.blockSignals(True)
        self.v_line.setValue(scan_mm)
        self.h_line.setValue(sec_val)
        self.v_line.blockSignals(False)
        self.h_line.blockSignals(False)
        self._position_cursor_badges()

    def _emit_for_coords(self, x_mm: float, y_val: float) -> None:
        if self._cscan is None:
            return
        s_idx = int(np.argmin(np.abs(self._cscan.scan_coords_mm - x_mm)))
        sec_idx = int(np.argmin(np.abs(self._cscan.secondary_coords - y_val)))
        self.cursor_selected.emit(s_idx, sec_idx)

    def _on_crosshair_moved(self) -> None:
        self._emit_for_coords(float(self.v_line.value()), float(self.h_line.value()))

    def _on_mouse_clicked(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._emit_for_coords(float(pt.x()), float(pt.y()))
