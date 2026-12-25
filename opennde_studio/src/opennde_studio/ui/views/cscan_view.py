"""OmniPC-style C-Scan (Top View / Weld Map) viewport with synchronized crosshair cursor & linked zoom."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import get_lut, is_light_palette
from opennde_studio.dsp.gates import CScanResult


class CScanView(QWidget):
    """Top-view C-Scan weld amplitude/TOF map with interactive linked crosshairs."""

    cursor_selected = Signal(int, int)  # (scan_idx, secondary_idx)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cscan: CScanResult | None = None
        self._mode = "peak"  # "peak" | "tof"
        self._palette_name = "OmniScan Classic (White BG)"
        self._full_bounds: tuple[float, float, float, float] | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QWidget()
        hdr.setStyleSheet("background-color: #101D2E; border-bottom: 1px solid #223854;")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(8, 3, 8, 3)
        self.title_label = QLabel("C-SCAN (Weld Map / Top View)")
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.18)
        self.plot.getAxis("left").setWidth(56)
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)

        self.img_item = pg.ImageItem()
        self.img_item.setLevels((0.0, 100.0))
        self.plot.addItem(self.img_item)

        self.v_line = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=True,
            pen=pg.mkPen("#0055BB", width=1.6),
            hoverPen=pg.mkPen("#D97706", width=2.2),
        )
        self.h_line = pg.InfiniteLine(
            pos=55.0,
            angle=0,
            movable=True,
            pen=pg.mkPen("#0055BB", width=1.4),
            hoverPen=pg.mkPen("#D97706", width=2.0),
        )
        self.v_line.sigPositionChanged.connect(self._on_crosshair_moved)
        self.h_line.sigPositionChanged.connect(self._on_crosshair_moved)
        self.plot.addItem(self.v_line)
        self.plot.addItem(self.h_line)

        self._apply_theme(self._palette_name)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _apply_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        sec_label = self._cscan.secondary_label if self._cscan is not None else "Beam Angle (°)"
        if light:
            self.plot.setBackground("#FFFFFF")
            self.plot.setLabel("left", sec_label, color="#1B5E20")
            self.plot.setLabel("bottom", "Scan Position (mm)", color="#4A148C")
            self.plot.getAxis("left").setPen(pg.mkPen("#2E7D32"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#5E35B1"))
            self.plot.getAxis("left").setTextPen("#1E293B")
            self.plot.getAxis("bottom").setTextPen("#1E293B")
            self.v_line.setPen(pg.mkPen("#0055BB", width=1.6))
            self.h_line.setPen(pg.mkPen("#0055BB", width=1.4))
        else:
            self.plot.setBackground("#000000")
            self.plot.setLabel("left", sec_label, color="#9CE67E")
            self.plot.setLabel("bottom", "Scan Position (mm)", color="#B9A0F8")
            self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
            self.plot.getAxis("left").setTextPen("#A8E6B8")
            self.plot.getAxis("bottom").setTextPen("#C9B8F8")
            self.v_line.setPen(pg.mkPen("#39D0FF", width=1.6))
            self.h_line.setPen(pg.mkPen("#39D0FF", width=1.4))
        self.img_item.setLookupTable(get_lut(palette_name))

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_theme(palette_name)

    def set_display_mode(self, mode: str) -> None:
        self._mode = mode
        if self._cscan is not None:
            self._render_current(reset_range=False)

    def set_cscan(
        self,
        cscan: CScanResult,
        *,
        group_name: str,
        gate_desc: str = "Gate A",
        reset_range: bool = True,
    ) -> None:
        self._cscan = cscan
        self._apply_theme(self._palette_name)
        dropouts = int(np.sum(~cscan.has_data_mask[:, 0])) if cscan.has_data_mask.size else 0
        self.title_label.setText(f"C-SCAN  ({group_name} — {gate_desc})")
        self.info_label.setText(
            f"Length: {cscan.scan_coords_mm[-1] - cscan.scan_coords_mm[0]:.1f} mm  |  Drop-outs: {dropouts}"
        )
        self._render_current(reset_range=reset_range)

    def _render_current(self, *, reset_range: bool = True) -> None:
        assert self._cscan is not None
        cs = self._cscan
        if self._mode == "tof":
            raw = cs.peak_tof_us
            finite = raw[np.isfinite(raw)]
            lo, hi = (float(np.percentile(finite, 2)), float(np.percentile(finite, 98))) if finite.size else (0.0, 30.0)
            if hi <= lo:
                hi = lo + 1.0
            self.img_item.setImage(np.nan_to_num(raw, nan=lo), autoLevels=False)
            self.img_item.setLevels((lo, hi))
        else:
            raw = cs.peak_amp_pct
            self.img_item.setImage(np.nan_to_num(raw, nan=0.0), autoLevels=False)
            self.img_item.setLevels((0.0, 100.0))

        x0 = float(cs.scan_coords_mm[0])
        x1 = float(cs.scan_coords_mm[-1]) if cs.scan_coords_mm.size > 1 else x0 + 1.0
        y0 = float(cs.secondary_coords[0])
        y1 = float(cs.secondary_coords[-1]) if cs.secondary_coords.size > 1 else y0 + 1.0
        self.img_item.setRect(QRectF(x0, y0, max(1e-3, x1 - x0), max(1e-3, y1 - y0)))
        self._full_bounds = (x0, x1, y0, y1)
        if reset_range:
            self.reset_zoom()

    def reset_zoom(self) -> None:
        if self._full_bounds is None:
            return
        x0, x1, y0, y1 = self._full_bounds
        self.plot.setXRange(x0, x1, padding=0.01)
        self.plot.setYRange(y0, y1, padding=0.02)

    def set_cursor(self, scan_mm: float, sec_val: float) -> None:
        self.v_line.blockSignals(True)
        self.h_line.blockSignals(True)
        self.v_line.setValue(scan_mm)
        self.h_line.setValue(sec_val)
        self.v_line.blockSignals(False)
        self.h_line.blockSignals(False)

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
