"""OpenNDE Studio MainWindow combining Evident OmniPC-inspired Ribbon, Inspector, 4-Pane Views & Merge Workspace."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from opennde_studio import __app_name__, __company__, __nde_target_version__, __version__
from opennde_studio.dsp.colormaps import (
    DEFAULT_PALETTE_NAME,
    get_custom_palette_paths,
    list_palette_names,
    register_custom_pal_file,
    unregister_custom_palette,
)
from opennde_studio.dsp.interpolation import DEFAULT_SMOOTH_MODEL, normalize_smooth_model
from opennde_studio.dsp.scaling import OmniPcReadout
from opennde_studio.i18n import i18n, tr
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.io.sample_generator import generate_multipass_weld_demo
from opennde_studio.ui.about_dialog import AboutDialog
from opennde_studio.ui.inspector_dock import SetupInspectorWidget
from opennde_studio.ui.merge.merge_workspace import MergeWorkspace
from opennde_studio.ui.readout_strip import OmniPcReadoutStrip
from opennde_studio.ui.ribbon_bar import OmniPcRibbon
from opennde_studio.ui.settings_dialog import SettingsDialog
from opennde_studio.ui.views.analysis_workspace import AnalysisWorkspace


class OpenNdeMainWindow(QMainWindow):
    """Top-level desktop window for OpenNDE Studio by VISCO (Windows 10/11)."""

    def __init__(self, initial_file: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle(
            f"{__app_name__} v{__version__} by {__company__} — NDE Open File Format v{__nde_target_version__}"
        )
        self.resize(1460, 860)

        self._active_reader: NdeFileReader | None = None
        self._demo_dir: tempfile.TemporaryDirectory[str] | None = None
        self._video_smooth_enabled: bool = True
        self._smooth_model: str = DEFAULT_SMOOTH_MODEL
        self._palette_name: str = DEFAULT_PALETTE_NAME

        self._build_ui()
        self._wire_signals()
        self._load_persisted_display_settings()

        if initial_file is not None and initial_file.is_file():
            self.open_nde_file(initial_file)
        else:
            self.statusBar().showMessage(tr("status.ready"))

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top OmniPC Tab Strip & Ribbon
        self.ribbon = OmniPcRibbon()
        root.addWidget(self.ribbon)

        # Center Stack: 0 = Analysis Mode, 1 = Weld File Merge Workspace
        self.mode_stack = QStackedWidget()

        # Page 0: Analysis Workspace (Left Inspector + Center 4-Pane + Right Readout Strip)
        analysis_page = QWidget()
        a_lay = QHBoxLayout(analysis_page)
        a_lay.setContentsMargins(0, 0, 0, 0)
        a_lay.setSpacing(0)

        self.inspector = SetupInspectorWidget()
        self.analysis_workspace = AnalysisWorkspace()
        self.readout_strip = OmniPcReadoutStrip()

        self.body_split = QSplitter(Qt.Orientation.Horizontal)
        self.body_split.addWidget(self.inspector)
        self.body_split.addWidget(self.analysis_workspace)
        self.body_split.setSizes([315, 1000])

        a_lay.addWidget(self.body_split, stretch=1)
        a_lay.addWidget(self.readout_strip)
        self.mode_stack.addWidget(analysis_page)

        # Page 1: Multi-Pass Weld Merge Workspace
        self.merge_workspace = MergeWorkspace()
        self.mode_stack.addWidget(self.merge_workspace)

        root.addWidget(self.mode_stack, stretch=1)
        self.setCentralWidget(central)

    def _wire_signals(self) -> None:
        self.ribbon.open_file_requested.connect(self._on_open_file_dialog)
        self.ribbon.load_demo_requested.connect(self.load_demo_weld)
        self.ribbon.mode_changed.connect(self._on_mode_changed)
        self.ribbon.layout_changed.connect(self.analysis_workspace.set_layout_preset)
        self.ribbon.group_changed.connect(self._on_group_changed)
        self.ribbon.palette_changed.connect(self._on_palette_changed)
        self.ribbon.load_pal_requested.connect(self._on_load_custom_pal_dialog)
        self.ribbon.remove_pal_requested.connect(self._on_remove_custom_pal)
        self.ribbon.video_smooth_toggled.connect(self._on_video_smooth_toggled)
        self.ribbon.smooth_model_changed.connect(self._on_smooth_model_changed)
        self.ribbon.merged_bscan_toggled.connect(self.analysis_workspace.set_merged_bscan)
        self.ribbon.corrected_cscan_toggled.connect(self.analysis_workspace.set_corrected_cscan)
        self.ribbon.weld_overlay_toggled.connect(self.analysis_workspace.set_weld_overlay_visible)
        self.ribbon.cscan_mode_changed.connect(self.analysis_workspace.set_cscan_mode)
        self.ribbon.inspector_toggled.connect(self.inspector.setVisible)
        self.ribbon.settings_requested.connect(self.show_settings_dialog)
        self.ribbon.about_requested.connect(self.show_about_dialog)
        self.ribbon.reset_zoom_requested.connect(self.analysis_workspace.reset_all_zoom)
        self.ribbon.gate_a_changed.connect(self.analysis_workspace.set_gate_a)

        self.analysis_workspace.readout_updated.connect(self._on_readout_updated)
        self.analysis_workspace.status_message.connect(self.statusBar().showMessage)

        self.merge_workspace.status_message.connect(self.statusBar().showMessage)
        self.merge_workspace.open_merged_file_requested.connect(self._open_merged_in_analysis)
        i18n.language_changed.connect(self._on_language_changed)

    def _load_persisted_display_settings(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        qs = QSettings("VISCO", "OpenNDE Studio")
        raw_enabled = qs.value("display/video_smooth_enabled", True)
        if isinstance(raw_enabled, str):
            enabled = raw_enabled.lower() not in ("false", "0", "no")
        else:
            enabled = bool(raw_enabled)
        model = normalize_smooth_model(str(qs.value("display/smooth_model", DEFAULT_SMOOTH_MODEL)))
        self._apply_smooth_settings(enabled, model, persist=False)

        saved_pal_paths = qs.value("display/custom_palettes", [])
        if isinstance(saved_pal_paths, str):
            saved_pal_paths = [saved_pal_paths] if saved_pal_paths else []
        for p_str in saved_pal_paths or []:
            p_path = Path(str(p_str))
            if p_path.is_file():
                try:
                    register_custom_pal_file(p_path)
                except Exception:
                    continue

        saved_palette = str(qs.value("display/palette_name", DEFAULT_PALETTE_NAME))
        if saved_palette not in list_palette_names():
            saved_palette = DEFAULT_PALETTE_NAME
        self._palette_name = saved_palette
        self.ribbon.refresh_palette_list(selected_name=self._palette_name)
        self._apply_palette(self._palette_name, persist=False)

    def _save_persisted_display_settings(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        qs = QSettings("VISCO", "OpenNDE Studio")
        qs.setValue("display/video_smooth_enabled", self._video_smooth_enabled)
        qs.setValue("display/smooth_model", self._smooth_model)
        qs.setValue("display/palette_name", self._palette_name)
        qs.setValue("display/custom_palettes", get_custom_palette_paths())

    def _apply_smooth_settings(
        self, enabled: bool, model: str, *, persist: bool = True
    ) -> None:
        self._video_smooth_enabled = bool(enabled)
        self._smooth_model = normalize_smooth_model(model)
        self.ribbon.set_video_smooth_state(self._video_smooth_enabled)
        self.ribbon.set_smooth_model(self._smooth_model)
        self.analysis_workspace.set_smooth_model(self._smooth_model)
        self.merge_workspace.preview_sscan.set_smooth_model(self._smooth_model)
        self.analysis_workspace.set_video_smooth(self._video_smooth_enabled)
        self.merge_workspace.preview_sscan.set_video_smooth(self._video_smooth_enabled)
        if persist:
            self._save_persisted_display_settings()

    def _apply_palette(self, palette_name: str, *, persist: bool = True) -> None:
        self._palette_name = palette_name
        self.analysis_workspace.set_palette(palette_name)
        self.merge_workspace.set_palette(palette_name)
        self.readout_strip.set_palette(palette_name)
        if persist:
            self._save_persisted_display_settings()

    def load_custom_pal_file(self, path: str | Path) -> str:
        """Import a custom .pal file, add it to the palette selector, and activate it immediately."""
        pal_path = Path(path)
        pal_name = register_custom_pal_file(pal_path)
        self.ribbon.refresh_palette_list(selected_name=pal_name)
        self._apply_palette(pal_name, persist=True)
        self.statusBar().showMessage(tr("status.pal_loaded", name=pal_name, file=pal_path.name))
        return pal_name

    def _on_load_custom_pal_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg.pal_title"),
            "",
            "Palette Files (*.pal);;All Files (*)",
        )
        if not path_str:
            return
        pal_path = Path(path_str)
        try:
            self.load_custom_pal_file(pal_path)
        except Exception as exc:
            QMessageBox.critical(
                self,
                tr("dlg.pal_err_title"),
                tr("dlg.pal_err_msg", name=pal_path.name, err=exc),
            )

    def _on_remove_custom_pal(self, palette_name: str) -> None:
        if unregister_custom_palette(palette_name):
            self.ribbon.refresh_palette_list(selected_name=DEFAULT_PALETTE_NAME)
            self._apply_palette(DEFAULT_PALETTE_NAME, persist=True)
            self.statusBar().showMessage(tr("status.pal_removed", name=palette_name))

    def _on_language_changed(self, _lang: str) -> None:
        if self._active_reader is None:
            self.statusBar().showMessage(tr("status.ready"))

    def show_settings_dialog(self) -> None:
        dlg = SettingsDialog(
            video_smooth_enabled=self._video_smooth_enabled,
            smooth_model=self._smooth_model,
            parent=self,
        )
        if dlg.exec():
            self._apply_smooth_settings(
                dlg.selected_video_smooth(),
                dlg.selected_smooth_model(),
                persist=True,
            )

    def show_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def open_nde_file(self, path: str | Path) -> None:
        file_path = Path(path)
        try:
            new_reader = NdeFileReader(file_path)
            doc = new_reader.open()
        except Exception as exc:
            QMessageBox.critical(
                self,
                tr("dlg.open_err_title"),
                tr("dlg.open_err_msg", name=file_path.name, err=exc),
            )
            return

        if self._active_reader is not None:
            self._active_reader.close()
        self._active_reader = new_reader

        self.setWindowTitle(f"{__app_name__} by {__company__} — [{doc.file_path.name}]")
        self.ribbon.set_validation_badge(
            doc.detected_version, doc.validation.is_valid_44, doc.has_private_group
        )
        dual_groups = self.analysis_workspace.find_dual_sided_paut_groups(doc)
        self._has_dual_combined_entry = len(dual_groups) >= 2
        group_labels: list[str] = []
        if self._has_dual_combined_entry:
            skews_lbl = " + ".join(
                f"{g.primary_ascan_dataset.beam_dimension.beams[0].skew_angle:.0f}°"
                for g in dual_groups
                if g.primary_ascan_dataset and g.primary_ascan_dataset.beam_dimension
            )
            group_labels.append(f"DUAL-SIDED ({skews_lbl})")
        group_labels.extend(f"GR-{g.group_id + 1}: {g.name}" for g in doc.groups)
        self.ribbon.set_groups(group_labels)
        self.inspector.load_document(doc)

        self.ribbon.switch_to_analysis_tab()
        g_start_us, g_len_us, g_thr = self.analysis_workspace.load_reader(
            new_reader,
            group_index=0,
            dual_sided_combined=self._has_dual_combined_entry,
        )
        self.ribbon.set_gate_a_values(g_start_us, g_len_us, g_thr)

    def load_demo_weld(self) -> None:
        if self._demo_dir is None:
            self._demo_dir = tempfile.TemporaryDirectory(prefix="opennde_studio_demo_")
        paths = generate_multipass_weld_demo(self._demo_dir.name)
        self.open_nde_file(paths["master"])

    def _on_open_file_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg.open_title"),
            "",
            "NDE Open File Format (*.nde *.h5);;All Files (*)",
        )
        if path_str:
            self.open_nde_file(Path(path_str))

    def _on_mode_changed(self, mode: str) -> None:
        self.mode_stack.setCurrentIndex(1 if mode == "merge" else 0)

    def _on_group_changed(self, idx: int) -> None:
        if idx < 0 or self._active_reader is None:
            return
        if getattr(self, "_has_dual_combined_entry", False):
            if idx == 0:
                g_start_us, g_len_us, g_thr = self.analysis_workspace.select_dual_sided_combined()
            else:
                g_start_us, g_len_us, g_thr = self.analysis_workspace.select_group(idx - 1)
        else:
            g_start_us, g_len_us, g_thr = self.analysis_workspace.select_group(idx)
        self.ribbon.set_gate_a_values(g_start_us, g_len_us, g_thr)

    def _on_palette_changed(self, palette_name: str) -> None:
        if palette_name:
            self._apply_palette(palette_name, persist=True)

    def _on_video_smooth_toggled(self, enabled: bool) -> None:
        self._video_smooth_enabled = bool(enabled)
        self.analysis_workspace.set_video_smooth(self._video_smooth_enabled)
        self.merge_workspace.preview_sscan.set_video_smooth(self._video_smooth_enabled)
        self._save_persisted_display_settings()

    def _on_smooth_model_changed(self, model: str) -> None:
        self._smooth_model = normalize_smooth_model(model)
        self.analysis_workspace.set_smooth_model(self._smooth_model)
        self.merge_workspace.preview_sscan.set_smooth_model(self._smooth_model)
        self._save_persisted_display_settings()

    def _on_readout_updated(self, ro: OmniPcReadout, gain_db: float | None) -> None:
        self.readout_strip.update_readout(ro)
        self.ribbon.update_quick_cards(gain_db, ro.scan_mm, ro.angle_deg)

    def _open_merged_in_analysis(self, path_str: str) -> None:
        self.open_nde_file(Path(path_str))

    def closeEvent(self, event) -> None:
        if self._active_reader is not None:
            self._active_reader.close()
        self.merge_workspace.close_all_readers()
        super().closeEvent(event)
