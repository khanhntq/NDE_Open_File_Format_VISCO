"""Tests for S-Scan Gate A overlay, live A-Scan cursor A% readout, dark-blue cursors, and axis-colored cursor badges."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from opennde_studio.i18n import set_language
from opennde_studio.ui.main_window import OpenNdeMainWindow
from opennde_studio.ui.views.olympus_axis import (
    CURSOR_COLOR_DARK,
    CURSOR_COLOR_LIGHT,
    OLYMPUS_AXIS_STYLES,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ALPHA_SAMPLE = (
    REPO_ROOT
    / "opennde_studio"
    / "tests"
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)


def _get_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _flush(app: QApplication, n: int = 8) -> None:
    for _ in range(n):
        app.processEvents()


def test_sscan_gate_a_overlay_and_dynamic_update() -> None:
    """S-Scan must render Gate A window arcs/polygon and rebuild dynamically when Gate A changes."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1380, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 8)
        aw = win.analysis_workspace

        assert len(aw.sscan_view._gate_a_curves) == 1
        assert len(aw.sscan_view._gate_a_items) >= 5  # 1 translucent polygon + 4 border lines

        v_s0, w_s0, v_e0, w_e0 = aw.sscan_view._gate_a_curves[0]
        assert v_s0.size == len(aw._reconstructors[0].beams)
        assert float(np.max(w_e0 - w_s0)) > 0.5

        # Edit Gate A via AnalysisWorkspace API -> S-Scan Gate A geometry updates
        aw.set_gate_a(start_us=8.0, length_us=5.0, threshold_pct=25.0)
        _flush(app, 6)
        v_s1, w_s1, v_e1, w_e1 = aw.sscan_view._gate_a_curves[0]
        assert not np.allclose(w_s0, w_s1) or not np.allclose(w_e0, w_e1)

        # Hiding weld overlay keeps Gate A visible
        aw.set_weld_overlay_visible(False)
        _flush(app, 4)
        assert len(aw.sscan_view._gate_a_items) >= 5
        assert all(item.isVisible() for item in aw.sscan_view._gate_a_items)
    finally:
        win.close()
        _flush(app)


def test_amp_readout_tracks_ascan_cursor_and_badges_match_axis_colors() -> None:
    """A% (Gate A) must follow the current A-Scan cursor depth, cursors must be dark blue, and badges match axis colors."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1380, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 8)
        aw = win.analysis_workspace

        # Initial load starts at peak (~352.6%)
        assert float(win.readout_strip.box_amp._val.text()) > 300.0

        # Dark-blue cursors on light background
        for line in (
            aw.cscan_view.v_line,
            aw.cscan_view.h_line,
            aw.bscan_view.scan_cursor,
            aw.bscan_view.depth_cursor,
            aw.sscan_view.v_cursor,
            aw.sscan_view.h_cursor,
            aw.ascan_view.depth_cursor,
        ):
            assert line.pen.color().name().lower() == CURSOR_COLOR_LIGHT.lower()

        # Verify inline cursor badges are visible and colored identically to their Olympus axis
        assert aw.cscan_view.scan_badge.isVisible()
        assert aw.cscan_view.sec_badge.isVisible()
        assert aw.cscan_view.scan_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["scan"].fill.lower()
        assert aw.cscan_view.sec_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["vpa"].fill.lower()

        assert aw.bscan_view.scan_badge.isVisible()
        assert aw.bscan_view.depth_badge.isVisible()
        assert aw.bscan_view.scan_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["scan"].fill.lower()
        assert aw.bscan_view.depth_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["ut"].fill.lower()

        assert aw.sscan_view.v_badge.isVisible()
        assert aw.sscan_view.h_badge.isVisible()
        assert aw.sscan_view.v_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["index"].fill.lower()
        assert aw.sscan_view.h_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["ut"].fill.lower()

        assert aw.ascan_view.depth_badge.isVisible()
        assert aw.ascan_view.amp_badge.isVisible()
        assert aw.ascan_view.depth_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["ut"].fill.lower()
        assert aw.ascan_view.amp_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["amplitude"].fill.lower()

        # Move A-Scan cursor to a quiet depth (~8.0 mm) -> A% (Gate A) & yellow badge update live!
        aw._on_ascan_depth_selected(8.0)
        _flush(app, 6)
        quiet_amp = float(win.readout_strip.box_amp._val.text())
        assert quiet_amp < 50.0
        assert aw.ascan_view.amp_badge.toPlainText().strip() == f"{quiet_amp:.1f}%"
        assert aw.ascan_view.depth_badge.toPlainText().strip() == "8.0"

        # Toggle Corrected C-Scan -> secondary cursor badge switches Gray (VPA) -> Jade (Index)
        win.ribbon.corrected_cscan_btn.click()
        _flush(app, 6)
        assert aw.cscan_view.sec_badge.fill.color().name().lower() == OLYMPUS_AXIS_STYLES["index"].fill.lower()
        assert "°" not in aw.cscan_view.sec_badge.toPlainText()

        # Switch to Dark EVDNT_ONDT -> cursors use dark-mode rich blue
        win.ribbon.palette_combo.setCurrentText("EVDNT_ONDT")
        _flush(app, 6)
        assert aw.cscan_view.v_line.pen.color().name().lower() == CURSOR_COLOR_DARK.lower()
        assert aw.ascan_view.depth_cursor.pen.color().name().lower() == CURSOR_COLOR_DARK.lower()
    finally:
        set_language("vi")
        win.close()
        _flush(app)
