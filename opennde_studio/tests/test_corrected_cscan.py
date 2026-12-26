"""Tests for Uncorrected (Angle/VPA) vs Volume-Corrected (Index-Axis V mm) C-Scan mode."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp import (
    compute_cscan_chunked,
    compute_cscan_index_bounds,
    compute_gate_readout,
    scale_values,
    skew_sign_for_angle,
)
from opennde_studio.dsp.merge_planner import MergeMode, MergeSegmentConfig
from opennde_studio.i18n import set_language
from opennde_studio.io import NdeFileReader
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
import sys

from opennde_studio.ui.main_window import OpenNdeMainWindow

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)
from test_linear_smooth_and_i18n import _write_synthetic_linear_paut_nde  # noqa: E402

ALPHA_SAMPLE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)
HITECH_SIDE_A = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J01-OCR431.nde"
HITECH_SIDE_B = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J04-OCS431_sk270.nde"


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_sectorial_alpha_ndt_uncorrected_vs_corrected_cscan_physics() -> None:
    """Verify Volume-Corrected C-Scan projects real AlphaNDT 352.6% flaw to exact Index V coordinate."""
    assert ALPHA_SAMPLE.is_file()
    with NdeFileReader(ALPHA_SAMPLE) as reader:
        grp = reader.document.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None
        gate_a = grp.primary_gate
        assert gate_a is not None

        uncorr = compute_cscan_chunked(reader, grp, gate=gate_a, corrected=False)
        corr = compute_cscan_chunked(reader, grp, gate=gate_a, corrected=True)

        assert uncorr.is_corrected is False
        assert uncorr.secondary_axis_kind == "angle"
        assert corr.is_corrected is True
        assert corr.secondary_axis_kind == "corrected_v_mm"
        assert corr.dominant_beam_idx is not None

        # Peak amplitude MUST be preserved accurately between Uncorrected and Corrected C-Scan!
        assert float(np.nanmax(corr.peak_amp_pct)) == pytest.approx(float(np.nanmax(uncorr.peak_amp_pct)), abs=1.0)

        # Find peak in Uncorrected C-Scan -> compute exact theoretical Index V from beam angle + SA1
        u_s, u_b = np.unravel_index(int(np.nanargmax(uncorr.peak_amp_pct)), uncorr.peak_amp_pct.shape)
        beam = ds.beam_dimension.beams[int(u_b)]
        raw_slice = reader.read_scan_slice(ds, int(u_s), 0)
        ascan_pct = scale_values(raw_slice[int(u_b)], ds.data_value)
        ro = compute_gate_readout(
            ascan_pct,
            ds.ultrasound_dimension.offset,
            ds.ultrasound_dimension.resolution,
            beam.velocity,
            scan_mm=float(uncorr.scan_coords_mm[int(u_s)]),
            index_mm=0.0,
            thickness_mm=5.54,
            beam=beam,
            gate=gate_a,
            beam_idx=int(u_b),
        )
        expected_v_mm = beam.v_offset * 1000.0 + skew_sign_for_angle(beam.skew_angle) * ro.sa1_mm

        # Peak in Corrected C-Scan MUST sit at the same scan step & exact projected Index V (mm)!
        c_s, c_v_idx = np.unravel_index(int(np.nanargmax(corr.peak_amp_pct)), corr.peak_amp_pct.shape)
        assert int(c_s) == int(u_s)
        assert float(corr.secondary_coords[int(c_v_idx)]) == pytest.approx(expected_v_mm, abs=0.4)
        assert int(corr.dominant_beam_idx[int(c_s), int(c_v_idx)]) == int(u_b)


def test_linear_45_and_0_deg_uncorrected_vs_corrected_index_shift(tmp_path: Path) -> None:
    """For 45° Linear PAUT, Corrected C-Scan shifts reflector from VPA exit V0 by +W*tan(45°) = +12 mm."""
    p45 = _write_synthetic_linear_paut_nde(
        tmp_path / "lin45.nde",
        refracted_angle_deg=45.0,
        descending_v=False,
        varying_us_offset=True,
    )
    with NdeFileReader(p45) as reader:
        grp = reader.document.groups[0]
        uncorr = compute_cscan_chunked(reader, grp, gate=grp.primary_gate, corrected=False)
        corr = compute_cscan_chunked(reader, grp, gate=grp.primary_gate, corrected=True)

        assert uncorr.is_corrected is False
        assert uncorr.secondary_axis_kind == "v_mm"
        assert corr.is_corrected is True
        assert corr.secondary_axis_kind == "corrected_v_mm"

        # Dropout row 5 MUST stay masked (NaN / hasData=False) in BOTH modes
        assert np.all(np.isnan(uncorr.peak_amp_pct[5, :]))
        assert np.all(np.isnan(corr.peak_amp_pct[5, :]))
        assert not np.any(corr.has_data_mask[5, :])

        # Reflector across beams 4..11 (v0 = -7..+7 mm, midpoint 0 mm) at depth W = 12 mm:
        # Uncorrected spans -7..+7 mm (midpoint 0.0 mm);
        # Corrected shifts by +12*tan(45°) = +12.0 mm -> spans +5.0..+19.0 mm (midpoint +12.0 mm)!
        uncorr_hot = uncorr.secondary_coords[uncorr.peak_amp_pct[20, :] > 80.0]
        corr_hot = corr.secondary_coords[corr.peak_amp_pct[20, :] > 80.0]
        assert float(0.5 * (uncorr_hot.min() + uncorr_hot.max())) == pytest.approx(0.0, abs=0.25)
        assert float(corr_hot.min()) == pytest.approx(5.0, abs=0.25)
        assert float(corr_hot.max()) == pytest.approx(19.0, abs=0.25)
        assert float(0.5 * (corr_hot.min() + corr_hot.max())) == pytest.approx(12.0, abs=0.25)

    # 0° Straight-beam Linear PAUT: sin(0°) = 0 -> sorted Index V mm with zero gaps
    p0 = _write_synthetic_linear_paut_nde(
        tmp_path / "lin0.nde",
        refracted_angle_deg=0.0,
        descending_v=True,
        varying_us_offset=False,
    )
    with NdeFileReader(p0) as reader:
        grp0 = reader.document.groups[0]
        corr0 = compute_cscan_chunked(reader, grp0, gate=grp0.primary_gate, corrected=True)
        assert corr0.is_corrected is True
        assert corr0.secondary_axis_kind == "corrected_v_mm"
        assert np.all(np.diff(corr0.secondary_coords) > 0.0)  # Sorted ascending
        assert float(np.nanmax(corr0.peak_amp_pct)) > 100.0


def test_gui_corrected_cscan_toggle_weld_overlay_linked_zoom_and_dual_sided(tmp_path: Path) -> None:
    """End-to-end GUI test for Display ribbon toggle, weld lines, 1:1 S-Scan X zoom link, i18n, and Dual-Sided."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()

    try:
        # 1. Open real AlphaNDT file -> Default MUST be Uncorrected C-Scan
        win.open_nde_file(ALPHA_SAMPLE)
        app.processEvents()
        aw = win.analysis_workspace

        assert win.ribbon.corrected_cscan_btn.isChecked() is False
        assert "TẮT" in win.ribbon.corrected_cscan_btn.text()
        assert aw._cscan is not None and aw._cscan.is_corrected is False
        assert aw._cscan.secondary_axis_kind == "angle"
        assert len(aw.cscan_view._weld_lines) == 0

        # 2. Toggle Corrected C-Scan ON via Display Ribbon button
        win.ribbon.corrected_cscan_btn.click()
        app.processEvents()

        assert win.ribbon.corrected_cscan_btn.isChecked() is True
        assert "BẬT" in win.ribbon.corrected_cscan_btn.text()
        assert aw._cscan.is_corrected is True
        assert aw._cscan.secondary_axis_kind == "corrected_v_mm"
        assert "[Corrected]" in aw.cscan_view.title_label.text()
        assert len(aw.cscan_view._weld_lines) >= 3  # Centerline + bevel edges!
        assert aw.cscan_view.plot.getAxis("left").labelText == ""
        assert "Index V" in aw.cscan_view.plot.getAxis("left").logical_label
        assert "Tâm=0" in aw.cscan_view.plot.getAxis("left").logical_label

        # 3. Verify 1:1 Linked Zoom between Corrected C-Scan Y (Index V) and S-Scan X (Index V)
        aw.cscan_view.plot.setYRange(-6.0, 6.0, padding=0.0)
        app.processEvents()
        sx0, sx1 = aw.sscan_view.plot.viewRange()[0]
        assert sx0 <= -5.5 and sx1 >= 5.5
        assert abs((sx0 + sx1) * 0.5) < 1.0

        # 4. Toggle Weld Overlay OFF -> hides weld reference lines on BOTH S-Scan & Corrected C-Scan
        win.ribbon.weld_overlay_btn.click()
        app.processEvents()
        assert len(aw.cscan_view._weld_lines) == 0
        win.ribbon.weld_overlay_btn.click()
        app.processEvents()
        assert len(aw.cscan_view._weld_lines) >= 3

        # 5. Live EN switch updates Corrected C-Scan button and axis logical label
        win.ribbon.lang_combo.setCurrentIndex(1)
        app.processEvents()
        assert win.ribbon.corrected_cscan_btn.text() == "Corrected C-Scan: ON"
        assert "Index Axis V" in aw.cscan_view.plot.getAxis("left").logical_label

        # 6. Dual-Sided Combined (90° + 270°) Hitech NDT in Corrected C-Scan merges both sides across V=0!
        merged = tmp_path / "Hitech_Dual_Corrected.nde"
        Hdf5ChunkedMerger.merge(
            [
                MergeSegmentConfig(file_path=HITECH_SIDE_A, scan_offset_mm=0.0, skew_angle_deg=90.0),
                MergeSegmentConfig(file_path=HITECH_SIDE_B, scan_offset_mm=0.0, skew_angle_deg=270.0),
            ],
            merged,
            MergeExportOptions(merge_mode=MergeMode.AUTO_BY_SKEW),
        )
        win.open_nde_file(merged)
        app.processEvents()
        assert len(aw._dual_groups) == 2
        assert aw._cscan is not None and aw._cscan.is_corrected is True
        v_coords = aw._cscan.secondary_coords
        assert float(v_coords.min()) < -5.0 and float(v_coords.max()) > 5.0
        assert float(np.nanmax(aw._cscan.peak_amp_pct)) > 100.0
        # Bounds helper sanity check
        b0 = compute_cscan_index_bounds(aw._dual_groups[0], gate=aw._dual_groups[0].primary_gate)
        b1 = compute_cscan_index_bounds(aw._dual_groups[1], gate=aw._dual_groups[1].primary_gate)
        assert b0 is not None and b1 is not None

        # 7. Toggle Corrected C-Scan back OFF -> cleanly restores Uncorrected Beam Angle (°)
        win.ribbon.corrected_cscan_btn.click()
        app.processEvents()
        assert win.ribbon.corrected_cscan_btn.text() == "Corrected C-Scan: OFF"
        assert aw._cscan.is_corrected is False
        assert aw._cscan.secondary_axis_kind == "angle"
        assert len(aw.cscan_view._weld_lines) == 0
    finally:
        set_language("vi")
        win.close()
        app.processEvents()
