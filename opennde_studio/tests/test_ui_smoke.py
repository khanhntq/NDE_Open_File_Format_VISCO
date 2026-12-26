"""Headless PySide6 GUI end-to-end smoke tests for Analysis and Dual-Sided / Sequential Merge Workspaces."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from opennde_studio.dsp.merge_planner import MergeMode
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
from opennde_studio.io.sample_generator import generate_dual_sided_weld_demo
from opennde_studio.ui.about_dialog import AboutDialog
from opennde_studio.ui.main_window import OpenNdeMainWindow
from PySide6.QtWidgets import QApplication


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
    badge_txt = win.ribbon.badge_label.text()
    assert "NDE 4.4.0 Valid" in badge_txt or "NDE 4.4.0 Hợp lệ" in badge_txt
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


def test_omnipc_layout_white_bg_vertical_ascan_and_linked_zoom(tmp_path: Path) -> None:
    app = _get_app()
    win = OpenNdeMainWindow()
    win.show()

    fixture = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J01-OCR431.nde"
    win.open_nde_file(fixture)
    app.processEvents()

    aw = win.analysis_workspace

    # 1. Exact OmniPC 4-pane layout: TL=C-Scan, BL=B-Scan, TR=S-Scan, BR=A-Scan
    assert aw.top_split.widget(0) is aw.cscan_view
    assert aw.top_split.widget(1) is aw.sscan_view
    assert aw.bot_split.widget(0) is aw.bscan_view
    assert aw.bot_split.widget(1) is aw.ascan_view

    # 2. OmniScan Classic (White BG) must make C-Scan, B-Scan, S-Scan, and A-Scan ALL white!
    for view in (aw.cscan_view, aw.bscan_view, aw.sscan_view, aw.ascan_view):
        bg = view.plot.backgroundBrush().color().name().lower()
        assert bg == "#ffffff", f"Expected white background in OmniScan Classic, got {bg}"

    # Switch to OmniScan Dark -> all 4 become black, then switch back -> all 4 white again
    win.ribbon.palette_combo.setCurrentText("OmniScan Dark")
    app.processEvents()
    for view in (aw.cscan_view, aw.bscan_view, aw.sscan_view, aw.ascan_view):
        assert view.plot.backgroundBrush().color().name().lower() == "#000000"

    win.ribbon.palette_combo.setCurrentText("OmniScan Classic (White BG)")
    app.processEvents()
    for view in (aw.cscan_view, aw.bscan_view, aw.sscan_view, aw.ascan_view):
        assert view.plot.backgroundBrush().color().name().lower() == "#ffffff"

    # 3. Vertical A-Scan: Y is inverted Depth (mm) downward, X is Amplitude (%)
    assert aw.ascan_view.plot.getViewBox().yInverted() is True
    ax_data, ay_data = aw.ascan_view.curve.getData()
    assert ax_data is not None and ay_data is not None
    assert float(ax_data.max()) > 100.0  # Real weld echo amplitude on X (%)
    assert float(ay_data[0]) > 1.0 and float(ay_data[-1]) > float(ay_data[0])  # Depth on Y (mm)

    # 4. Linked Zoom: C-Scan X <-> B-Scan X
    aw.cscan_view.plot.setXRange(30.0, 90.0, padding=0.0)
    app.processEvents()
    bx0, bx1 = aw.bscan_view.plot.viewRange()[0]
    assert abs(bx0 - 30.0) < 1.0 and abs(bx1 - 90.0) < 1.0

    aw.bscan_view.plot.setXRange(50.0, 120.0, padding=0.0)
    app.processEvents()
    cx0, cx1 = aw.cscan_view.plot.viewRange()[0]
    assert abs(cx0 - 50.0) < 1.0 and abs(cx1 - 120.0) < 1.0

    # 5. Linked Zoom: B-Scan Y (Sound Path PA in Sectorial Merged mode) <-> A-Scan Y & S-Scan Y (Depth W)
    scale = aw._bscan_to_depth_factor()
    assert 0.05 < scale < 1.0  # Active sectorial beam converts Sound Path PA -> TrueDepth W = PA * cos(theta)
    aw.bscan_view.plot.setYRange(10.0, 22.0, padding=0.0)
    app.processEvents()
    ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
    sy0, sy1 = aw.sscan_view.plot.viewRange()[1]
    assert abs(min(ay0, ay1) - 10.0 * scale) < 0.2 and abs(max(ay0, ay1) - 22.0 * scale) < 0.2
    assert abs(min(sy0, sy1) - 10.0 * scale) < 0.5 and abs(max(sy0, sy1) - 22.0 * scale) < 0.5

    # Zoom A-Scan Y within the actual B-Scan data range -> exact 1/scale linked zoom
    aw.ascan_view.plot.setYRange(4.0, 7.0, padding=0.0)
    app.processEvents()
    by0, by1 = aw.bscan_view.plot.viewRange()[1]
    assert abs(min(by0, by1) - 4.0 / scale) < 0.3 and abs(max(by0, by1) - 7.0 / scale) < 0.3

    # Zooming A-Scan Y past B-Scan max sound path must clamp cleanly to B-Scan data bounds
    _, _, b_full_y0, b_full_y1 = aw.bscan_view._full_bounds
    aw.ascan_view.plot.setYRange(4.0, 9.0, padding=0.0)
    app.processEvents()
    by0, by1 = aw.bscan_view.plot.viewRange()[1]
    assert min(by0, by1) >= b_full_y0 - 1e-2 and max(by0, by1) <= b_full_y1 + 1e-2

    aw.sscan_view.plot.setYRange(3.5, 7.0, padding=0.0)
    app.processEvents()
    by0, by1 = aw.bscan_view.plot.viewRange()[1]
    ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
    assert abs(min(by0, by1) - 3.5 / scale) < 0.4 and abs(max(by0, by1) - 7.0 / scale) < 0.4
    assert abs(min(ay0, ay1) - 3.5) < 0.3 and abs(max(ay0, ay1) - 7.0) < 0.3

    # Toggle Merged B-Scan OFF (Single Beam TrueDepth): B-Scan Y <-> A-Scan Y <-> S-Scan Y is 1:1
    aw.set_merged_bscan(False)
    app.processEvents()
    assert aw._bscan_to_depth_factor() == 1.0
    aw.bscan_view.plot.setYRange(3.0, 7.0, padding=0.0)
    app.processEvents()
    ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
    assert abs(min(ay0, ay1) - 3.0) < 0.2 and abs(max(ay0, ay1) - 7.0) < 0.2
    aw.set_merged_bscan(True)
    app.processEvents()

    # 6. Linked Zoom: C-Scan Y (Beam Angle band) narrows S-Scan / B-Scan / A-Scan depth viewport
    aw.cscan_view.plot.setYRange(65.0, 75.0, padding=0.0)
    app.processEvents()
    sy0, sy1 = aw.sscan_view.plot.viewRange()[1]
    assert max(sy0, sy1) < 16.0  # Narrowed from full ~20 mm depth

    # 7. Reset Zoom restores full range across all 4 viewports
    aw.reset_all_zoom()
    app.processEvents()
    cx0, cx1 = aw.cscan_view.plot.viewRange()[0]
    assert cx0 <= 1.0 and cx1 >= 149.0

    # 8. Dual-Sided thin-wall Hitech NDT merged view: deferred aspect-lock resize must NOT squash B-Scan/A-Scan Y
    fixture_b = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J04-OCS431_sk270.nde"
    win.ribbon.switch_to_merge_tab()
    win.merge_workspace.add_files([fixture, fixture_b])
    app.processEvents()

    dual_out = tmp_path / "Hitech_DualSided_Test.nde"
    Hdf5ChunkedMerger.merge(
        win.merge_workspace._configs,
        dual_out,
        MergeExportOptions(merge_mode=MergeMode.AUTO_BY_SKEW),
    )
    win.open_nde_file(dual_out)
    win.resize(1440, 860)
    app.processEvents()
    win.resize(1280, 800)
    app.processEvents()
    by0, by1 = aw.bscan_view.plot.viewRange()[1]
    ay0, ay1 = aw.ascan_view.plot.viewRange()[1]
    # Sectorial Merged B-Scan Sound Path PA covers ~8.9–27.3 mm, NOT squashed to 50+ mm by S-Scan aspect-lock
    assert max(by0, by1) < 30.0, f"B-Scan Sound Path was squashed by S-Scan aspect-lock padding: {(by0, by1)}"
    assert max(ay0, ay1) < 12.0, f"A-Scan depth was squashed by S-Scan aspect-lock padding: {(ay0, ay1)}"

    # Real user wheel zoom on S-Scan STILL links smoothly to B-Scan (PA = W/cos) & A-Scan (W)
    scale_dual = aw._bscan_to_depth_factor()
    aw.sscan_view.plot.plotItem.vb.scaleBy((0.5, 0.5), center=(0.0, 4.0))
    app.processEvents()
    s_target_y = aw.sscan_view.plot.plotItem.vb.state["targetRange"][1]
    exp_y0 = max(0.0, float(min(s_target_y)))
    exp_y1 = max(exp_y0 + 0.5, float(max(s_target_y)))
    _, _, b_lo, b_hi = aw.bscan_view._full_bounds
    a_lo, a_hi = aw.ascan_view._full_y_bounds
    exp_by0 = max(b_lo, min(b_hi, exp_y0 / scale_dual))
    exp_by1 = max(b_lo, min(b_hi, exp_y1 / scale_dual))
    exp_ay0 = max(a_lo, min(a_hi, exp_y0))
    exp_ay1 = max(a_lo, min(a_hi, exp_y1))
    by0_z, by1_z = aw.bscan_view.plot.viewRange()[1]
    ay0_z, ay1_z = aw.ascan_view.plot.viewRange()[1]
    assert abs(min(by0_z, by1_z) - exp_by0) < 0.5 and abs(max(by0_z, by1_z) - exp_by1) < 0.5
    assert abs(min(ay0_z, ay1_z) - exp_ay0) < 0.25 and abs(max(ay0_z, ay1_z) - exp_ay1) < 0.25

    win.close()
    app.processEvents()
