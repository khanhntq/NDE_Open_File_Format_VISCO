"""Comprehensive tests for 4-way bi-directional viewport & crosshair synchronization (C/B/S/A-Scan)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from opennde_studio.i18n import set_language
from opennde_studio.ui.main_window import OpenNdeMainWindow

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


def test_bscan_and_cscan_sync_index_and_truedepth_to_sscan_and_ascan() -> None:
    """Zooming B-Scan Y or C-Scan Y (Uncorrected & Corrected) must sync S-Scan (V, W), B-Scan, and A-Scan."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1380, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 10)
        aw = win.analysis_workspace

        # Remember locked A-Scan Amplitude X range
        a_amp_init = aw.ascan_view.plot.viewRange()[0]

        # 1. Zoom B-Scan Y (Sound Path PA mm) -> syncs A-Scan Y (TrueDepth W), S-Scan (V, W), and C-Scan Y
        scale = aw._bscan_to_depth_factor()
        s_init_x = aw.sscan_view.plot.viewRange()[0]
        aw.bscan_view.plot.setYRange(13.0, 17.0, padding=0.0)
        _flush(app, 8)
        ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
        sy0, sy1 = aw.sscan_view.plot.viewRange()[1]
        sx0, sx1 = aw.sscan_view.plot.viewRange()[0]
        assert abs(min(ay0, ay1) - 13.0 * scale) < 0.25
        assert abs(max(ay0, ay1) - 17.0 * scale) < 0.25
        assert abs(min(sy0, sy1) - 13.0 * scale) < 0.5
        assert abs(max(sy0, sy1) - 17.0 * scale) < 0.5
        # S-Scan X (Index V) must narrow from initial full span!
        assert (sx1 - sx0) < (s_init_x[1] - s_init_x[0]) - 0.5

        # A-Scan Amplitude X stayed strictly fixed!
        a_amp_now = aw.ascan_view.plot.viewRange()[0]
        assert abs(a_amp_now[0] - a_amp_init[0]) < 1e-2 and abs(a_amp_now[1] - a_amp_init[1]) < 1e-2

        # 2. Reset, then zoom Uncorrected C-Scan Y to a narrow angle band excluding the current beam
        aw.reset_all_zoom()
        _flush(app, 6)
        aw._beam_idx = 0  # ~55 deg
        aw._refresh_slice_views(reset_range=False)
        _flush(app, 6)
        aw.cscan_view.plot.setYRange(68.0, 74.0, padding=0.0)
        _flush(app, 8)
        # A-Scan beam must automatically jump into the zoomed angle band (68°..74°)!
        active_ang = aw._reconstructors[0].beams[aw._beam_idx].refracted_angle
        assert 67.5 <= active_ang <= 74.5
        # S-Scan Y & A-Scan Y must narrow to the [68°..74°] TrueDepth band!
        s_full_w = aw.sscan_view._full_bounds[3] - aw.sscan_view._full_bounds[2]
        sy0, sy1 = aw.sscan_view.plot.viewRange()[1]
        ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
        assert (max(sy0, sy1) - min(sy0, sy1)) < s_full_w - 0.5
        assert max(ay0, ay1) < 11.5

        # 3. Switch to Corrected C-Scan (Index V mm) -> zooming C-Scan Y syncs S-Scan X/Y, B-Scan Y & A-Scan Y
        win.ribbon.corrected_cscan_btn.click()
        _flush(app, 8)
        aw.reset_all_zoom()
        _flush(app, 6)
        s_full_w = aw.sscan_view._full_bounds[3] - aw.sscan_view._full_bounds[2]
        aw.cscan_view.plot.setYRange(-2.0, 2.0, padding=0.0)
        _flush(app, 8)
        sx0, sx1 = aw.sscan_view.plot.viewRange()[0]
        sy0, sy1 = aw.sscan_view.plot.viewRange()[1]
        assert sx0 <= -1.5 and sx1 >= 1.5
        assert (max(sy0, sy1) - min(sy0, sy1)) < s_full_w - 2.0

        # Shallow Index V band near probe exit narrows B-Scan Y & A-Scan Y strictly!
        b_full_span = aw.bscan_view._full_bounds[3] - aw.bscan_view._full_bounds[2]
        a_full_span = aw.ascan_view._full_y_bounds[1] - aw.ascan_view._full_y_bounds[0]
        aw.cscan_view.plot.setYRange(-10.0, -7.0, padding=0.0)
        _flush(app, 8)
        by0, by1 = aw.bscan_view.plot.viewRange()[1]
        ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
        assert (max(by0, by1) - min(by0, by1)) < b_full_span - 1.0
        assert (max(ay0, ay1) - min(ay0, ay1)) < a_full_span - 0.5
    finally:
        set_language("vi")
        win.close()
        _flush(app)


