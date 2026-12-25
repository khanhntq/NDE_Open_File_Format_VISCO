"""OmniPC-style PAUT S-Scan (Sectorial / End-View) viewport supporting Single & Dual-Sided (90°+270°) fans."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import get_lut
from opennde_studio.dsp.sscan_reconstruct import (
    SScanImage,
    SScanReconstructor,
    composite_sscan_images,
    skew_sign_for_angle,
)
from opennde_studio.dsp.weld_overlay import WeldOverlayGeometry


class SScanView(QWidget):
    """Sectorial/Linear S-Scan fan view with single or dual-sided (90° + 270°) weld bevel overlay."""

    beam_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reconstructors: list[SScanReconstructor] = []
        self._overlay_items: list[pg.GraphicsObject] = []
        self._fan_items: list[pg.GraphicsObject] = []
        self._ray_items: list[pg.PlotDataItem] = []
        self._show_weld_overlay = True
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QWidget()
        hdr.setStyleSheet("background-color: #101D2E; border-bottom: 1px solid #223854;")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(8, 3, 8, 3)
        self.title_label = QLabel("S-SCAN (Sectorial End-View)")
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self.plot = pg.PlotWidget()
        self.plot.setBackground("#000000")
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.invertY(True)
        self.plot.setAspectLocked(True, ratio=1.0)
        self.plot.setLabel("left", "Depth W (mm)", color="#9CE67E")
        self.plot.setLabel("bottom", "Index V — Weld Center = 0 (mm)", color="#B9A0F8")
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
        self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
        self.plot.getAxis("left").setTextPen("#A8E6B8")
        self.plot.getAxis("bottom").setTextPen("#C9B8F8")

        self.img_item = pg.ImageItem()
        self.img_item.setLookupTable(get_lut("OmniScan Dark"))
        self.img_item.setLevels((0.0, 100.0))
        self.plot.addItem(self.img_item)

        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def set_palette(self, palette_name: str) -> None:
        lut_name = "OmniScan Dark" if palette_name == "OmniScan Classic (White BG)" else palette_name
        self.img_item.setLookupTable(get_lut(lut_name))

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
        self.title_label.setText(title_text)
        self.info_label.setText(f"Plate T={overlay.thickness_mm:.1f} mm")

        for item in self._fan_items + self._overlay_items + self._ray_items:
            self.plot.removeItem(item)
        self._fan_items.clear()
        self._overlay_items.clear()
        self._ray_items.clear()

        fan_colors = ["#4E7EB5", "#B5784E", "#4EB58C", "#A062C4"]
        ray_colors = ["#39D0FF", "#FFA839", "#34D399", "#D67BFF"]

        for idx, recon in enumerate(self._reconstructors):
            fan_pen = pg.mkPen(fan_colors[idx % len(fan_colors)], width=1.1)
            for rv, rw in recon.fan_boundary_polylines_mm():
                line = self.plot.plot(rv, rw, pen=fan_pen)
                self._fan_items.append(line)
            ray_item = self.plot.plot(pen=pg.mkPen(ray_colors[idx % len(ray_colors)], width=1.5))
            self._ray_items.append(ray_item)

        # Specimen top surface & skip depth lines
        top_line = pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen("#94B3D6", width=1.2))
        self.plot.addItem(top_line)
        self._overlay_items.append(top_line)

        for idx, d_mm in enumerate(overlay.skip_depths_mm, start=1):
            pen = pg.mkPen(
                "#D8E6F5" if idx == 1 else "#829DBB",
                width=1.3 if idx == 1 else 1.0,
                style=Qt.PenStyle.DashLine,
            )
            skip_line = pg.InfiniteLine(pos=d_mm, angle=0, pen=pen)
            self.plot.addItem(skip_line)
            self._overlay_items.append(skip_line)

        bevel_pen_1 = pg.mkPen("#FFFFFF", width=1.6, style=Qt.PenStyle.DashLine)
        bevel_pen_2 = pg.mkPen("#9BB5D2", width=1.1, style=Qt.PenStyle.DotLine)
        center_pen = pg.mkPen("#6C8CAE", width=1.0, style=Qt.PenStyle.DashDotLine)
        haz_pen = pg.mkPen("#5D7B9B", width=0.9, style=Qt.PenStyle.DotLine)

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
        if self._reconstructors:
            v_min = min(r.v_min_mm for r in self._reconstructors)
            v_max = max(r.v_max_mm for r in self._reconstructors)
            w_min = min(r.w_min_mm for r in self._reconstructors)
            w_max = max(r.w_max_mm for r in self._reconstructors)
            self.plot.setXRange(v_min, v_max, padding=0.04)
            self.plot.setYRange(w_min - 3.0, w_max, padding=0.02)

    def update_sscan(self, sscan: SScanImage, active_beam_idx: int) -> None:
        self.update_multi_sscan([sscan], [active_beam_idx])

    def update_multi_sscan(
        self,
        images: list[SScanImage],
        active_beam_indices: list[int],
    ) -> None:
        if not images:
            self.img_item.clear()
            return
        comp = composite_sscan_images(images)
        clean = np.nan_to_num(comp.image, nan=0.0)
        self.img_item.setImage(clean, autoLevels=False)
        self.img_item.setRect(
            QRectF(
                comp.v_min_mm,
                comp.w_min_mm,
                comp.v_max_mm - comp.v_min_mm,
                comp.w_max_mm - comp.w_min_mm,
            )
        )
        for idx, ray_item in enumerate(self._ray_items):
            if idx < len(self._reconstructors) and self._reconstructors[idx].enabled:
                b_idx = active_beam_indices[idx] if idx < len(active_beam_indices) else 0
                rv, rw = self._reconstructors[idx].beam_ray_polyline_mm(b_idx)
                ray_item.setData(rv, rw)
            else:
                ray_item.setData([], [])

    def _on_mouse_clicked(self, event) -> None:
        if not self._reconstructors or not self._reconstructors[0].enabled:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        v_click, w_click = float(pt.x()), float(pt.y())
        if w_click <= 0.5:
            return
        beams = self._reconstructors[0].beams
        best_idx = 0
        best_err = 1e9
        for idx, b in enumerate(beams):
            sign = skew_sign_for_angle(b.skew_angle)
            v0 = b.v_offset * 1000.0
            ang_click = float(np.rad2deg(np.arctan2((v_click - v0) * sign, w_click)))
            err = abs(ang_click - b.refracted_angle)
            if err < best_err:
                best_err = err
                best_idx = idx
        self.beam_clicked.emit(best_idx)
