"""OmniPC-style Vertical A-Scan viewport (Y = Depth/Time downward, X = Amplitude %) with white/dark theme & linked zoom."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import is_light_palette


class AScanView(QWidget):
    """Real-time vertical ultrasonic A-Scan waveform (Amplitude % on X, Depth mm / Time µs on Y)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette_name = "OmniScan Classic (White BG)"
        self._full_x_bounds: tuple[float, float] = (0.0, 115.0)
        self._full_y_bounds: tuple[float, float] = (0.0, 30.0)
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QWidget()
        hdr.setStyleSheet("background-color: #101D2E; border-bottom: 1px solid #223854;")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(8, 3, 8, 3)
        self.title_label = QLabel("A-SCAN")
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.20)
        self.plot.invertY(True)
        self.plot.showAxis("right", True)
        self.plot.getAxis("left").setWidth(56)
        self.plot.getAxis("right").setWidth(48)
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("right").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)

        self.curve = self.plot.plot(pen=pg.mkPen("#0047B3", width=1.45))
        self.gate_a_line = self.plot.plot(pen=pg.mkPen("#D92020", width=2.2))
        self.gate_b_line = self.plot.plot(
            pen=pg.mkPen("#15803D", width=1.8, style=Qt.PenStyle.DashLine)
        )

        # Horizontal shaded Gate A band spanning depth range [y0, y1]
        self.gate_a_region = pg.LinearRegionItem(
            values=(2.0, 10.0),
            orientation="horizontal",
            brush=pg.mkBrush(220, 38, 38, 22),
            pen=pg.mkPen(220, 38, 38, 95),
            movable=False,
        )
        self.plot.addItem(self.gate_a_region)

        self.peak_marker = pg.ScatterPlotItem(
            size=9,
            pen=pg.mkPen("#FFFFFF", width=1.3),
            brush=pg.mkBrush("#DC2626"),
            symbol="o",
        )
        self.plot.addItem(self.peak_marker)

        self._apply_theme(self._palette_name)
        lay.addWidget(self.plot)

    def _apply_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        if light:
            self.plot.setBackground("#FFFFFF")
            self.plot.setLabel("left", "Depth (mm)", color="#1B5E20")
            self.plot.setLabel("right", "Time (µs)", color="#0D47A1")
            self.plot.setLabel("bottom", "Amplitude (%)", color="#4A148C")
            self.plot.getAxis("left").setPen(pg.mkPen("#2E7D32"))
            self.plot.getAxis("right").setPen(pg.mkPen("#1565C0"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#5E35B1"))
            self.plot.getAxis("left").setTextPen("#1E293B")
            self.plot.getAxis("right").setTextPen("#1E3A8A")
            self.plot.getAxis("bottom").setTextPen("#1E293B")
            self.curve.setPen(pg.mkPen("#0047B3", width=1.45))
            self.gate_a_line.setPen(pg.mkPen("#D92020", width=2.2))
            self.gate_b_line.setPen(pg.mkPen("#15803D", width=1.8, style=Qt.PenStyle.DashLine))
            self.gate_a_region.setBrush(pg.mkBrush(220, 38, 38, 22))
        else:
            self.plot.setBackground("#000000")
            self.plot.setLabel("left", "Depth (mm)", color="#9CE67E")
            self.plot.setLabel("right", "Time (µs)", color="#6EC6FF")
            self.plot.setLabel("bottom", "Amplitude (%)", color="#B9A0F8")
            self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
            self.plot.getAxis("right").setPen(pg.mkPen("#2B8BE6"))
            self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
            self.plot.getAxis("left").setTextPen("#A8E6B8")
            self.plot.getAxis("right").setTextPen("#9BD2FF")
            self.plot.getAxis("bottom").setTextPen("#C9B8F8")
            self.curve.setPen(pg.mkPen("#FFE033", width=1.4))
            self.gate_a_line.setPen(pg.mkPen("#FF4A4A", width=2.2))
            self.gate_b_line.setPen(pg.mkPen("#32D76B", width=1.8, style=Qt.PenStyle.DashLine))
            self.gate_a_region.setBrush(pg.mkBrush(255, 74, 74, 24))

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_theme(palette_name)

    def reset_zoom(self) -> None:
        self.plot.setXRange(self._full_x_bounds[0], self._full_x_bounds[1], padding=0.02)
        self.plot.setYRange(self._full_y_bounds[0], self._full_y_bounds[1], padding=0.01)

    def update_waveform(
        self,
        depth_mm: np.ndarray,
        amp_pct: np.ndarray,
        *,
        group_name: str,
        angle_deg: float,
        scan_mm: float,
        us_per_mm: float = 1.0,
        gate_a_depth: tuple[float, float, float] | None = None,  # (d_start_mm, d_end_mm, thresh_pct)
        gate_b_depth: tuple[float, float, float] | None = None,
        peak_pt: tuple[float, float] | None = None,  # (amp_pct, depth_mm)
        is_bipolar: bool = False,
        has_data: bool = True,
        reset_range: bool = False,
    ) -> None:
        self.title_label.setText(f"A-SCAN  ({group_name}  |  {angle_deg:.1f}°)")
        status_note = "" if has_data else "  [NO DATA]"
        self.info_label.setText(f"Scan: {scan_mm:.1f} mm{status_note}")

        if us_per_mm > 0.0:
            self.plot.getAxis("right").setScale(us_per_mm)

        if not has_data or depth_mm.size == 0:
            self.curve.setData([], [])
            self.peak_marker.setData([], [])
            return

        # Vertical orientation: X = Amplitude (%), Y = Depth (mm) downward
        self.curve.setData(amp_pct, depth_mm)

        peak_abs = float(np.nanmax(np.abs(amp_pct))) if amp_pct.size else 100.0
        if is_bipolar:
            x_lim = max(105.0, min(205.0, peak_abs * 1.08))
            self._full_x_bounds = (-x_lim, x_lim)
        else:
            x_lim = max(115.0, min(205.0, peak_abs * 1.08))
            self._full_x_bounds = (0.0, x_lim)

        d0 = float(depth_mm[0])
        d1 = float(depth_mm[-1]) if depth_mm.size > 1 else d0 + 1.0
        self._full_y_bounds = (min(d0, d1), max(d0, d1))

        if reset_range:
            self.reset_zoom()
        else:
            # Expand X amplitude limit only if a new peak exceeds current X view right bound
            cur_x0, cur_x1 = self.plot.viewRange()[0]
            if not is_bipolar and peak_abs > cur_x1 * 0.98 and cur_x0 <= 1.0:
                self.plot.setXRange(0.0, x_lim, padding=0.02)

        if gate_a_depth is not None:
            gd0, gd1, g_thr = gate_a_depth
            self.gate_a_line.setData([g_thr, g_thr], [gd0, gd1])
            self.gate_a_region.setRegion((min(gd0, gd1), max(gd0, gd1)))
            self.gate_a_region.setVisible(True)
        else:
            self.gate_a_line.setData([], [])
            self.gate_a_region.setVisible(False)

        if gate_b_depth is not None:
            gb0, gb1, gb_thr = gate_b_depth
            self.gate_b_line.setData([gb_thr, gb_thr], [gb0, gb1])
        else:
            self.gate_b_line.setData([], [])

        if peak_pt is not None:
            self.peak_marker.setData([peak_pt[0]], [peak_pt[1]])
        else:
            self.peak_marker.setData([], [])
