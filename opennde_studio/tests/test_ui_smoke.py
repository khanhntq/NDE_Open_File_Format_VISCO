"""Headless PySide6 GUI end-to-end smoke tests for Analysis and Weld Merge Workspaces."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6.QtWidgets import QApplication

from opennde_studio.ui.main_window import OpenNdeMainWindow


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_main_window_analysis_and_merge_ui_workflow() -> None:
    app = _get_app()
    win = OpenNdeMainWindow()
    win.show()

    # 1. Load Demo PAUT+TOFD weld in Analysis workspace
    win.load_demo_weld()
    app.processEvents()
    assert win.inspector.tree.topLevelItemCount() >= 5
    assert "NDE 4.4.0 Valid" in win.ribbon.badge_label.text()

    # 2. Switch layouts & groups (PA1 -> TOFD-1 -> PA1)
    for preset in ("A-C-S", "B-S-A", "C-Scan", "A-B-C-S"):
        win.analysis_workspace.set_layout_preset(preset)
        app.processEvents()

    win.ribbon.group_combo.setCurrentIndex(1)  # TOFD-1
    app.processEvents()
    win.ribbon.group_combo.setCurrentIndex(0)  # PA1
    app.processEvents()

    # 3. Adjust Gate A live
    win.analysis_workspace.set_gate_a(10.0, 18.0, 25.0)
    app.processEvents()

    # 4. Switch to Weld Merge Workspace and run Demo 2-Pass + Auto-Align
    win.ribbon.switch_to_merge_tab()
    assert win.mode_stack.currentIndex() == 1
    win.merge_workspace.load_demo_two_pass_weld()
    app.processEvents()
    assert win.merge_workspace.table.rowCount() == 2
    assert win.merge_workspace.btn_export.isEnabled() is True

    win.merge_workspace.auto_align_overlaps()
    app.processEvents()
    assert win.merge_workspace._plan is not None
    assert win.merge_workspace._plan.merged_quantity == 601

    win.close()
    app.processEvents()
