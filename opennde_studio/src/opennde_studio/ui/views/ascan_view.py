"""OmniPC-style Vertical A-Scan viewport (Y = Depth mm / Time µs, X = Amplitude %) with Peak Amplitude Label & VI/EN i18n.

Always displays raw unsmoothed A-Scan waveform data (never altered by Video Smooth).
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import DEFAULT_PALETTE_NAME, is_light_palette
from opennde_studio.i18n import i18n, tr
from opennde_studio.ui.views.olympus_axis import (
    BOTTOM_AXIS_HEIGHT_PX,
    CURSOR_HOVER_COLOR,
    LEFT_AXIS_WIDTH_PX,
    RIGHT_AXIS_WIDTH_PX,
    OlympusAxisItem,
    cursor_color,
    format_cursor_value,
    make_cursor_badge,
)


class AScanView(QWidget):
    """Vertical OmniPC A-Scan waveform plot with Depth (left) / Time (right) Y-axes, Amplitude X-axis & Peak Text Label."""

    depth_selected = Signal(float)  # TrueDepth (mm)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette_name = DEFAULT_PALETTE_NAME
        self._full_x_bounds: tuple[float, float] = (0.0, 115.0)
        self._full_y_bounds: tuple[float, float] = (0.0, 25.0)
        self._last_group_name = ""
        self._last_angle_deg = 0.0
        self._last_scan_mm = 0.0
        self._last_has_data = True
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
        self.title_label = QLabel(tr("view.ascan_default"))
        self.title_label.setStyleSheet("color: #E2EEF9; font-weight: 700; font-size: 11px;")
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #8CA8C7; font-size: 10px;")
        h_lay.addWidget(self.title_label)
        h_lay.addStretch(1)
        h_lay.addWidget(self.info_label)
        lay.addWidget(hdr)

        self._left_axis = OlympusAxisItem("left", role="ut")
        self._right_axis = OlympusAxisItem("right", role="time")
        self._bottom_axis = OlympusAxisItem("bottom", role="amplitude")
        self.plot = pg.PlotWidget(
            axisItems={
                "left": self._left_axis,
                "right": self._right_axis,
                "bottom": self._bottom_axis,
            }
        )
        self.plot.showGrid(x=True, y=True, alpha=0.20)
        self.plot.invertY(True)
        self.plot.showAxis("right", True)
        self.plot.showAxis("top", False)
        self._left_axis.setWidth(LEFT_AXIS_WIDTH_PX)
        self._right_axis.setWidth(RIGHT_AXIS_WIDTH_PX)
        self._bottom_axis.setHeight(BOTTOM_AXIS_HEIGHT_PX)
        self.plot.plotItem.layout.setContentsMargins(0, 1, 1, 1)
        self.plot.getViewBox().setDefaultPadding(0.0)
        # Lock Amplitude (X) axis interaction; allow zooming/panning only along Depth/Time (Y)
        self.plot.setMouseEnabled(x=False, y=True)

        # Gate A shaded horizontal depth band + vertical threshold bar
        self.gate_a_region = pg.LinearRegionItem(
            values=(0.0, 0.0),
            orientation="horizontal",
            movable=False,
            brush=pg.mkBrush(220, 38, 38, 22),
            pen=pg.mkPen(220, 38, 38, 90, width=1.0),
        )
        self.gate_a_region.setVisible(False)
        self.plot.addItem(self.gate_a_region)

        # Raw unsmoothed A-Scan waveform trace (X = Amplitude %, Y = Depth mm)
        self.curve = self.plot.plot(pen=pg.mkPen("#1D4ED8", width=1.4))

        # Gate A (red vertical bar) & Gate B (green dashed vertical bar)
        self.gate_a_line = self.plot.plot(pen=pg.mkPen("#DC2626", width=2.2))
        self.gate_b_line = self.plot.plot(pen=pg.mkPen("#16A34A", width=1.8, style=Qt.PenStyle.DashLine))

        # Synchronized horizontal TrueDepth cursor line (dark blue)
        self.depth_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=0,
            movable=True,
            pen=pg.mkPen(cursor_color(True), width=1.2, style=Qt.PenStyle.DashLine),
            hoverPen=pg.mkPen(CURSOR_HOVER_COLOR, width=1.8),
        )
        self.depth_cursor.setZValue(15)
        self.depth_cursor.setVisible(False)
        self.depth_cursor.sigPositionChanged.connect(self._on_depth_dragged)
        self.plot.addItem(self.depth_cursor)

        self.depth_badge = make_cursor_badge("ut", anchor=(0.0, 0.5), z_value=25.0)
        self.amp_badge = make_cursor_badge("amplitude", anchor=(1.0, 0.5), z_value=25.0)
        self.plot.addItem(self.depth_badge)
        self.plot.addItem(self.amp_badge)
        self._cursor_amp_pct: float | None = None

        # Peak dot & adjacent amplitude text readout
        self.peak_marker = pg.ScatterPlotItem(
            size=8,
            brush=pg.mkBrush("#DC2626"),
            pen=pg.mkPen("#FFFFFF", width=1.2),
        )
        self.plot.addItem(self.peak_marker)

        self.peak_label = pg.TextItem("", anchor=(-0.18, 0.5))
        lbl_font = QFont("Consolas", 9)
        lbl_font.setBold(True)
        self.peak_label.setFont(lbl_font)
        self.peak_label.setZValue(30)
        self.peak_label.setVisible(False)
        self.plot.addItem(self.peak_label)

        self._apply_theme(self._palette_name)
        self.plot.plotItem.vb.sigRangeChanged.connect(self._position_cursor_badges)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        lay.addWidget(self.plot)

    def _apply_theme(self, palette_name: str) -> None:
        light = is_light_palette(palette_name)
        depth_lbl = tr("axis.depth_mm")
        time_lbl = tr("axis.time_us")
        amp_lbl = tr("axis.amp_pct")
        self._left_axis.set_olympus_role("ut")
        self._right_axis.set_olympus_role("time")
        self._bottom_axis.set_olympus_role("amplitude")
        self.plot.setLabel("left", depth_lbl)
        self.plot.setLabel("right", time_lbl)
        self.plot.setLabel("bottom", amp_lbl)
        self.depth_cursor.setPen(pg.mkPen(cursor_color(light), width=1.2, style=Qt.PenStyle.DashLine))
        if light:
            self.plot.setBackground("#FFFFFF")
            self.curve.setPen(pg.mkPen("#1D4ED8", width=1.4))
            self.gate_a_line.setPen(pg.mkPen("#DC2626", width=2.2))
            self.gate_b_line.setPen(pg.mkPen("#15803D", width=1.8, style=Qt.PenStyle.DashLine))
            self.gate_a_region.setBrush(pg.mkBrush(220, 38, 38, 20))
            self.peak_marker.setBrush(pg.mkBrush("#DC2626"))
            self.peak_marker.setPen(pg.mkPen("#FFFFFF", width=1.2))
            self.peak_label.setColor("#B91C1C")
            self.peak_label.fill = pg.mkBrush(255, 255, 255, 220)
            self.peak_label.border = pg.mkPen("#FCA5A5", width=1.0)
        else:
            self.plot.setBackground("#000000")
            self.curve.setPen(pg.mkPen("#E6EA7E", width=1.4))
            self.gate_a_line.setPen(pg.mkPen("#FF4B4B", width=2.2))
            self.gate_b_line.setPen(pg.mkPen("#2ECC71", width=1.8, style=Qt.PenStyle.DashLine))
            self.gate_a_region.setBrush(pg.mkBrush(255, 75, 75, 28))
            self.peak_marker.setBrush(pg.mkBrush("#FF3B3B"))
            self.peak_marker.setPen(pg.mkPen("#FFFFFF", width=1.2))
            self.peak_label.setColor("#FFE033")
            self.peak_label.fill = pg.mkBrush(12, 22, 36, 215)
            self.peak_label.border = pg.mkPen("#FF5252", width=1.0)
        self.peak_label.update()

    def _position_cursor_badges(self, *_args) -> None:
        if not self.depth_cursor.isVisible():
            self.depth_badge.setVisible(False)
            self.amp_badge.setVisible(False)
            return
        vr = self.plot.viewRange()
        x0, x1 = float(min(vr[0])), float(max(vr[0]))
        y0, y1 = float(min(vr[1])), float(max(vr[1]))
        wy = float(np.clip(float(self.depth_cursor.value()), y0, y1))
        self.depth_badge.setText(format_cursor_value(float(self.depth_cursor.value()), "ut"))
        self.depth_badge.setPos(x0, wy)
        self.depth_badge.setVisible(True)
        if self._cursor_amp_pct is not None:
            self.amp_badge.setText(format_cursor_value(self._cursor_amp_pct, "amplitude"))
            self.amp_badge.setPos(x1, wy)
            self.amp_badge.setVisible(True)
        else:
            self.amp_badge.setVisible(False)

    def set_depth_position_mm(self, depth_mm: float, amp_pct: float | None = None) -> None:
        self.depth_cursor.blockSignals(True)
        self.depth_cursor.setValue(float(depth_mm))
        self.depth_cursor.setVisible(True)
        self.depth_cursor.blockSignals(False)
        self._cursor_amp_pct = None if amp_pct is None else float(amp_pct)
        self._position_cursor_badges()

    def _on_depth_dragged(self) -> None:
        self.depth_selected.emit(float(self.depth_cursor.value()))

    def _on_mouse_clicked(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.plot.plotItem.vb.mapSceneToView(event.scenePos())
        self.depth_selected.emit(float(pt.y()))

    def retranslate_ui(self, _lang: str = "") -> None:
        self._apply_theme(self._palette_name)
        if not self._last_group_name:
            self.title_label.setText(tr("view.ascan_default"))
        else:
            status_note = "" if self._last_has_data else tr("view.no_data_tag")
            self.info_label.setText(tr("view.ascan_scan", scan=self._last_scan_mm, note=status_note))

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self._apply_theme(palette_name)

    def _apply_zoom_limits(self) -> None:
        x0, x1 = self._full_x_bounds
        y0, y1 = self._full_y_bounds
        x_span = max(1e-6, x1 - x0)
        y_span = max(1e-6, y1 - y0)
        vb = self.plot.getViewBox()
        vb.setLimits(
            xMin=x0,
            xMax=x1,
            minXRange=x_span,
            maxXRange=x_span,
            yMin=y0,
            yMax=y1,
            maxYRange=y_span,
        )

    def reset_zoom(self) -> None:
        self._apply_zoom_limits()
        self.plot.setXRange(self._full_x_bounds[0], self._full_x_bounds[1], padding=0.0)
        self.plot.setYRange(self._full_y_bounds[0], self._full_y_bounds[1], padding=0.0)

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
        self._last_group_name = group_name
        self._last_angle_deg = angle_deg
        self._last_scan_mm = scan_mm
        self._last_has_data = has_data

        self.title_label.setText(f"A-SCAN  ({group_name}  |  {angle_deg:.1f}°)")
        status_note = "" if has_data else tr("view.no_data_tag")
        self.info_label.setText(tr("view.ascan_scan", scan=scan_mm, note=status_note))

        if us_per_mm > 0.0:
            self.plot.getAxis("right").setScale(us_per_mm)

        if not has_data or depth_mm.size == 0:
            self.curve.setData([], [])
            self.peak_marker.setData([], [])
            self.peak_label.setVisible(False)
            return

        # Vertical orientation: X = Raw Amplitude (%), Y = Depth (mm) downward
        self.curve.setData(amp_pct, depth_mm)

        peak_abs = float(np.nanmax(np.abs(amp_pct))) if amp_pct.size else 100.0
        if is_bipolar:
            x_lim = max(105.0, min(820.0, peak_abs * 1.10))
            new_x_bounds = (-x_lim, x_lim)
        else:
            x_lim = max(115.0, min(820.0, peak_abs * 1.12))
            new_x_bounds = (0.0, x_lim)

        d0 = float(depth_mm[0])
        d1 = float(depth_mm[-1]) if depth_mm.size > 1 else d0 + 1.0
        self._full_y_bounds = (min(d0, d1), max(d0, d1))

        if reset_range:
            self._full_x_bounds = new_x_bounds
            self.reset_zoom()
        else:
            cur_x0, cur_x1 = self._full_x_bounds
            if not is_bipolar and peak_abs > cur_x1 * 0.96 and cur_x0 <= 1.0:
                self._full_x_bounds = (0.0, x_lim)
                self._apply_zoom_limits()
                self.plot.setXRange(0.0, x_lim, padding=0.0)
            else:
                self._apply_zoom_limits()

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
            p_amp, p_dep = float(peak_pt[0]), float(peak_pt[1])
            self.peak_marker.setData([p_amp], [p_dep])
            self.peak_label.setText(f"{p_amp:.1f}%")
            # Smart anchor so peak label never clips off the right border of the A-Scan plot!
            x_hi = max(self._full_x_bounds[1], float(self.plot.viewRange()[0][1]))
            if p_amp >= x_hi * 0.68:
                self.peak_label.setAnchor((1.14, 0.5))
            else:
                self.peak_label.setAnchor((-0.18, 0.5))
            self.peak_label.setPos(p_amp, p_dep)
            self.peak_label.setVisible(True)
        else:
            self.peak_marker.setData([], [])
            self.peak_label.setVisible(False)