def test_sscan_zoom_and_pan_sync_cscan_bscan_and_ascan_beam() -> None:
    """Zooming or panning S-Scan must update C-Scan Y, B-Scan Y, A-Scan Y, and switch A-Scan beam if out of view."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1380, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 10)
        aw = win.analysis_workspace

        # Start with beam 0 (~55°) selected
        aw._beam_idx = 0
        aw._refresh_slice_views(reset_range=False)
        _flush(app, 6)
        init_ang = aw._reconstructors[0].beams[aw._beam_idx].refracted_angle
        assert init_ang < 57.0

        # Zoom/pan S-Scan onto a region covered by steeper beams (higher V/shallow-mid depth, around 65°..75°)
        recon = aw._reconstructors[0]
        hi_idx = len(recon.beams) - 3  # ~73°
        vs_hi, ws_hi = aw._sample_beam_vw(recon, hi_idx, n_pts=20)
        # Pick a window centered on ~73° around mid-depth where 55° ray does NOT pass!
        target_w = 5.0
        j = int(np.argmin(np.abs(ws_hi - target_w)))
        vc, wc = float(vs_hi[j]), float(ws_hi[j])
        aw.sscan_view.plot.setXRange(vc - 1.5, vc + 1.5, padding=0.0)
        aw.sscan_view.plot.setYRange(wc - 1.5, wc + 1.5, padding=0.0)
        _flush(app, 10)

        # C-Scan Y (angle band) narrowed upward toward steeper beam angles
        cy0, cy1 = aw.cscan_view.plot.viewRange()[1]
        assert min(cy0, cy1) > 60.0

        # B-Scan Y & A-Scan Y narrowed to match S-Scan depth window
        ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
        assert (max(ay0, ay1) - min(ay0, ay1)) < 5.0
        by0, by1 = aw.bscan_view.plot.viewRange()[1]
        b_full_span = aw.bscan_view._full_bounds[3] - aw.bscan_view._full_bounds[2]
        assert (max(by0, by1) - min(by0, by1)) < b_full_span * 0.75

        # A-Scan automatically switched to a beam actually visible inside the zoomed S-Scan box!
        new_ang = recon.beams[aw._beam_idx].refracted_angle
        assert new_ang > 62.0
    finally:
        win.close()
        _flush(app)


def test_crosshair_cursor_sync_across_all_four_views() -> None:
    """Clicking/setting cursor on B-Scan, S-Scan, A-Scan, or C-Scan updates crosshairs on all 4 views."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1380, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 10)
        aw = win.analysis_workspace

        # 1. Depth selected on B-Scan -> updates A-Scan & S-Scan horizontal depth cursor
        scale = aw._bscan_to_depth_factor()
        target_pa = 15.0
        aw._on_bscan_depth_selected(target_pa)
        _flush(app, 6)
        assert aw.sscan_view.v_cursor.isVisible()
        assert aw.sscan_view.h_cursor.isVisible()
        assert aw.bscan_view.depth_cursor.isVisible()
        assert aw.ascan_view.depth_cursor.isVisible()
        assert abs(aw.ascan_view.depth_cursor.value() - target_pa * scale) < 0.2
        assert abs(aw.sscan_view.h_cursor.value() - target_pa * scale) < 0.2
        assert abs(aw.bscan_view.depth_cursor.value() - target_pa) < 0.2

        # 2. Point clicked on S-Scan -> updates B-Scan & A-Scan depth cursors
        aw._on_sscan_point_clicked(-1.5, 6.2)
        _flush(app, 6)
        assert abs(aw.ascan_view.depth_cursor.value() - 6.2) < 0.2
        assert abs(aw.sscan_view.h_cursor.value() - 6.2) < 0.2
        assert abs(aw.bscan_view.depth_cursor.value() - 6.2 / scale) < 0.3

        # 3. Depth selected on A-Scan -> updates B-Scan & S-Scan depth cursors
        aw._on_ascan_depth_selected(4.8)
        _flush(app, 6)
        assert abs(aw.sscan_view.h_cursor.value() - 4.8) < 0.2
        assert abs(aw.bscan_view.depth_cursor.value() - 4.8 / scale) < 0.3

        # 4. C-Scan cursor selection -> updates Scan cursor + S-Scan crosshair
        aw._on_cscan_cursor(100, 10)
        _flush(app, 6)
        assert abs(aw.bscan_view.scan_cursor.value() - 100.0) < 1.5
        assert aw.sscan_view.v_cursor.isVisible()
        assert aw.sscan_view.h_cursor.isVisible()
    finally:
        win.close()
        _flush(app)
