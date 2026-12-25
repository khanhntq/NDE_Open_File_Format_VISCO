"""Headless PySide6 GUI end-to-end smoke tests for Analysis and Dual-Sided / Sequential Merge Workspaces."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp.merge_planner import MergeMode, MergeSegmentConfig
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
from opennde_studio.io.sample_generator import generate_dual_sided_weld_demo
from opennde_studio.ui.about_dialog import AboutDialog
from opennde_studio.ui.main_window import OpenNdeMainWindow


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_about_dialog_contains_fork_license_and_visco_info() -> None:
    app = _get_app()
    dlg = AboutDialog()
    dlg.show()
    app.processEvents()

    assert "VISCO" in dlg.windowTitle()
    assert "Copyright (c) 2025 Evident" in dlg.license_text
    assert "MIT License" in dlg.license_text
    assert "VISCO" in dlg.license_text
    assert "visco.com.vn" in dlg.license_text
    assert "Evident-Industrial/NDE_Open_File_Format" in dlg.notice_text
    assert "NOT an official Evident software product" in dlg.notice_text
    assert "LGPL" in dlg.third_party_text
    assert "PySide6" in dlg.third_party_text
    assert dlg.tabs.count() == 3

    dlg.close()
    app.processEvents()


def test_main_window_analysis_and_dual_sided_merge_ui_workflow(tmp_path: Path) -> None:
    app = _get_app()
    win = OpenNdeMainWindow()
    win.show()

    # 1. Load Demo PAUT+TOFD weld in Analysis workspace
    win.load_demo_weld()
    app.processEvents()
    assert win.inspector.tree.topLevelItemCount() >= 5
    assert "NDE 4.4.0 Valid" in win.ribbon.badge_label.text()
    assert "VISCO" in win.windowTitle()

    # 2. Switch layouts & groups (PA1 -> TOFD-1 -> PA1)
    for preset in ("A-C-S", "B-S-A", "C-Scan", "A-B-C-S"):
        win.analysis_workspace.set_layout_preset(preset)
        app.processEvents()

    win.ribbon.group_combo.setCurrentIndex(1)
    app.processEvents()
    win.ribbon.group_combo.setCurrentIndex(0)
    app.processEvents()

    # 3. Adjust Gate A live
    win.analysis_workspace.set_gate_a(10.0, 18.0, 25.0)
    app.processEvents()

    # 4. Verify default add_files aligns BOTH files to the SAME starting point (0.0 mm) & preserves Skew!
    win.ribbon.switch_to_merge_tab()
    assert win.mode_stack.currentIndex() == 1
    ds_paths = generate_dual_sided_weld_demo(tmp_path / "ds")
    win.merge_workspace.add_files([ds_paths["side_a"], ds_paths["side_b"]])
    app.processEvents()

    assert win.merge_workspace.table.rowCount() == 2
    assert win.merge_workspace._configs[0].scan_offset_mm == 0.0
    assert win.merge_workspace._configs[1].scan_offset_mm == 0.0
    assert win.merge_workspace._configs[0].effective_skew_deg == 90.0
    assert win.merge_workspace._configs[1].effective_skew_deg == 270.0
    assert win.merge_workspace._plan is not None
    assert len(win.merge_workspace._plan.buckets) == 2
    assert win.merge_workspace.btn_export.isEnabled() is True

    # 5. Chain End-to-End shifts Scan Offset cleanly, then Align Same Start resets back to 0.0 mm
    win.merge_workspace.chain_end_to_end()
    app.processEvents()
    assert win.merge_workspace._configs[1].scan_offset_mm > 500.0
    win.merge_workspace.align_same_start()
    app.processEvents()
    assert win.merge_workspace._configs[1].scan_offset_mm == 0.0

    # 6. Export Dual-Sided file & open in Analysis Workspace -> verifies DUAL-SIDED (90° + 270°) Combined View!
    merged_dual = tmp_path / "Merged_DualSided_90_270.nde"
    Hdf5ChunkedMerger.merge(
        win.merge_workspace._configs,
        merged_dual,
        MergeExportOptions(merge_mode=MergeMode.AUTO_BY_SKEW),
    )
    win.open_nde_file(merged_dual)
    app.processEvents()
    assert "DUAL-SIDED" in win.ribbon.group_combo.itemText(0)
    assert len(win.analysis_workspace._dual_groups) == 2

    # 7. Also verify sequential 2-pass demo & Auto-Align
    win.ribbon.switch_to_merge_tab()
    win.merge_workspace.load_demo_two_pass_weld()
    app.processEvents()
    win.merge_workspace.auto_align_overlaps()
    app.processEvents()
    assert win.merge_workspace._plan is not None
    assert win.merge_workspace._plan.merged_quantity == 601

    win.close()
    app.processEvents()
