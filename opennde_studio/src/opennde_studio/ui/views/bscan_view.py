"""OmniPC-style B-Scan (Side View) viewport supporting Video Smooth, white BG, TrueDepth Merged B-Scan & VI/EN i18n."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import DEFAULT_PALETTE_NAME, get_lut, is_light_palette
from opennde_studio.dsp.interpolation import (
    DEFAULT_SMOOTH_MODEL,
    SMOOTH_MODEL_BSPLINE,
    compute_viewport_resample_grid,
    normalize_smooth_model,
    resample_2d_bicubic,
)
from opennde_studio.i18n import i18n, tr
from opennde_studio.ui.views.olympus_axis import (
    BOTTOM_AXIS_HEIGHT_PX,
    CURSOR_HOVER_COLOR,
    LEFT_AXIS_WIDTH_PX,
    OlympusAxisItem,
    cursor_color,
    format_cursor_value,
    make_cursor_badge,
)


class BScanView(QWidget):
    """Side-view B-Scan displaying acoustic echoes along the weld length vs TrueDepth."""

    scan_index_selected = Signal(int)
    depth_selected = Signal(float)  # Y-axis value (Sound Path PA mm or TrueDepth W mm)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scan_coords_mm = np.array([0.0])
        self._depth_coords_mm = np.array([0.0, 1.0])
        self._raw_data: np.ndarray | None = None
        self._group_name = ""
        self._merged = True
        self._y_axis_kind = "depth_mm"
        self._us_per_mm = 0.0
        self._angle_deg = 0.0
        self._palette_name = DEFAULT_PALETTE_NAME
        self._is_bipolar = False
        self._video_smooth = True
        self._smooth_model = DEFAULT_SMOOTH_MODEL
        self._prepared_raw: np.ndarray | None = None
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
        self.title_label = QLabel(tr("view.bscan_default"))
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self._left_axis = OlympusAxisItem("left", role="ut")
        self._bottom_axis = OlympusAxisItem("bottom", role="scan")
        self.plot = pg.PlotWidget(
            axisItems={"left": self._left_axis, "bottom": self._bottom_axis}
        )
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.invertY(True)
        self.plot.showAxis("right", False)
        self.plot.showAxis("top", False)
        self._left_axis.setWidth(LEFT_AXIS_WIDTH_PX)
        self._bottom_axis.setHeight(BOTTOM_AXIS_HEIGHT_PX)
        self.plot.plotItem.layout.setContentsMargins(0, 1, 2, 1)
        self.plot.getViewBox().setDefaultPadding(0.0)

        self.img_item = pg.ImageItem()
        self.plot.addItem(self.img_item)

        self.scan_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=True,
            pen=pg.mkPen(cursor_color(True), width=1.6),
            hoverPen=pg.mkPen(CURSOR_HOVER_COLOR, width=2.2),
        )
        self.scan_cursor.sigPositionChanged.connect(self._on_cursor_dragged)
        self.plot.addItem(self.scan_cursor)

        self.depth_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=0,
            movable=True,
            pen=pg.mkPen(cursor_color(True), width=1.2, style=Qt.PenStyle.DashLine),
            hoverPen=pg.mkPen(CURSOR_HOVER_COLOR, width=1.8),
        )
        self.depth_cursor.sigPositionChanged.connect(self._on_depth_dragged)
        self.plot.addItem(self.depth_cursor)

        self.scan_badge = make_cursor_badge("scan", anchor=(0.5, 1.0), z_value=25.0)
        self.depth_badge = make_cursor_badge("ut", anchor=(0.0, 0.5), z_value=25.0)
        self.plot.addItem(self.scan_badge)
        self.plot.addItem(self.depth_badge)

        self.set_palette(self._palette_name, is_bipolar=False)
        self.plot.plotItem.vb.sigRangeChanged.connect(self._on_view_range_changed)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _left_axis_label(self) -> str:
        if self._y_axis_kind == "sound_path_mm":
            return tr("axis.sound_path_mm")
        return tr("axis.depth_mm")

    def _apply_theme(self, light: bool) -> None:
        left_lbl = self._left_axis_label()
        scan_lbl = tr("axis.scan_mm")
        self._left_axis.set_olympus_role("ut")
        self._bottom_axis.set_olympus_role("scan")
        self.plot.setLabel("left", left_lbl)
        self.plot.setLabel("bottom", scan_lbl)
        cur_col = cursor_color(light)
        self.plot.setBackground("#FFFFFF" if light else "#000000")
        self.scan_cursor.setPen(pg.mkPen(cur_col, width=1.6))
        self.depth_cursor.setPen(pg.mkPen(cur_col, width=1.2, style=Qt.PenStyle.DashLine))

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_theme(light=(not self._is_bipolar and is_light_palette(self._palette_name)))
        if self._raw_data is None:
            self.title_label.setText(tr("view.bscan_default"))
        else:
            self._refresh_header()

    def _smooth_tag_text(self) -> str:
        if not self._video_smooth:
            return ""
        if self._smooth_model == SMOOTH_MODEL_BSPLINE:
            return tr("view.smooth_tag_bs")
        return tr("view.smooth_tag_cr")

    def _refresh_header(self) -> None:
        if self._merged:
            mode_txt = tr("view.bscan_merged_sp") if self._y_axis_kind == "sound_path_mm" else tr("view.bscan_merged")
        else:
            mode_txt = tr("view.bscan_single", angle=self._angle_deg)
        smooth_tag = self._smooth_tag_text()
        self.title_label.setText(f"B-SCAN  ({self._group_name} — {mode_txt}){smooth_tag}")
        if self._scan_coords_mm.size:
            self.info_label.setText(
                tr("view.bscan_range", s0=float(self._scan_coords_mm[0]), s1=float(self._scan_coords_mm[-1]))
            )

    def set_palette(self, palette_name: str, is_bipolar: bool = False) -> None:
        self._palette_name = palette_name
        self._is_bipolar = is_bipolar
        if is_bipolar:
            self._apply_theme(light=False)
            self.img_item.setLookupTable(get_lut("TOFD Grayscale"))
            self.img_item.setLevels((-80.0, 80.0))
        else:
            light = is_light_palette(palette_name)
            self._apply_theme(light=light)
            self.img_item.setLookupTable(get_lut(palette_name))
            self.img_item.setLevels((0.0, 100.0))

    def set_video_smooth(self, enabled: bool) -> None:
        self._video_smooth = bool(enabled)
        self._last_render_key = None
        if self._prepared_raw is not None:
            self._refresh_header()
            self._render_for_viewport(use_full_bounds=False)

    def set_smooth_model(self, model: str) -> None:
        norm = normalize_smooth_model(model)
        if norm == self._smooth_model:
            return
        self._smooth_model = norm
        self._last_render_key = None
        if self._prepared_raw is not None:
            self._refresh_header()
            if self._video_smooth:
                self._render_for_viewport(use_full_bounds=False)

    def set_bscan_data(
        self,
        data_2d: np.ndarray,
        scan_mm: np.ndarray,
        depth_mm: np.ndarray,
        *,
        group_name: str,
        merged: bool,
        angle_deg: float,
        y_axis_kind: str = "depth_mm",
        us_per_mm: float = 0.0,
        is_bipolar: bool = False,
        palette_name: str = DEFAULT_PALETTE_NAME,
        reset_range: bool = True,
    ) -> None:
        self._raw_data = np.asarray(data_2d, dtype=np.float32)
        self._scan_coords_mm = scan_mm
        self._depth_coords_mm = depth_mm
        self._group_name = group_name
        self._merged = merged
        self._y_axis_kind = y_axis_kind
        self._us_per_mm = float(us_per_mm)
        self._angle_deg = angle_deg
        self.plot.showAxis("right", False)

        self.set_palette(palette_name, is_bipolar=is_bipolar)
        self._refresh_header()
        self._prepare_source_array()
        self._last_vp_render_ts = 0.0
        if reset_range:
            self._render_for_viewport(use_full_bounds=True)
            self.reset_zoom()
        else:
            self._render_for_viewport(use_full_bounds=False)

    def _prepare_source_array(self) -> None:
        assert self._raw_data is not None
        raw = self._raw_data
        x0 = float(self._scan_coords_mm[0])
        x1 = float(self._scan_coords_mm[-1]) if self._scan_coords_mm.size > 1 else x0 + 1.0
        if x1 < x0:
            raw = raw[::-1, :]
            x0, x1 = x1, x0
        if abs(x1 - x0) < 1e-6:
            x0, x1 = x0 - 0.5, x0 + 0.5

        y0 = float(self._depth_coords_mm[0])
        y1 = float(self._depth_coords_mm[-1]) if self._depth_coords_mm.size > 1 else y0 + 1.0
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
            key = ("raw", self._full_bounds)
            if key == self._last_render_key:
                return
            img = np.nan_to_num(self._prepared_raw, nan=0.0)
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
            tuple(round(c, 4) for c in sub_bounds),
            u_coords.size,
            v_coords.size,
        )
        if key == self._last_render_key:
            return

        disp = resample_2d_bicubic(
            self._prepared_raw, u_coords, v_coords, method=self._smooth_model
        )
        img = np.nan_to_num(disp, nan=0.0)
        self._apply_image_rect(img, sub_bounds)
        self._last_render_key = key

    def _apply_image_rect(
        self, img: np.ndarray, bounds: tuple[float, float, float, float]
    ) -> None:
        sx0, sx1, sy0, sy1 = bounds
        self._updating_image = True
        try:
            self.img_item.setImage(img, autoLevels=False)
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
        if self._raw_data is None:
            self.scan_badge.setVisible(False)
            self.depth_badge.setVisible(False)
            return
        vr = self.plot.viewRange()
        x0, x1 = float(min(vr[0])), float(max(vr[0]))
        y0, y1 = float(min(vr[1])), float(max(vr[1]))
        sx = float(self.scan_cursor.value())
        sy = float(self.depth_cursor.value())
        # Anchor Scan pill right above bottom edge (invertY: y1 is bottom!); Depth/PA pill flush at left edge
        self.scan_badge.setText(format_cursor_value(sx, "scan"))
        self.scan_badge.setPos(float(np.clip(sx, x0, x1)), y1)
        self.scan_badge.setVisible(True)
        self.depth_badge.setText(format_cursor_value(sy, "ut"))
        self.depth_badge.setPos(x0, float(np.clip(sy, y0, y1)))
        self.depth_badge.setVisible(True)

    def set_scan_position_mm(self, scan_mm: float) -> None:
        self.scan_cursor.blockSignals(True)
        self.scan_cursor.setValue(scan_mm)
        self.scan_cursor.blockSignals(False)
        self._position_cursor_badges()

    def set_depth_position_mm(self, depth_mm: float) -> None:
        self.depth_cursor.blockSignals(True)
        self.depth_cursor.setValue(float(depth_mm))
        self.depth_cursor.setVisible(True)
        self.depth_cursor.blockSignals(False)
        self._position_cursor_badges()

    def _emit_index_for_x(self, x_mm: float) -> None:
        if self._scan_coords_mm.size == 0:
            return
        idx = int(np.argmin(np.abs(self._scan_coords_mm - x_mm)))
        self.scan_index_selected.emit(idx)

    def _on_cursor_dragged(self) -> None:
        self._emit_index_for_x(float(self.scan_cursor.value()))

    def _on_depth_dragged(self) -> None:
        self.depth_selected.emit(float(self.depth_cursor.value()))

    def _on_mouse_clicked(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._emit_index_for_x(float(pt.x()))
        self.depth_selected.emit(float(pt.y()))
