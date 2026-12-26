"""OmniPC-inspired Top Navigation Bar and Context Ribbon Toolbar with Video Smooth & VI/EN Language Switcher."""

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

from opennde_studio.dsp.colormaps import (
    DEFAULT_PALETTE_NAME,
    is_custom_palette,
    list_palette_names,
)
from opennde_studio.dsp.interpolation import (
    SMOOTH_MODEL_BSPLINE,
    SMOOTH_MODEL_CATMULL_ROM,
    normalize_smooth_model,
)
from opennde_studio.i18n import get_language, i18n, set_language, tr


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

    def set_title(self, text: str) -> None:
        self._title.setText(text)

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
    load_pal_requested = Signal()
    remove_pal_requested = Signal(str)
    merged_bscan_toggled = Signal(bool)
    corrected_cscan_toggled = Signal(bool)
    weld_overlay_toggled = Signal(bool)
    video_smooth_toggled = Signal(bool)
    smooth_model_changed = Signal(str)  # "catmull_rom_clamped" | "bspline_sigg_hadwiger"
    cscan_mode_changed = Signal(str)  # "peak" | "tof"
    inspector_toggled = Signal(bool)
    settings_requested = Signal()
    about_requested = Signal()
    reset_zoom_requested = Signal()
    gate_a_changed = Signal(float, float, float)  # start_us, length_us, threshold_pct

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._nav_buttons: dict[str, QPushButton] = {}
        self._suppress_gate_signals = False
        self._badge_state: tuple[str, bool, bool] | None = None
        self._build_ui()
        i18n.language_changed.connect(self.retranslate_ui)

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
            ("opennde", tr("tab.opennde")),
            ("gates", tr("tab.gates")),
            ("display", tr("tab.display")),
            ("merge", tr("tab.merge")),
        ]
        for key, label in tabs:
            btn = QPushButton(label)
            btn.setProperty("class", "NavTab")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._on_tab_clicked(k))
            nav_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        nav_lay.addStretch(1)

        # Bilingual VI / EN selector right on the top bar
        self.lang_combo = QComboBox()
        self.lang_combo.setObjectName("LanguageCombo")
        self.lang_combo.setMinimumWidth(92)
        self.lang_combo.addItem("Tiếng Việt", "vi")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.setCurrentIndex(0 if get_language() == "vi" else 1)
        self.lang_combo.setToolTip(tr("tooltip.language"))
        self.lang_combo.currentIndexChanged.connect(self._on_lang_combo_changed)
        nav_lay.addWidget(self.lang_combo)

        self.inspector_btn = QPushButton(tr("btn.inspector"))
        self.inspector_btn.setCheckable(True)
        self.inspector_btn.setChecked(True)
        self.inspector_btn.toggled.connect(self.inspector_toggled.emit)
        nav_lay.addWidget(self.inspector_btn)

        self.settings_btn = QPushButton(tr("btn.settings"))
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.setToolTip(tr("tooltip.settings"))
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        nav_lay.addWidget(self.settings_btn)

        self.about_btn = QPushButton(tr("btn.about"))
        self.about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.about_btn.setToolTip(tr("tooltip.about"))
        self.about_btn.clicked.connect(self.about_requested.emit)
        nav_lay.addWidget(self.about_btn)

        self.badge_label = QLabel(tr("badge.no_file"))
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

        self.open_btn = QPushButton(tr("btn.open_nde"))
        self.open_btn.setObjectName("PrimaryAction")
        self.open_btn.setMinimumHeight(42)
        self.open_btn.clicked.connect(self.open_file_requested.emit)
        lay.addWidget(self.open_btn)

        self.demo_btn = QPushButton(tr("btn.load_demo"))
        self.demo_btn.setMinimumHeight(42)
        self.demo_btn.clicked.connect(self.load_demo_requested.emit)
        lay.addWidget(self.demo_btn)

        self.merge_btn = QPushButton(tr("btn.merge_scans"))
        self.merge_btn.setMinimumHeight(42)
        self.merge_btn.clicked.connect(lambda: self._on_tab_clicked("merge"))
        lay.addWidget(self.merge_btn)

        self.card_gain = _RibbonCard(tr("card.gain"), "-- dB")
        self.card_scan = _RibbonCard(tr("card.scan_pos"), "0.0 mm")
        self.card_angle = _RibbonCard(tr("card.angle"), "-- °")
        lay.addWidget(self.card_gain)
        lay.addWidget(self.card_scan)
        lay.addWidget(self.card_angle)

        lg_frame = QFrame()
        lg_frame.setStyleSheet(
            "QFrame { background-color: #172840; border: 1px solid #294366; border-radius: 5px; }"
        )
        lg_lay = QHBoxLayout(lg_frame)
        lg_lay.setContentsMargins(8, 4, 8, 4)
        lg_lay.setSpacing(8)

        l_col = QVBoxLayout()
        l_col.setSpacing(2)
        self.layout_lbl = QLabel(tr("lbl.layout"))
        self.layout_lbl.setStyleSheet("color: #8CA6C5; font-size: 10px; font-weight: 600; border: none;")
        self.layout_combo = QComboBox()
        self.layout_combo.addItems(["A-B-C-S", "A-C-S", "B-S-A", "C-Scan"])
        self.layout_combo.currentTextChanged.connect(self.layout_changed.emit)
        l_col.addWidget(self.layout_lbl)
        l_col.addWidget(self.layout_combo)
        lg_lay.addLayout(l_col)

        g_col = QVBoxLayout()
        g_col.setSpacing(2)
        self.group_lbl = QLabel(tr("lbl.group"))
        self.group_lbl.setStyleSheet("color: #8CA6C5; font-size: 10px; font-weight: 600; border: none;")
        self.group_combo = QComboBox()
        self.group_combo.setMinimumWidth(140)
        self.group_combo.currentIndexChanged.connect(self.group_changed.emit)
        g_col.addWidget(self.group_lbl)
        g_col.addWidget(self.group_combo)
        lg_lay.addLayout(g_col)

        lay.addWidget(lg_frame)

        self.reset_zoom_btn = QPushButton(tr("btn.reset_zoom"))
        self.reset_zoom_btn.setMinimumHeight(42)
        self.reset_zoom_btn.setToolTip(tr("tooltip.reset_zoom"))
        self.reset_zoom_btn.clicked.connect(self.reset_zoom_requested.emit)
        lay.addWidget(self.reset_zoom_btn)

        lay.addStretch(1)
        return w

    def _build_gates_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.gate_a_lbl = QLabel(tr("lbl.gate_a_extract"))
        self.gate_a_lbl.setStyleSheet("color: #FF6B6B; font-weight: 700;")
        lay.addWidget(self.gate_a_lbl)

        self.gate_start_lbl = QLabel(tr("lbl.start_us"))
        lay.addWidget(self.gate_start_lbl)
        self.gate_start_spin = QDoubleSpinBox()
        self.gate_start_spin.setRange(0.0, 500.0)
        self.gate_start_spin.setDecimals(2)
        self.gate_start_spin.setSingleStep(0.5)
        self.gate_start_spin.setValue(8.0)
        self.gate_start_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_start_spin)

        self.gate_len_lbl = QLabel(tr("lbl.length_us"))
        lay.addWidget(self.gate_len_lbl)
        self.gate_len_spin = QDoubleSpinBox()
        self.gate_len_spin.setRange(0.5, 500.0)
        self.gate_len_spin.setDecimals(2)
        self.gate_len_spin.setSingleStep(0.5)
        self.gate_len_spin.setValue(20.0)
        self.gate_len_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_len_spin)

        self.gate_thresh_lbl = QLabel(tr("lbl.threshold_pct"))
        lay.addWidget(self.gate_thresh_lbl)
        self.gate_thresh_spin = QDoubleSpinBox()
        self.gate_thresh_spin.setRange(1.0, 100.0)
        self.gate_thresh_spin.setDecimals(1)
        self.gate_thresh_spin.setSingleStep(2.0)
        self.gate_thresh_spin.setValue(20.0)
        self.gate_thresh_spin.valueChanged.connect(self._emit_gate_a)
        lay.addWidget(self.gate_thresh_spin)

        self.cscan_mode_lbl = QLabel(tr("lbl.cscan_mode"))
        lay.addWidget(self.cscan_mode_lbl)
        self.cscan_mode_combo = QComboBox()
        self.cscan_mode_combo.addItem(tr("cscan_mode.peak"), "peak")
        self.cscan_mode_combo.addItem(tr("cscan_mode.tof"), "tof")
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

        self.palette_lbl = QLabel(tr("lbl.palette"))
        lay.addWidget(self.palette_lbl)
        self.palette_combo = QComboBox()
        self.palette_combo.setMinimumWidth(148)
        self.palette_combo.addItems(list_palette_names())
        self.palette_combo.setCurrentText(DEFAULT_PALETTE_NAME)
        self.palette_combo.currentTextChanged.connect(self._on_palette_combo_changed)
        lay.addWidget(self.palette_combo)

        self.load_pal_btn = QPushButton(tr("btn.load_pal"))
        self.load_pal_btn.setToolTip(tr("tooltip.load_pal"))
        self.load_pal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.load_pal_btn.clicked.connect(self.load_pal_requested.emit)
        lay.addWidget(self.load_pal_btn)

        self.remove_pal_btn = QPushButton(tr("btn.remove_pal"))
        self.remove_pal_btn.setFixedWidth(26)
        self.remove_pal_btn.setToolTip(tr("tooltip.remove_pal"))
        self.remove_pal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_pal_btn.setVisible(False)
        self.remove_pal_btn.clicked.connect(
            lambda: self.remove_pal_requested.emit(self.palette_combo.currentText())
        )
        lay.addWidget(self.remove_pal_btn)

        self.video_smooth_btn = QPushButton(tr("btn.video_smooth_on"))
        self.video_smooth_btn.setCheckable(True)
        self.video_smooth_btn.setChecked(True)
        self.video_smooth_btn.setToolTip(tr("tooltip.video_smooth"))
        self.video_smooth_btn.toggled.connect(self._on_video_smooth_toggled)
        lay.addWidget(self.video_smooth_btn)

        self.smooth_model_lbl = QLabel(tr("lbl.smooth_model"))
        lay.addWidget(self.smooth_model_lbl)
        self.smooth_model_combo = QComboBox()
        self.smooth_model_combo.addItem(tr("smooth_model.catmull_rom"), SMOOTH_MODEL_CATMULL_ROM)
        self.smooth_model_combo.addItem(tr("smooth_model.bspline"), SMOOTH_MODEL_BSPLINE)
        self.smooth_model_combo.setToolTip(tr("tooltip.smooth_model"))
        self.smooth_model_combo.currentIndexChanged.connect(self._on_smooth_model_combo_changed)
        lay.addWidget(self.smooth_model_combo)

        self.merged_bscan_btn = QPushButton(tr("btn.merged_bscan_on"))
        self.merged_bscan_btn.setCheckable(True)
        self.merged_bscan_btn.setChecked(True)
        self.merged_bscan_btn.toggled.connect(self._on_merged_bscan_toggled)
        lay.addWidget(self.merged_bscan_btn)

        self.corrected_cscan_btn = QPushButton(tr("btn.corrected_cscan_off"))
        self.corrected_cscan_btn.setCheckable(True)
        self.corrected_cscan_btn.setChecked(False)
        self.corrected_cscan_btn.setToolTip(tr("tooltip.corrected_cscan"))
        self.corrected_cscan_btn.toggled.connect(self._on_corrected_cscan_toggled)
        lay.addWidget(self.corrected_cscan_btn)

        self.weld_overlay_btn = QPushButton(tr("btn.weld_overlay_on"))
        self.weld_overlay_btn.setCheckable(True)
        self.weld_overlay_btn.setChecked(True)
        self.weld_overlay_btn.toggled.connect(self._on_weld_overlay_toggled)
        lay.addWidget(self.weld_overlay_btn)

        self.reset_zoom_btn2 = QPushButton(tr("btn.reset_zoom_all"))
        self.reset_zoom_btn2.clicked.connect(self.reset_zoom_requested.emit)
        lay.addWidget(self.reset_zoom_btn2)

        lay.addStretch(1)
        return w

    def _build_merge_ribbon(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.merge_info_lbl = QLabel(tr("lbl.merge_banner"))
        self.merge_info_lbl.setStyleSheet("color: #A8C9ED; font-weight: 600;")
        lay.addWidget(self.merge_info_lbl)

        self.back_analysis_btn = QPushButton(tr("btn.back_analysis"))
        self.back_analysis_btn.clicked.connect(lambda: self._on_tab_clicked("opennde"))
        lay.addWidget(self.back_analysis_btn)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------
    # Bilingual Retranslation
    # ------------------------------------------------------------------

    def _on_lang_combo_changed(self, idx: int) -> None:
        code = self.lang_combo.itemData(idx)
        if code:
            set_language(str(code))

    def retranslate_ui(self, lang: str = "") -> None:
        target = lang or get_language()
        self.lang_combo.blockSignals(True)
        self.lang_combo.setCurrentIndex(0 if target == "vi" else 1)
        self.lang_combo.blockSignals(False)
        self.lang_combo.setToolTip(tr("tooltip.language"))

        for key in ("opennde", "gates", "display", "merge"):
            self._nav_buttons[key].setText(tr(f"tab.{key}"))

        self.inspector_btn.setText(tr("btn.inspector"))
        self.settings_btn.setText(tr("btn.settings"))
        self.settings_btn.setToolTip(tr("tooltip.settings"))
        self.about_btn.setText(tr("btn.about"))
        self.about_btn.setToolTip(tr("tooltip.about"))

        if self._badge_state is None:
            self.badge_label.setText(tr("badge.no_file"))
        else:
            self.set_validation_badge(*self._badge_state)

        self.open_btn.setText(tr("btn.open_nde"))
        self.demo_btn.setText(tr("btn.load_demo"))
        self.merge_btn.setText(tr("btn.merge_scans"))
        self.card_gain.set_title(tr("card.gain"))
        self.card_scan.set_title(tr("card.scan_pos"))
        self.card_angle.set_title(tr("card.angle"))
        self.layout_lbl.setText(tr("lbl.layout"))
        self.group_lbl.setText(tr("lbl.group"))
        self.reset_zoom_btn.setText(tr("btn.reset_zoom"))
        self.reset_zoom_btn.setToolTip(tr("tooltip.reset_zoom"))

        self.gate_a_lbl.setText(tr("lbl.gate_a_extract"))
        self.gate_start_lbl.setText(tr("lbl.start_us"))
        self.gate_len_lbl.setText(tr("lbl.length_us"))
        self.gate_thresh_lbl.setText(tr("lbl.threshold_pct"))
        self.cscan_mode_lbl.setText(tr("lbl.cscan_mode"))
        self.cscan_mode_combo.setItemText(0, tr("cscan_mode.peak"))
        self.cscan_mode_combo.setItemText(1, tr("cscan_mode.tof"))

        self.palette_lbl.setText(tr("lbl.palette"))
        self.load_pal_btn.setText(tr("btn.load_pal"))
        self.load_pal_btn.setToolTip(tr("tooltip.load_pal"))
        self.remove_pal_btn.setText(tr("btn.remove_pal"))
        self.remove_pal_btn.setToolTip(tr("tooltip.remove_pal"))
        self.video_smooth_btn.setText(
            tr("btn.video_smooth_on") if self.video_smooth_btn.isChecked() else tr("btn.video_smooth_off")
        )
        self.video_smooth_btn.setToolTip(tr("tooltip.video_smooth"))
        self.smooth_model_lbl.setText(tr("lbl.smooth_model"))
        self.smooth_model_combo.setItemText(0, tr("smooth_model.catmull_rom"))
        self.smooth_model_combo.setItemText(1, tr("smooth_model.bspline"))
        self.smooth_model_combo.setToolTip(tr("tooltip.smooth_model"))
        self.merged_bscan_btn.setText(
            tr("btn.merged_bscan_on") if self.merged_bscan_btn.isChecked() else tr("btn.merged_bscan_off")
        )
        self.corrected_cscan_btn.setText(
            tr("btn.corrected_cscan_on") if self.corrected_cscan_btn.isChecked() else tr("btn.corrected_cscan_off")
        )
        self.corrected_cscan_btn.setToolTip(tr("tooltip.corrected_cscan"))
        self.weld_overlay_btn.setText(
            tr("btn.weld_overlay_on") if self.weld_overlay_btn.isChecked() else tr("btn.weld_overlay_off")
        )
        self.reset_zoom_btn2.setText(tr("btn.reset_zoom_all"))

        self.merge_info_lbl.setText(tr("lbl.merge_banner"))
        self.back_analysis_btn.setText(tr("btn.back_analysis"))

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

    def _on_palette_combo_changed(self, palette_name: str) -> None:
        self.remove_pal_btn.setVisible(is_custom_palette(palette_name))
        if palette_name:
            self.palette_changed.emit(palette_name)

    def refresh_palette_list(self, selected_name: str | None = None) -> None:
        target = selected_name or self.palette_combo.currentText() or DEFAULT_PALETTE_NAME
        names = list_palette_names()
        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        self.palette_combo.addItems(names)
        if target in names:
            self.palette_combo.setCurrentText(target)
        elif DEFAULT_PALETTE_NAME in names:
            self.palette_combo.setCurrentText(DEFAULT_PALETTE_NAME)
        self.palette_combo.blockSignals(False)
        self.remove_pal_btn.setVisible(is_custom_palette(self.palette_combo.currentText()))

    def _on_video_smooth_toggled(self, checked: bool) -> None:
        self.video_smooth_btn.setText(tr("btn.video_smooth_on") if checked else tr("btn.video_smooth_off"))
        self.video_smooth_toggled.emit(checked)

    def _on_smooth_model_combo_changed(self, idx: int) -> None:
        model = self.smooth_model_combo.itemData(idx)
        if model:
            self.smooth_model_changed.emit(str(model))

    def set_video_smooth_state(self, enabled: bool) -> None:
        state = bool(enabled)
        self.video_smooth_btn.blockSignals(True)
        self.video_smooth_btn.setChecked(state)
        self.video_smooth_btn.setText(tr("btn.video_smooth_on") if state else tr("btn.video_smooth_off"))
        self.video_smooth_btn.blockSignals(False)

    def set_smooth_model(self, model: str) -> None:
        norm = normalize_smooth_model(model)
        idx = self.smooth_model_combo.findData(norm)
        if idx >= 0:
            self.smooth_model_combo.blockSignals(True)
            self.smooth_model_combo.setCurrentIndex(idx)
            self.smooth_model_combo.blockSignals(False)

    def _on_merged_bscan_toggled(self, checked: bool) -> None:
        self.merged_bscan_btn.setText(tr("btn.merged_bscan_on") if checked else tr("btn.merged_bscan_off"))
        self.merged_bscan_toggled.emit(checked)

    def _on_corrected_cscan_toggled(self, checked: bool) -> None:
        self.corrected_cscan_btn.setText(
            tr("btn.corrected_cscan_on") if checked else tr("btn.corrected_cscan_off")
        )
        self.corrected_cscan_toggled.emit(checked)

    def _on_weld_overlay_toggled(self, checked: bool) -> None:
        self.weld_overlay_btn.setText(tr("btn.weld_overlay_on") if checked else tr("btn.weld_overlay_off"))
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
        self._badge_state = (version, is_valid_44, has_private)
        priv_txt = " | /Private" if has_private else ""
        if is_valid_44:
            self.badge_label.setText(tr("badge.valid", ver=version, priv=priv_txt))
            self.badge_label.setStyleSheet(
                "background-color: #137333; color: #E8F8EE; border: 1px solid #27A854; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;"
            )
        else:
            self.badge_label.setText(tr("badge.upgradeable", ver=version, priv=priv_txt))
            self.badge_label.setStyleSheet(
                "background-color: #7A4B00; color: #FFF4DF; border: 1px solid #F5A623; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;"
            )

    def update_quick_cards(self, gain_db: float | None, scan_mm: float, angle_deg: float) -> None:
        self.card_gain.set_value(f"{gain_db:.1f} dB" if gain_db is not None else "-- dB")
        self.card_scan.set_value(f"{scan_mm:.1f} mm")
        self.card_angle.set_value(f"{angle_deg:.1f}°")
