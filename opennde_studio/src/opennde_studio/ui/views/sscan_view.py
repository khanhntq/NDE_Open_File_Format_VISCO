"""OmniPC-style PAUT S-Scan (Sectorial / Linear End-View) viewport with Video Smooth & VI/EN i18n."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPolygonF
from PySide6.QtWidgets import QGraphicsPolygonItem, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import DEFAULT_PALETTE_NAME, get_lut, is_light_palette
from opennde_studio.dsp.interpolation import (
    DEFAULT_SMOOTH_MODEL,
    SMOOTH_MODEL_BSPLINE,
    compute_viewport_resample_grid,
    normalize_smooth_model,
    resample_2d_bicubic,
)
from opennde_studio.dsp.sscan_reconstruct import (
    SScanImage,
    SScanReconstructor,
    composite_sscan_images,
    skew_sign_for_angle,
)
from opennde_studio.dsp.weld_overlay import WeldOverlayGeometry
from opennde_studio.i18n import i18n, tr
from opennde_studio.ui.views.olympus_axis import (
    BOTTOM_AXIS_HEIGHT_PX,
    LEFT_AXIS_WIDTH_PX,
    OlympusAxisItem,
    cursor_color,
    format_cursor_value,
    make_cursor_badge,
)


class SScanView(QWidget):
    """Sectorial/Linear S-Scan fan view with peak-preserving Anisotropic Diffusion & weld bevel overlay."""

    beam_clicked = Signal(int)
    point_clicked = Signal(float, float)  # (index_v_mm, true_depth_w_mm)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reconstructors: list[SScanReconstructor] = []
        self._overlay: WeldOverlayGeometry | None = None
        self._title_text: str = ""
        self._palette_name = DEFAULT_PALETTE_NAME
        self._video_smooth = True
        self._smooth_model = DEFAULT_SMOOTH_MODEL
        self._last_comp_image: SScanImage | None = None
        self._last_raw_slices: list[tuple[SScanReconstructor, np.ndarray]] | None = None
        self._data_bounds: tuple[float, float, float, float] | None = None
        self._overlay_items: list[pg.GraphicsObject] = []
        self._fan_items: list[pg.GraphicsObject] = []
        self._ray_items: list[pg.PlotDataItem] = []
        self._gate_a_items: list[pg.GraphicsObject] = []
        self._gate_a_curves: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        self._last_active_beams: list[int] = []
        self._full_bounds: tuple[float, float, float, float] | None = None
        self._show_weld_overlay = True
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
        self.title_label = QLabel(tr("view.sscan_default"))
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self._left_axis = OlympusAxisItem("left", role="ut")
        self._bottom_axis = OlympusAxisItem("bottom", role="index")
        self.plot = pg.PlotWidget(
            axisItems={"left": self._left_axis, "bottom": self._bottom_axis}
        )
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.invertY(True)
        self.plot.setAspectLocked(True, ratio=1.0)
        self.plot.showAxis("right", False)
        self.plot.showAxis("top", False)
        self._left_axis.setWidth(LEFT_AXIS_WIDTH_PX)
        self._bottom_axis.setHeight(BOTTOM_AXIS_HEIGHT_PX)
        self.plot.plotItem.layout.setContentsMargins(0, 1, 2, 1)
        self.plot.getViewBox().setDefaultPadding(0.0)

        self.img_item = pg.ImageItem()
        self.img_item.setZValue(0)
        self.img_item.setLevels((0.0, 100.0))
        self.plot.addItem(self.img_item)

        self._nan_mask_item = pg.ImageItem()
        self._nan_mask_item.setZValue(0.5)
        self._last_nan_mask: np.ndarray | None = None
        self._last_nan_bounds: tuple[float, float, float, float] | None = None
        self.plot.addItem(self._nan_mask_item)

        self.v_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=False,
            pen=pg.mkPen(cursor_color(True), width=1.2, style=Qt.PenStyle.DashLine),
        )
        self.h_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=0,
            movable=False,
            pen=pg.mkPen(cursor_color(True), width=1.2, style=Qt.PenStyle.DashLine),
        )
        self.v_cursor.setZValue(12)
        self.h_cursor.setZValue(12)
        self.v_cursor.setVisible(False)
        self.h_cursor.setVisible(False)
        self.plot.addItem(self.v_cursor)
        self.plot.addItem(self.h_cursor)

        self.v_badge = make_cursor_badge("index", anchor=(0.5, 1.0), z_value=25.0)
        self.h_badge = make_cursor_badge("ut", anchor=(0.0, 0.5), z_value=25.0)
        self.plot.addItem(self.v_badge)
        self.plot.addItem(self.h_badge)

        self._apply_canvas_theme(self._palette_name)
        self.plot.plotItem.vb.sigRangeChanged.connect(self._on_view_range_changed)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _apply_canvas_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        w_lbl = tr("axis.depth_w_mm")
        v_lbl = tr("axis.index_v_weld")
        self._left_axis.set_olympus_role("ut")
        self._bottom_axis.set_olympus_role("index")
        self.plot.setLabel("left", w_lbl)
        self.plot.setLabel("bottom", v_lbl)
        self.plot.setBackground("#FFFFFF" if light else "#000000")
        pen = pg.mkPen(cursor_color(light), width=1.2, style=Qt.PenStyle.DashLine)
        self.v_cursor.setPen(pen)
        self.h_cursor.setPen(pen)
        self.img_item.setLookupTable(get_lut(palette_name))
        self._update_nan_mask_item()
        self._rebuild_gate_a_items()

    def set_gate_a_curves(
        self, curves: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]
    ) -> None:
        """Render Gate A window(s) as red arcs/polygons on S-Scan: each item is (v_start, w_start, v_end, w_end)."""
        self._gate_a_curves = list(curves)
        self._rebuild_gate_a_items()

    def _rebuild_gate_a_items(self) -> None:
        for item in self._gate_a_items:
            self.plot.removeItem(item)
        self._gate_a_items.clear()
        if not self._gate_a_curves:
            return
        light = is_light_palette(self._palette_name)
        edge_col = "#DC2626" if light else "#FF4B4B"
        edge_pen = pg.mkPen(edge_col, width=1.8)
        fill_brush = pg.mkBrush(220, 38, 38, 24) if light else pg.mkBrush(255, 75, 75, 28)

        for v_s, w_s, v_e, w_e in self._gate_a_curves:
            if v_s.size < 2 or v_e.size < 2:
                continue
            pts = [QPointF(float(x), float(y)) for x, y in zip(v_s, w_s)]
            pts.extend(QPointF(float(x), float(y)) for x, y in zip(v_e[::-1], w_e[::-1]))
            poly_item = QGraphicsPolygonItem(QPolygonF(pts))
            poly_item.setBrush(fill_brush)
            poly_item.setPen(pg.mkPen(None))
            poly_item.setZValue(4)
            self.plot.addItem(poly_item)
            self._gate_a_items.append(poly_item)

            start_line = self.plot.plot(v_s, w_s, pen=edge_pen)
            end_line = self.plot.plot(v_e, w_e, pen=edge_pen)
            left_line = self.plot.plot([v_s[0], v_e[0]], [w_s[0], w_e[0]], pen=edge_pen)
            right_line = self.plot.plot([v_s[-1], v_e[-1]], [w_s[-1], w_e[-1]], pen=edge_pen)
            for ln in (start_line, end_line, left_line, right_line):
                ln.setZValue(8)
                self._gate_a_items.append(ln)

    def _position_cursor_badges(self) -> None:
        if not self.v_cursor.isVisible():
            self.v_badge.setVisible(False)
            self.h_badge.setVisible(False)
            return
        vr = self.plot.viewRange()
        x0, x1 = float(min(vr[0])), float(max(vr[0]))
        y0, y1 = float(min(vr[1])), float(max(vr[1]))
        vx = float(self.v_cursor.value())
        wy = float(self.h_cursor.value())
        # Anchor Index V pill right above bottom edge; TrueDepth W pill flush at left edge (invertY: y1 is bottom!)
        self.v_badge.setText(format_cursor_value(vx, "index"))
        self.v_badge.setPos(float(np.clip(vx, x0, x1)), y1)
        self.v_badge.setVisible(True)
        self.h_badge.setText(format_cursor_value(wy, "ut"))
        self.h_badge.setPos(x0, float(np.clip(wy, y0, y1)))
        self.h_badge.setVisible(True)

    def set_cursor_vw(self, v_mm: float, w_mm: float) -> None:
        self.v_cursor.setValue(float(v_mm))
        self.h_cursor.setValue(float(w_mm))
        self.v_cursor.setVisible(True)
        self.h_cursor.setVisible(True)
        self._position_cursor_badges()

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_canvas_theme(self._palette_name)
        self._refresh_header()

    def _smooth_tag_text(self) -> str:
        if not self._video_smooth:
            return ""
        if self._smooth_model == SMOOTH_MODEL_BSPLINE:
            return tr("view.smooth_tag_bs")
        return tr("view.smooth_tag_cr")

    def _refresh_header(self) -> None:
        base_title = self._title_text or tr("view.sscan_default")
        smooth_tag = self._smooth_tag_text() if self._title_text else ""
        self.title_label.setText(f"{base_title}{smooth_tag}")

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_canvas_theme(palette_name)
        if self._reconstructors and self._overlay is not None:
            self._rebuild_overlays()
            self._refresh_rays()

    def set_video_smooth(self, enabled: bool) -> None:
        self._video_smooth = bool(enabled)
        self._last_render_key = None
        self._refresh_header()
        if self._has_renderable_data():
            self._render_for_viewport(use_full_bounds=False)

    def set_smooth_model(self, model: str) -> None:
        norm = normalize_smooth_model(model)
        if norm == self._smooth_model:
            return
        self._smooth_model = norm
        self._last_render_key = None
        self._refresh_header()
        if self._video_smooth and self._has_renderable_data():
            self._render_for_viewport(use_full_bounds=False)

    def set_weld_overlay_visible(self, visible: bool) -> None:
        self._show_weld_overlay = visible
        for item in self._overlay_items:
            item.setVisible(visible)

    def configure_geometry(
        self,
        reconstructor: SScanReconstructor,
        overlay: WeldOverlayGeometry,
        *,
        group_name: str,
        modality_label: str,
    ) -> None:
        self.configure_multi_geometry(
            [reconstructor],
            overlay,
            title_text=f"S-SCAN  ({group_name} — {modality_label})",
        )

    def configure_multi_geometry(
        self,
        reconstructors: list[SScanReconstructor],
        overlay: WeldOverlayGeometry,
        *,
        title_text: str,
    ) -> None:
        self._reconstructors = list(reconstructors)
        self._overlay = overlay
        self._title_text = title_text
        self._last_raw_slices = None
        self._last_comp_image = None
        self._last_render_key = None
        self._refresh_header()
        self.info_label.setText(f"{overlay.specimen_label} T={overlay.thickness_mm:.2f} mm")

        self._rebuild_overlays()

        if self._reconstructors:
            v_min = min(r.v_min_mm for r in self._reconstructors)
            v_max = max(r.v_max_mm for r in self._reconstructors)
            w_min = min(r.w_min_mm for r in self._reconstructors)
            w_max = max(r.w_max_mm for r in self._reconstructors)
            top_pad = min(2.5, max(0.8, overlay.thickness_mm * 0.25))
            self._data_bounds = (v_min, v_max, w_min, w_max)
            self._full_bounds = (v_min, v_max, w_min - top_pad, w_max)
            self._apply_zoom_limits()
            self.reset_zoom()

    def _apply_zoom_limits(self) -> None:
        if self._full_bounds is None:
            return
        v_min, v_max, w_min, w_max = self._full_bounds
        data_w = max(1e-6, v_max - v_min)
        data_h = max(1e-6, w_max - w_min)
        vb = self.plot.getViewBox()
        vb.setLimits(
            xMin=v_min,
            xMax=v_max,
            maxXRange=data_w,
            yMin=w_min,
            yMax=w_max,
            maxYRange=data_h,
        )

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._full_bounds is not None:
            self._apply_zoom_limits()

    def reset_zoom(self) -> None:
        if self._full_bounds is None:
            return
        v_min, v_max, w_min, w_max = self._full_bounds
        self._apply_zoom_limits()
        self._updating_image = True
        try:
            self.plot.setXRange(v_min, v_max, padding=0.0)
            self.plot.setYRange(w_min, w_max, padding=0.0)
        finally:
            self._updating_image = False
        if self._video_smooth and self._has_renderable_data():
            self._render_for_viewport(use_full_bounds=True)

    def _rebuild_overlays(self) -> None:
        for item in self._fan_items + self._overlay_items + self._ray_items:
            self.plot.removeItem(item)
        self._fan_items.clear()
        self._overlay_items.clear()
        self._ray_items.clear()

        if self._overlay is None:
            return
        overlay = self._overlay
        light = is_light_palette(self._palette_name)

        if light:
            fan_colors = ["#1E5AA8", "#C2590A", "#0F766E", "#7E22CE"]
            ray_colors = ["#0055CC", "#D95F02", "#0D9488", "#9333EA"]
            top_pen = pg.mkPen("#1E293B", width=1.4)
            skip1_pen = pg.mkPen("#1E293B", width=1.3, style=Qt.PenStyle.DashLine)
            skip2_pen = pg.mkPen("#64748B", width=1.0, style=Qt.PenStyle.DashLine)
            bevel_pen_1 = pg.mkPen("#111827", width=1.7, style=Qt.PenStyle.SolidLine)
            bevel_pen_2 = pg.mkPen("#475569", width=1.1, style=Qt.PenStyle.DotLine)
            center_pen = pg.mkPen("#64748B", width=1.0, style=Qt.PenStyle.DashDotLine)
            haz_pen = pg.mkPen("#94A3B8", width=0.9, style=Qt.PenStyle.DotLine)
        else:
            fan_colors = ["#4E7EB5", "#B5784E", "#4EB58C", "#A062C4"]
            ray_colors = ["#39D0FF", "#FFA839", "#34D399", "#D67BFF"]
            top_pen = pg.mkPen("#94B3D6", width=1.2)
            skip1_pen = pg.mkPen("#D8E6F5", width=1.3, style=Qt.PenStyle.DashLine)
            skip2_pen = pg.mkPen("#829DBB", width=1.0, style=Qt.PenStyle.DashLine)
            bevel_pen_1 = pg.mkPen("#FFFFFF", width=1.6, style=Qt.PenStyle.DashLine)
            bevel_pen_2 = pg.mkPen("#9BB5D2", width=1.1, style=Qt.PenStyle.DotLine)
            center_pen = pg.mkPen("#6C8CAE", width=1.0, style=Qt.PenStyle.DashDotLine)
            haz_pen = pg.mkPen("#5D7B9B", width=0.9, style=Qt.PenStyle.DotLine)

        for idx, recon in enumerate(self._reconstructors):
            fan_pen = pg.mkPen(fan_colors[idx % len(fan_colors)], width=1.1)
            for rv, rw in recon.fan_boundary_polylines_mm():
                line = self.plot.plot(rv, rw, pen=fan_pen)
                self._fan_items.append(line)
            ray_item = self.plot.plot(pen=pg.mkPen(ray_colors[idx % len(ray_colors)], width=1.6))
            self._ray_items.append(ray_item)

        top_line = pg.InfiniteLine(pos=0.0, angle=0, pen=top_pen)
        self.plot.addItem(top_line)
        self._overlay_items.append(top_line)

        for idx, d_mm in enumerate(overlay.skip_depths_mm, start=1):
            skip_line = pg.InfiniteLine(pos=d_mm, angle=0, pen=(skip1_pen if idx == 1 else skip2_pen))
            self.plot.addItem(skip_line)
            self._overlay_items.append(skip_line)

        for i, (xv, xw) in enumerate(overlay.bevel_polylines_leg1):
            pen = center_pen if i == len(overlay.bevel_polylines_leg1) - 1 else bevel_pen_1
            self._overlay_items.append(self.plot.plot(xv, xw, pen=pen))

        for i, (xv, xw) in enumerate(overlay.bevel_polylines_leg2):
            pen = center_pen if i == len(overlay.bevel_polylines_leg2) - 1 else bevel_pen_2
            self._overlay_items.append(self.plot.plot(xv, xw, pen=pen))

        for xv, xw in overlay.cap_polylines:
            self._overlay_items.append(self.plot.plot(xv, xw, pen=bevel_pen_1))

        for xv, xw in overlay.haz_polylines:
            self._overlay_items.append(self.plot.plot(xv, xw, pen=haz_pen))

        for item in self._fan_items + self._overlay_items + self._ray_items:
            item.setZValue(5)

        self.set_weld_overlay_visible(self._show_weld_overlay)

    def _refresh_rays(self) -> None:
        for idx, ray_item in enumerate(self._ray_items):
            if idx < len(self._reconstructors) and self._reconstructors[idx].enabled:
                b_idx = self._last_active_beams[idx] if idx < len(self._last_active_beams) else 0
                rv, rw = self._reconstructors[idx].beam_ray_polyline_mm(b_idx)
                ray_item.setData(rv, rw)
            else:
                ray_item.setData([], [])

    def _has_renderable_data(self) -> bool:
        return bool(self._last_raw_slices) or (self._last_comp_image is not None)

    def update_sscan_polar(
        self,
        reconstructor: SScanReconstructor,
        raw_slice: np.ndarray,
        active_beam_idx: int,
        *,
        use_full_bounds: bool = False,
    ) -> None:
        """Update S-Scan directly from raw polar [Beam, Ultrasound] data for razor-sharp deep zoom."""
        self.update_multi_sscan_polar(
            [(reconstructor, raw_slice)],
            [active_beam_idx],
            use_full_bounds=use_full_bounds,
        )

    def update_multi_sscan_polar(
        self,
        reconstructor_slices: list[tuple[SScanReconstructor, np.ndarray]],
        active_beam_indices: list[int],
        *,
        use_full_bounds: bool = False,
    ) -> None:
        """Update single or Dual-Sided S-Scan directly from raw polar slices."""
        self._last_active_beams = list(active_beam_indices)
        if not reconstructor_slices:
            self._last_raw_slices = None
            self._last_comp_image = None
            self._last_render_key = None
            self.img_item.clear()
            return
        self._last_raw_slices = list(reconstructor_slices)
        self._last_comp_image = None
        self._last_render_key = None
        self._last_vp_render_ts = 0.0
        self._render_for_viewport(use_full_bounds=use_full_bounds)
        self._refresh_rays()

    def update_sscan(self, sscan: SScanImage, active_beam_idx: int) -> None:
        self.update_multi_sscan([sscan], [active_beam_idx])

    def update_multi_sscan(
        self,
        images: list[SScanImage],
        active_beam_indices: list[int],
    ) -> None:
        self._last_active_beams = list(active_beam_indices)
        if not images:
            self._last_raw_slices = None
            self._last_comp_image = None
            self._last_render_key = None
            self.img_item.clear()
            return
        self._last_raw_slices = None
        self._last_comp_image = composite_sscan_images(images)
        self._last_render_key = None
        self._last_vp_render_ts = 0.0
        self._render_for_viewport(use_full_bounds=False)
        self._refresh_rays()

    def _canvas_px(self) -> tuple[int, int]:
        rect = self.plot.plotItem.vb.sceneBoundingRect()
        return (int(round(rect.width())), int(round(rect.height())))

    def _current_view_bounds(self) -> tuple[float, float, float, float]:
        vr = self.plot.viewRange()
        return (float(vr[0][0]), float(vr[0][1]), float(vr[1][0]), float(vr[1][1]))

    def _compute_polar_viewport_window(
        self,
        data_bounds: tuple[float, float, float, float],
        *,
        use_full_bounds: bool,
    ) -> tuple[tuple[float, float, float, float], int, int] | None:
        v0, v1, w0, w1 = data_bounds
        if use_full_bounds:
            sv0, sv1, sw0, sw1 = v0, v1, w0, w1
        else:
            vx0, vx1, vy0, vy1 = self._current_view_bounds()
            vx_lo, vx_hi = min(vx0, vx1), max(vx0, vx1)
            vy_lo, vy_hi = min(vy0, vy1), max(vy0, vy1)
            pad_v = (vx_hi - vx_lo) * 0.04
            pad_w = (vy_hi - vy_lo) * 0.04
            sv0 = max(v0, vx_lo - pad_v)
            sv1 = min(v1, vx_hi + pad_v)
            sw0 = max(w0, vy_lo - pad_w)
            sw1 = min(w1, vy_hi + pad_w)
            if sv1 - sv0 <= 1e-6 or sw1 - sw0 <= 1e-6:
                return None

        w_px, h_px = self._canvas_px()
        if w_px <= 16 or h_px <= 16:
            w_px, h_px = 440, 340
        out_nx = int(np.clip(w_px, 240, 560))
        out_ny = int(np.clip(h_px, 192, 440))
        # Preserve roughly isotropic pixel pitch for aspect-locked S-Scan
        span_v = max(sv1 - sv0, 1e-6)
        span_w = max(sw1 - sw0, 1e-6)
        if span_v >= span_w:
            out_ny = int(np.clip(round(out_nx * (span_w / span_v)), 160, 440))
        else:
            out_nx = int(np.clip(round(out_ny * (span_v / span_w)), 160, 560))
        return (sv0, sv1, sw0, sw1), out_nx, out_ny

    def _render_for_viewport(self, *, use_full_bounds: bool = False) -> None:
        self._vp_debounce.stop()
        if self._last_raw_slices:
            data_bounds = self._data_bounds
            if data_bounds is None:
                recons = [r for r, _ in self._last_raw_slices]
                data_bounds = (
                    min(r.v_min_mm for r in recons),
                    max(r.v_max_mm for r in recons),
                    min(r.w_min_mm for r in recons),
                    max(r.w_max_mm for r in recons),
                )

            if not self._video_smooth:
                key = ("polar_raw", id(self._last_raw_slices), data_bounds)
                if key == self._last_render_key:
                    return
                imgs = [recon.reconstruct(sl) for recon, sl in self._last_raw_slices]
                comp = composite_sscan_images(imgs)
                self._apply_image_rect(
                    comp.image,
                    (comp.v_min_mm, comp.v_max_mm, comp.w_min_mm, comp.w_max_mm),
                )
                self._last_render_key = key
                return

            vp = self._compute_polar_viewport_window(data_bounds, use_full_bounds=use_full_bounds)
            if vp is None:
                return
            sub_bounds, out_nx, out_ny = vp
            key = (
                "polar_smooth",
                self._smooth_model,
                id(self._last_raw_slices),
                tuple(round(c, 4) for c in sub_bounds),
                out_nx,
                out_ny,
            )
            if key == self._last_render_key:
                return

            imgs = [
                recon.reconstruct_viewport(
                    sl,
                    bounds_mm=sub_bounds,
                    nx=out_nx,
                    ny=out_ny,
                    method=self._smooth_model,
                )
                for recon, sl in self._last_raw_slices
            ]
            comp = composite_sscan_images(imgs)
            self._apply_image_rect(comp.image, sub_bounds)
            self._last_render_key = key
            return

        if self._last_comp_image is None:
            return
        comp = self._last_comp_image
        full_b = (comp.v_min_mm, comp.v_max_mm, comp.w_min_mm, comp.w_max_mm)
        if not self._video_smooth:
            key = ("cart_raw", id(comp), full_b)
            if key == self._last_render_key:
                return
            self._apply_image_rect(comp.image, full_b)
            self._last_render_key = key
            return

        vb = None if use_full_bounds else self._current_view_bounds()
        grid = compute_viewport_resample_grid(
            full_b,
            vb,
            comp.image.shape,
            self._canvas_px(),
            max_dim=(560, 440),
        )
        if grid is None:
            return
        u_coords, v_coords, sub_bounds = grid
        key = (
            "cart_smooth",
            self._smooth_model,
            id(comp),
            tuple(round(c, 4) for c in sub_bounds),
            u_coords.size,
            v_coords.size,
        )
        if key == self._last_render_key:
            return

        disp = resample_2d_bicubic(
            comp.image, u_coords, v_coords, method=self._smooth_model
        )
        self._apply_image_rect(disp, sub_bounds)
        self._last_render_key = key

    def _update_nan_mask_item(self) -> None:
        if self._last_nan_mask is None or self._last_nan_bounds is None:
            self._nan_mask_item.clear()
            return
        bg_rgb = (255, 255, 255) if is_light_palette(self._palette_name) else (0, 0, 0)
        mask = self._last_nan_mask
        rgba = np.zeros((*mask.shape, 4), dtype=np.uint8)
        rgba[mask, 0] = bg_rgb[0]
        rgba[mask, 1] = bg_rgb[1]
        rgba[mask, 2] = bg_rgb[2]
        rgba[mask, 3] = 255
        v0, v1, w0, w1 = self._last_nan_bounds
        self._nan_mask_item.setImage(rgba, autoLevels=False)
        self._nan_mask_item.setRect(QRectF(v0, w0, max(1e-6, v1 - v0), max(1e-6, w1 - w0)))

    def _apply_image_rect(
        self, raw_with_nan: np.ndarray, bounds: tuple[float, float, float, float]
    ) -> None:
        v0, v1, w0, w1 = bounds
        nan_mask = ~np.isfinite(raw_with_nan)
        clean = np.nan_to_num(raw_with_nan, nan=0.0)
        self._updating_image = True
        try:
            self.img_item.setImage(clean, autoLevels=False)
            self.img_item.setRect(QRectF(v0, w0, max(1e-6, v1 - v0), max(1e-6, w1 - w0)))
            self._last_nan_mask = nan_mask if bool(np.any(nan_mask)) else None
            self._last_nan_bounds = bounds if self._last_nan_mask is not None else None
            self._update_nan_mask_item()
        finally:
            self._updating_image = False

    def _on_view_range_changed(self, *_args) -> None:
        self._position_cursor_badges()
        if not self._video_smooth or self._updating_image or not self._has_renderable_data():
            return
        now = time.monotonic()
        if (now - self._last_vp_render_ts) >= 0.025 and not self._vp_debounce.isActive():
            self._last_vp_render_ts = now
            self._render_for_viewport(use_full_bounds=False)
        else:
            self._vp_debounce.start()

    def _on_vp_debounce_timeout(self) -> None:
        if self._video_smooth and self._has_renderable_data():
            self._last_vp_render_ts = time.monotonic()
            self._render_for_viewport(use_full_bounds=False)

    def flush_viewport_resample(self) -> None:
        """Immediately synchronize the bicubic S-Scan image to the current ViewBox bounds."""
        if self._has_renderable_data():
            self._render_for_viewport(use_full_bounds=False)

    def _on_mouse_clicked(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self._reconstructors or not self._reconstructors[0].enabled:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        v_click, w_click = float(pt.x()), float(pt.y())
        if w_click <= 0.5:
            return
        recon = self._reconstructors[0]
        beams = recon.beams
        best_idx = 0
        best_err = 1e9
        if getattr(recon, "is_sectorial", True):
            for idx, b in enumerate(beams):
                sign = skew_sign_for_angle(b.skew_angle)
                v0 = b.v_offset * 1000.0
                ang_click = float(np.rad2deg(np.arctan2((v_click - v0) * sign, w_click)))
                err = abs(ang_click - b.refracted_angle)
                if err < best_err:
                    best_err = err
                    best_idx = idx
        else:
            for idx, b in enumerate(beams):
                sign = skew_sign_for_angle(b.skew_angle)
                v0 = recon.beam_exit_v_mm(idx)
                v_at_w = v0 + sign * w_click * float(np.tan(np.deg2rad(b.refracted_angle)))
                err = abs(v_click - v_at_w)
                if err < best_err:
                    best_err = err
                    best_idx = idx
        self.beam_clicked.emit(best_idx)
        self.point_clicked.emit(v_click, max(0.0, w_click))
