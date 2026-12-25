"""OmniPC-style A-Scan viewport with Gate A/B threshold overlays and peak marker."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget


class AScanView(QWidget):
    """Real-time ultrasonic A-Scan waveform plot styled like Evident OmniPC."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Compact header bar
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
        self.plot.setBackground("#000000")
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setLabel("left", "Amplitude (%)", color="#9CE67E")
        self.plot.setLabel("bottom", "Time (µs)", color="#B9A0F8")
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
        self.plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
        self.plot.getAxis("left").setTextPen("#A8E6B8")
        self.plot.getAxis("bottom").setTextPen("#C9B8F8")
        self.plot.setYRange(0.0, 110.0)

        # Crisp yellow OmniScan A-Scan waveform
        self.curve = self.plot.plot(pen=pg.mkPen("#FFE033", width=1.4))

        # Gate A (red) & Gate B (green) horizontal threshold bars
        self.gate_a_line = self.plot.plot(pen=pg.mkPen("#FF4A4A", width=2.2))
        self.gate_b_line = self.plot.plot(pen=pg.mkPen("#32D76B", width=1.8, style=Qt.PenStyle.DashLine))

        # Subtle shaded gate A zone
        self.gate_a_region = pg.LinearRegionItem(
            values=(8.0, 28.0),
            brush=pg.mkBrush(255, 74, 74, 24),
            pen=pg.mkPen(255, 74, 74, 90),
            movable=False,
        )
        self.plot.addItem(self.gate_a_region)

        # Peak dot marker inside Gate A
        self.peak_marker = pg.ScatterPlotItem(
            size=9,
            pen=pg.mkPen("#FFFFFF", width=1.2),
            brush=pg.mkBrush("#FF3B3B"),
            symbol="o",
        )
        self.plot.addItem(self.peak_marker)

        lay.addWidget(self.plot)

    def update_waveform(
        self,
        time_us: np.ndarray,
        amp_pct: np.ndarray,
        *,
        group_name: str,
        angle_deg: float,
        scan_mm: float,
        gate_a: tuple[float, float, float] | None = None,  # (start_us, len_us, thresh_pct)
        gate_b: tuple[float, float, float] | None = None,
        peak_pt: tuple[float, float] | None = None,
        is_bipolar: bool = False,
        has_data: bool = True,
    ) -> None:
        self.title_label.setText(f"A-SCAN  ({group_name}  |  {angle_deg:.1f}°)")
        status_note = "" if has_data else "  [NO DATA]"
        self.info_label.setText(f"Scan: {scan_mm:.1f} mm{status_note}")

        if not has_data or time_us.size == 0:
            self.curve.setData([], [])
            self.peak_marker.setData([], [])
            return

        self.curve.setData(time_us, amp_pct)
        peak_abs = float(np.nanmax(np.abs(amp_pct))) if amp_pct.size else 100.0
        if is_bipolar:
            y_lim = max(105.0, min(205.0, peak_abs * 1.08))
            self.plot.setYRange(-y_lim, y_lim, padding=0.02)
        else:
            y_lim = max(115.0, min(205.0, peak_abs * 1.08))
            self.plot.setYRange(0.0, y_lim, padding=0.02)
        self.plot.setXRange(float(time_us[0]), float(time_us[-1]), padding=0.01)

        if gate_a is not None:
            g_s, g_l, g_thr = gate_a
            self.gate_a_line.setData([g_s, g_s + g_l], [g_thr, g_thr])
            self.gate_a_region.setRegion((g_s, g_s + g_l))
            self.gate_a_region.setVisible(True)
        else:
            self.gate_a_line.setData([], [])
            self.gate_a_region.setVisible(False)

        if gate_b is not None:
            gb_s, gb_l, gb_thr = gate_b
            self.gate_b_line.setData([gb_s, gb_s + gb_l], [gb_thr, gb_thr])
        else:
            self.gate_b_line.setData([], [])

        if peak_pt is not None:
            self.peak_marker.setData([peak_pt[0]], [peak_pt[1]])
        else:
            self.peak_marker.setData([], [])
