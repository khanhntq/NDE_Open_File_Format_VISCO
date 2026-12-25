"""OmniPC-inspired Top Navigation Bar and Context Ribbon Toolbar."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from opennde_studio.dsp.colormaps import PALETTE_REGISTRY


class _RibbonCard(QFrame):
    """Compact digital readout card matching OmniPC ribbon tiles."""

    def __init__(self, title: str, initial_value: str = "--", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("class", "RibbonCard")
        self.setObjectName("RibbonCard")
        self.setStyleSheet(
            "QFrame#RibbonCard { background-color: #172840; border: 1px solid #294366; "
            "border-radius: 5px; padding: 2px 8px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(1)
        self._title = QLabel(title)
        self._title.setStyleSheet("color: #8CA6C5; font-size: 10px; font-weight: 600;")
        self._value = QLabel(initial_value)
        self._value.setStyleSheet("color: #FFFFFF; font-size: 15px; font-weight: 700;")
        lay.addWidget(self._title)
        lay.addWidget(self._value)

    def set_value(self, text: str) -> None:
        self._value.setText(text)


class OmniPcRibbon(QWidget):
    """Top Evident OmniPC-style tab header and ribbon controls."""

    open_file_requested = Signal()
    load_demo_requested = Signal()
    mode_changed = Signal(str)  # "analysis" | "merge"
    layout_changed = Signal(str)  # "A-B-C-S" | "A-C-S" | "B-S-A" | "C-Scan"
    group_changed = Signal(int)
    palette_changed = Signal(str)
    merged_bscan_toggled = Signal(bool)
    weld_overlay_toggled = Signal(bool)
    cscan_mode_changed = Signal(str)  # "peak" | "tof"
    inspector_toggled = Signal(bool)
    about_requested = Signal()
    reset_zoom_requested = Signal()
    gate_a_changed = Signal(float, float, float)  # start_us, length_us, threshold_pct

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._nav_buttons: dict[str, QPushButton] = {}
        self._suppress_gate_signals = False
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Row 1: Top Menu Tab Strip (OmniPC layout) ---
        nav_bar = QWidget()
        nav_bar.setObjectName("TopNavBar")
        nav_lay = QHBoxLayout(nav_bar)
        nav_lay.setContentsMargins(8, 4, 10, 4)
        nav_lay.setSpacing(4)

        tabs = [
            ("opennde", "OpenNDE"),
            ("gates", "Gates"),
            ("display", "Display"),
            ("merge", "Merge Files"),
        ]
        for key, label in tabs:
            btn = QPushButton(label)
            btn.setProperty("class", "NavTab")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._on_tab_clicked(k))
            nav_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        nav_lay.addStretch(1)

        self.inspector_btn = QPushButton("Inspector")
        self.inspector_btn.setCheckable(True)
        self.inspector_btn.setChecked(True)
        self.inspector_btn.toggled.connect(self.inspector_toggled.emit)
        nav_lay.addWidget(self.inspector_btn)

        self.about_btn = QPushButton("About / VISCO")
        self.about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.about_btn.setToolTip("Thông tin VISCO (visco.com.vn), bản quyền MIT gốc từ Evident & giấy phép mã nguồn mở")
        self.about_btn.clicked.connect(self.about_requested.emit)
        nav_lay.addWidget(self.about_btn)

        self.badge_label = QLabel("No File Loaded")
        self.badge_label.setProperty("class", "BadgeWarn")
        self.badge_label.setStyleSheet(
            "background-color: #24364E; color: #BFD2E8; border: 1px solid #355075; "
            "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;"
        )
        nav_lay.addWidget(self.badge_label)
        root.addWidget(nav_bar)

        # --- Row 2: Context Ribbon Stack ---
        ribbon_wrap = QWidget()
        ribbon_wrap.setObjectName("RibbonBar")
        ribbon_lay = QHBoxLayout(ribbon_wrap)
        ribbon_lay.setContentsMargins(10, 6, 10, 6)
        ribbon_lay.setSpacing(8)

        self.ribbon_stack = QStackedWidget()
        self.ribbon_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ribbon_stack.setFixedHeight(56)

        self.ribbon_stack.addWidget(self._build_main_ribbon())  # 0: opennde
        self.ribbon_stack.addWidget(self._build_gates_ribbon())  # 1: gates
        self.ribbon_stack.addWidget(self._build_display_ribbon())  # 2: display
        self.ribbon_stack.addWidget(self._build_merge_ribbon())  # 3: merge

        ribbon_lay.addWidget(self.ribbon_stack)
        root.addWidget(ribbon_wrap)

        self._set_active_tab("opennde")

    def _build_main_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        open_btn = QPushButton("Open .nde")
        open_btn.setObjectName("PrimaryAction")
        open_btn.setMinimumHeight(42)
        open_btn.clicked.connect(self.open_file_requested.emit)
        lay.addWidget(open_btn)

        demo_btn = QPushButton("Load Demo Weld")
        demo_btn.setMinimumHeight(42)
        demo_btn.clicked.connect(self.load_demo_requested.emit)
        lay.addWidget(demo_btn)

        merge_btn = QPushButton("Merge Scans")
        merge_btn.setMinimumHeight(42)
        merge_btn.clicked.connect(lambda: self._on_tab_clicked("merge"))
        lay.addWidget(merge_btn)

        self.card_gain = _RibbonCard("GAIN", "-- dB")
        self.card_scan = _RibbonCard("SCAN POS", "0.0 mm")
        self.card_angle = _RibbonCard("ANGLE", "-- °")
        lay.addWidget(self.card_gain)
        lay.addWidget(self.card_scan)
        lay.addWidget(self.card_angle)

        # Layout & Group selector box
        lg_frame = QFrame()
        lg_frame.setStyleSheet(
            "QFrame { background-color: #172840; border: 1px solid #294366; border-radius: 5px; }"
        )
        lg_lay = QHBoxLayout(lg_frame)
        lg_lay.setContentsMargins(8, 4, 8, 4)
        lg_lay.setSpacing(8)

        l_col = QVBoxLayout()
        l_col.setSpacing(2)
        l_lbl = QLabel("LAYOUT")
        l_lbl.setStyleSheet("color: #8CA6C5; font-size: 10px; font-weight: 600; border: none;")
        self.layout_combo = QComboBox()
        self.layout_combo.addItems(["A-B-C-S", "A-C-S", "B-S-A", "C-Scan"])
        self.layout_combo.currentTextChanged.connect(self.layout_changed.emit)
        l_col.addWidget(l_lbl)
        l_col.addWidget(self.layout_combo)
        lg_lay.addLayout(l_col)

        g_col = QVBoxLayout()
        g_col.setSpacing(2)
        g_lbl = QLabel("GROUP")
        g_lbl.setStyleSheet("color: #8CA6C5; font-size: 10px; font-weight: 600; border: none;")
        self.group_combo = QComboBox()
        self.group_combo.setMinimumWidth(140)
        self.group_combo.currentIndexChanged.connect(self.group_changed.emit)
        g_col.addWidget(g_lbl)
        g_col.addWidget(self.group_combo)
        lg_lay.addLayout(g_col)

        lay.addWidget(lg_frame)

        reset_zoom_btn = QPushButton("Reset Zoom")
        reset_zoom_btn.setMinimumHeight(42)
        reset_zoom_btn.setToolTip("Đưa khung nhìn A-Scan, B-Scan, C-Scan và S-Scan về tỷ lệ hiển thị đầy đủ (100%)")
        reset_zoom_btn.clicked.connect(self.reset_zoom_requested.emit)
        lay.addWidget(reset_zoom_btn)

        lay.addStretch(1)
        return w

    def _build_gates_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        lbl = QLabel("GATE A (C-Scan Extraction):")
        lbl.setStyleSheet("color: #FF6B6B; font-weight: 700;")
        lay.addWidget(lbl)

        lay.addWidget(QLabel("Start (µs):"))
        self.gate_start_spin = QDoubleSpinBox()
        self.gate_start_spin.setRange(0.0, 500.0)
        self.gate_start_spin.setDecimals(2)
        self.gate_start_spin.setSingleStep(0.5)
        self.gate_start_spin.setValue(8.0)
        self.gate_start_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_start_spin)

        lay.addWidget(QLabel("Length (µs):"))
        self.gate_len_spin = QDoubleSpinBox()
        self.gate_len_spin.setRange(0.5, 500.0)
        self.gate_len_spin.setDecimals(2)
        self.gate_len_spin.setSingleStep(0.5)
        self.gate_len_spin.setValue(20.0)
        self.gate_len_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_len_spin)

        lay.addWidget(QLabel("Threshold (%):"))
        self.gate_thresh_spin = QDoubleSpinBox()
        self.gate_thresh_spin.setRange(1.0, 100.0)
        self.gate_thresh_spin.setDecimals(1)
        self.gate_thresh_spin.setSingleStep(2.0)
        self.gate_thresh_spin.setValue(20.0)
        self.gate_thresh_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_thresh_spin)

        lay.addWidget(QLabel("C-Scan Mode:"))
        self.cscan_mode_combo = QComboBox()
        self.cscan_mode_combo.addItem("Peak Amplitude (%)", "peak")
        self.cscan_mode_combo.addItem("Time of Flight (µs)", "tof")
        self.cscan_mode_combo.currentIndexChanged.connect(
            lambda idx: self.cscan_mode_changed.emit(self.cscan_mode_combo.itemData(idx))
        )
        lay.addWidget(self.cscan_mode_combo)
        lay.addStretch(1)
        return w

    def _build_display_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        lay.addWidget(QLabel("Palette:"))
        self.palette_combo = QComboBox()
        self.palette_combo.addItems(list(PALETTE_REGISTRY.keys()))
        self.palette_combo.currentTextChanged.connect(self.palette_changed.emit)
        lay.addWidget(self.palette_combo)

        self.merged_bscan_btn = QPushButton("Merged B-Scan: ON")
        self.merged_bscan_btn.setCheckable(True)
        self.merged_bscan_btn.setChecked(True)
        self.merged_bscan_btn.toggled.connect(self._on_merged_bscan_toggled)
        lay.addWidget(self.merged_bscan_btn)

        self.weld_overlay_btn = QPushButton("Weld Bevel Overlay: ON")
        self.weld_overlay_btn.setCheckable(True)
        self.weld_overlay_btn.setChecked(True)
        self.weld_overlay_btn.toggled.connect(self._on_weld_overlay_toggled)
        lay.addWidget(self.weld_overlay_btn)

        reset_btn2 = QPushButton("Reset Zoom (A/B/C/S)")
        reset_btn2.clicked.connect(self.reset_zoom_requested.emit)
        lay.addWidget(reset_btn2)

        lay.addStretch(1)
        return w

    def _build_merge_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        info = QLabel(
            "Weld File Merge Workspace — Gộp nhiều file quét 2 phía (Skew 90°/270°) hoặc nối tiếp (Scan Offset, Đảo chiều) "
            "và xuất chuẩn mở NDE Open File Format v4.4.0."
        )
        info.setStyleSheet("color: #A8C9ED; font-weight: 600;")
        lay.addWidget(info)

        back_btn = QPushButton("← Quay về Phân tích A-B-C-S")
        back_btn.clicked.connect(lambda: self._on_tab_clicked("opennde"))
        lay.addWidget(back_btn)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------
    # Handlers & Public Updaters
    # ------------------------------------------------------------------

    def _on_tab_clicked(self, key: str) -> None:
        self._set_active_tab(key)
        idx_map = {"opennde": 0, "gates": 1, "display": 2, "merge": 3}
        self.ribbon_stack.setCurrentIndex(idx_map.get(key, 0))
        self.mode_changed.emit("merge" if key == "merge" else "analysis")

    def switch_to_analysis_tab(self) -> None:
        self._on_tab_clicked("opennde")

    def switch_to_merge_tab(self) -> None:
        self._on_tab_clicked("merge")

    def _set_active_tab(self, active_key: str) -> None:
        for k, btn in self._nav_buttons.items():
            btn.setProperty("active", "true" if k == active_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _emit_gate_a(self) -> None:
        if not self._suppress_gate_signals:
            self.gate_a_changed.emit(
                self.gate_start_spin.value(),
                self.gate_len_spin.value(),
                self.gate_thresh_spin.value(),
            )

    def _on_merged_bscan_toggled(self, checked: bool) -> None:
        self.merged_bscan_btn.setText(f"Merged B-Scan: {'ON' if checked else 'OFF'}")
        self.merged_bscan_toggled.emit(checked)

    def _on_weld_overlay_toggled(self, checked: bool) -> None:
        self.weld_overlay_btn.setText(f"Weld Bevel Overlay: {'ON' if checked else 'OFF'}")
        self.weld_overlay_toggled.emit(checked)

    def set_groups(self, group_names: list[str]) -> None:
        self.group_combo.blockSignals(True)
        self.group_combo.clear()
        self.group_combo.addItems(group_names)
        self.group_combo.blockSignals(False)

    def set_gate_a_values(self, start_us: float, length_us: float, threshold_pct: float) -> None:
        self._suppress_gate_signals = True
        self.gate_start_spin.setValue(start_us)
        self.gate_len_spin.setValue(length_us)
        self.gate_thresh_spin.setValue(threshold_pct)
        self._suppress_gate_signals = False

    def set_validation_badge(self, version: str, is_valid_44: bool, has_private: bool) -> None:
        priv_txt = " | /Private" if has_private else ""
        if is_valid_44:
            self.badge_label.setText(f"NDE {version} Valid{priv_txt}")
            self.badge_label.setStyleSheet(
                "background-color: #137333; color: #E8F8EE; border: 1px solid #27A854; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;"
            )
        else:
            self.badge_label.setText(f"NDE {version} (Upgradeable → 4.4.0){priv_txt}")
            self.badge_label.setStyleSheet(
                "background-color: #7A4B00; color: #FFF4DF; border: 1px solid #F5A623; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;"
            )

    def update_quick_cards(self, gain_db: float | None, scan_mm: float, angle_deg: float) -> None:
        self.card_gain.set_value(f"{gain_db:.1f} dB" if gain_db is not None else "-- dB")
        self.card_scan.set_value(f"{scan_mm:.1f} mm")
        self.card_angle.set_value(f"{angle_deg:.1f}°")
