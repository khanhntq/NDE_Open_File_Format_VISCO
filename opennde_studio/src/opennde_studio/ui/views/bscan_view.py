"""OmniPC-style B-Scan (Side View) viewport supporting Video Smooth, white BG, TrueDepth Merged B-Scan & VI/EN i18n."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import get_lut, is_light_palette
from opennde_studio.dsp.smoothing import anisotropic_diffusion_peak_preserving
from opennde_studio.i18n import i18n, tr


class BScanView(QWidget):
    """Side-view B-Scan displaying acoustic echoes along the weld length vs TrueDepth."""

    scan_index_selected = Signal(int)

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
        self._palette_name = "OmniScan Classic (White BG)"
        self._is_bipolar = False
        self._video_smooth = True
        self._full_bounds: tuple[float, float, float, float] | None = None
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
        self.title_label = QLabel(tr("view.bscan_default"))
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
        self.plot.getAxis("left").setWidth(56)
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.showAxis("right", True)
        self.plot.getAxis("right").setWidth(46)
        self.plot.getAxis("right").enableAutoSIPrefix(False)

        self.img_item = pg.ImageItem()
        self.plot.addItem(self.img_item)

        self.scan_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=True,
            pen=pg.mkPen("#0055BB", width=1.6),
            hoverPen=pg.mkPen("#D97706", width=2.2),
        )
        self.scan_cursor.sigPositionChanged.connect(self._on_cursor_dragged)
        self.plot.addItem(self.scan_cursor)

        self.set_palette(self._palette_name, is_bipolar=False)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _left_axis_label(self) -> str:
        if self._y_axis_kind == "sound_path_mm":
            return tr("axis.sound_path_mm")
        return tr("axis.depth_mm")

    def _apply_theme(self, light: bool) -> None:
        left_lbl = self._left_axis_label()
        time_lbl = tr("axis.time_us")
        scan_lbl = tr("axis.scan_mm")
        if light:
            self.plot.setBackground("#FFFFFF")
            self.plot.setLabel("left", left_lbl, color="#1B5E20")
            self.plot.setLabel("right", time_lbl, color="#334155")
            self.plot.setLabel("bottom", scan_lbl, color="#4A148C")
            self.plot.getAxis("left").setPen(pg.mkPen("#2E7D32"))
            self.plot.getAxis("right").setPen(pg.mkPen("#64748B"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#5E35B1"))
            self.plot.getAxis("left").setTextPen("#1E293B")
            self.plot.getAxis("right").setTextPen("#334155")
            self.plot.getAxis("bottom").setTextPen("#1E293B")
            self.scan_cursor.setPen(pg.mkPen("#0055BB", width=1.6))
        else:
            self.plot.setBackground("#000000")
            self.plot.setLabel("left", left_lbl, color="#9CE67E")
            self.plot.setLabel("right", time_lbl, color="#9BB5D2")
            self.plot.setLabel("bottom", scan_lbl, color="#B9A0F8")
            self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
            self.plot.getAxis("right").setPen(pg.mkPen("#5D7B9B"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
            self.plot.getAxis("left").setTextPen("#A8E6B8")
            self.plot.getAxis("right").setTextPen("#9BB5D2")
            self.plot.getAxis("bottom").setTextPen("#C9B8F8")
            self.scan_cursor.setPen(pg.mkPen("#39D0FF", width=1.6))

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_theme(light=(not self._is_bipolar and is_light_palette(self._palette_name)))
        if self._raw_data is None:
            self.title_label.setText(tr("view.bscan_default"))
        else:
            self._refresh_header()

    def _refresh_header(self) -> None:
        if self._merged:
            mode_txt = tr("view.bscan_merged_sp") if self._y_axis_kind == "sound_path_mm" else tr("view.bscan_merged")
        else:
            mode_txt = tr("view.bscan_single", angle=self._angle_deg)
        smooth_tag = tr("view.smooth_tag") if self._video_smooth else ""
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
        if self._raw_data is not None:
            self._refresh_header()
            self._render_image(reset_range=False)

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
        palette_name: str = "OmniScan Classic (White BG)",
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

        if self._us_per_mm > 0.0:
            self.plot.showAxis("right", True)
            self.plot.getAxis("right").setScale(self._us_per_mm)
        else:
            self.plot.showAxis("right", False)

        self.set_palette(palette_name, is_bipolar=is_bipolar)
        self._refresh_header()
        self._render_image(reset_range=reset_range)

    def _render_image(self, *, reset_range: bool) -> None:
        if self._raw_data is None:
            return
        disp = (
            anisotropic_diffusion_peak_preserving(
                self._raw_data,
                n_iter=8,
                kappa=22.0,
                gamma=0.16,
                peak_protect_floor=15.0,
                is_bipolar=self._is_bipolar,
            )
            if self._video_smooth
            else self._raw_data
        )
        img = np.nan_to_num(disp, nan=0.0)
        self.img_item.setImage(img, autoLevels=False)

        x0 = float(self._scan_coords_mm[0])
        x1 = float(self._scan_coords_mm[-1]) if self._scan_coords_mm.size > 1 else x0 + 1.0
        y0 = float(self._depth_coords_mm[0])
        y1 = float(self._depth_coords_mm[-1]) if self._depth_coords_mm.size > 1 else y0 + 1.0
        self.img_item.setRect(QRectF(x0, y0, max(1e-3, x1 - x0), max(1e-3, y1 - y0)))
        self._full_bounds = (x0, x1, y0, y1)
        if reset_range:
            self.reset_zoom()

    def reset_zoom(self) -> None:
        if self._full_bounds is None:
            return
        x0, x1, y0, y1 = self._full_bounds
        self.plot.setXRange(x0, x1, padding=0.01)
        self.plot.setYRange(y0, y1, padding=0.01)

    def set_scan_position_mm(self, scan_mm: float) -> None:
        self.scan_cursor.blockSignals(True)
        self.scan_cursor.setValue(scan_mm)
        self.scan_cursor.blockSignals(False)

    def _emit_index_for_x(self, x_mm: float) -> None:
        if self._scan_coords_mm.size == 0:
            return
        idx = int(np.argmin(np.abs(self._scan_coords_mm - x_mm)))
        self.scan_index_selected.emit(idx)

    def _on_cursor_dragged(self) -> None:
        self._emit_index_for_x(float(self.scan_cursor.value()))

    def _on_mouse_clicked(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._emit_index_for_x(float(pt.x()))
