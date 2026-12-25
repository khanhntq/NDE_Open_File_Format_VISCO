"""OmniPC-style PAUT S-Scan (Sectorial / Linear End-View) viewport with Video Smooth & VI/EN i18n."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import get_lut, is_light_palette
from opennde_studio.dsp.smoothing import anisotropic_diffusion_peak_preserving
from opennde_studio.dsp.sscan_reconstruct import (
    SScanImage,
    SScanReconstructor,
    composite_sscan_images,
    skew_sign_for_angle,
)
from opennde_studio.dsp.weld_overlay import WeldOverlayGeometry
from opennde_studio.i18n import i18n, tr


class SScanView(QWidget):
    """Sectorial/Linear S-Scan fan view with peak-preserving Anisotropic Diffusion & weld bevel overlay."""

    beam_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reconstructors: list[SScanReconstructor] = []
        self._overlay: WeldOverlayGeometry | None = None
        self._title_text: str = ""
        self._palette_name = "OmniScan Classic (White BG)"
        self._video_smooth = True
        self._last_comp_image: SScanImage | None = None
        self._overlay_items: list[pg.GraphicsObject] = []
        self._fan_items: list[pg.GraphicsObject] = []
        self._ray_items: list[pg.PlotDataItem] = []
        self._last_active_beams: list[int] = []
        self._full_bounds: tuple[float, float, float, float] | None = None
        self._show_weld_overlay = True
        self._build_ui()
        i18n.language_changed.connect(self.retranslate_ui)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QWidget()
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

        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.invertY(True)
        self.plot.setAspectLocked(True, ratio=1.0)
        self.plot.getAxis("left").setWidth(56)
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)

        self.img_item = pg.ImageItem()
        self.img_item.setLevels((0.0, 100.0))
        self.plot.addItem(self.img_item)

        self._apply_canvas_theme(self._palette_name)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _apply_canvas_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        w_lbl = tr("axis.depth_w_mm")
        v_lbl = tr("axis.index_v_weld")
        if light:
            self.plot.setBackground("#FFFFFF")
            self.plot.setLabel("left", w_lbl, color="#1B5E20")
            self.plot.setLabel("bottom", v_lbl, color="#4A148C")
            self.plot.getAxis("left").setPen(pg.mkPen("#2E7D32"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#5E35B1"))
            self.plot.getAxis("left").setTextPen("#1E293B")
            self.plot.getAxis("bottom").setTextPen("#1E293B")
        else:
            self.plot.setBackground("#000000")
            self.plot.setLabel("left", w_lbl, color="#9CE67E")
            self.plot.setLabel("bottom", v_lbl, color="#B9A0F8")
            self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
            self.plot.getAxis("left").setTextPen("#A8E6B8")
            self.plot.getAxis("bottom").setTextPen("#C9B8F8")
        self.img_item.setLookupTable(get_lut(palette_name))

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_canvas_theme(self._palette_name)
        self._refresh_header()

    def _refresh_header(self) -> None:
        base_title = self._title_text or tr("view.sscan_default")
        smooth_tag = tr("view.smooth_tag") if (self._title_text and self._video_smooth) else ""
        self.title_label.setText(f"{base_title}{smooth_tag}")

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_canvas_theme(palette_name)
        if self._reconstructors and self._overlay is not None:
            self._rebuild_overlays()
            self._refresh_rays()

    def set_video_smooth(self, enabled: bool) -> None:
        self._video_smooth = bool(enabled)
        self._refresh_header()
        if self._last_comp_image is not None:
            self._render_sscan_image(self._last_comp_image)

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
        self._refresh_header()
        self.info_label.setText(f"{overlay.specimen_label} T={overlay.thickness_mm:.2f} mm")

        self._rebuild_overlays()

        if self._reconstructors:
            v_min = min(r.v_min_mm for r in self._reconstructors)
            v_max = max(r.v_max_mm for r in self._reconstructors)
            w_min = min(r.w_min_mm for r in self._reconstructors)
            w_max = max(r.w_max_mm for r in self._reconstructors)
            top_pad = min(2.5, max(0.8, overlay.thickness_mm * 0.25))
            self._full_bounds = (v_min, v_max, w_min - top_pad, w_max)
            self.reset_zoom()

    def reset_zoom(self) -> None:
        if self._full_bounds is None:
            return
        v_min, v_max, w_min, w_max = self._full_bounds
        self.plot.setXRange(v_min, v_max, padding=0.04)
        self.plot.setYRange(w_min, w_max, padding=0.02)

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

        self.set_weld_overlay_visible(self._show_weld_overlay)

    def _refresh_rays(self) -> None:
        for idx, ray_item in enumerate(self._ray_items):
            if idx < len(self._reconstructors) and self._reconstructors[idx].enabled:
                b_idx = self._last_active_beams[idx] if idx < len(self._last_active_beams) else 0
                rv, rw = self._reconstructors[idx].beam_ray_polyline_mm(b_idx)
                ray_item.setData(rv, rw)
            else:
                ray_item.setData([], [])

    def update_sscan(self, sscan: SScanImage, active_beam_idx: int) -> None:
        self.update_multi_sscan([sscan], [active_beam_idx])

    def update_multi_sscan(
        self,
        images: list[SScanImage],
        active_beam_indices: list[int],
    ) -> None:
        self._last_active_beams = list(active_beam_indices)
        if not images:
            self._last_comp_image = None
            self.img_item.clear()
            return
        comp = composite_sscan_images(images)
        self._last_comp_image = comp
        self._render_sscan_image(comp)
        self._refresh_rays()

    def _render_sscan_image(self, comp: SScanImage) -> None:
        disp = (
            anisotropic_diffusion_peak_preserving(
                comp.image,
                n_iter=8,
                kappa=22.0,
                gamma=0.16,
                peak_protect_floor=15.0,
            )
            if self._video_smooth
            else comp.image
        )
        clean = np.nan_to_num(disp, nan=0.0)
        self.img_item.setImage(clean, autoLevels=False)
        self.img_item.setRect(
            QRectF(
                comp.v_min_mm,
                comp.w_min_mm,
                comp.v_max_mm - comp.v_min_mm,
                comp.w_max_mm - comp.w_min_mm,
            )
        )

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
