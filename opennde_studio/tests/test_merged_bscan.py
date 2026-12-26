"""Regression tests for Evident OmniScan/OmniPC Merged B-Scan (zero zebra repetition & exact Sound Path / TrueDepth)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtWidgets import QApplication

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from opennde_studio.dsp import (
    BScanResult,
    composite_bscan_results,
    compute_bscan_result,
)
from opennde_studio.i18n import set_language
from opennde_studio.io import NdeFileReader
from opennde_studio.ui.main_window import OpenNdeMainWindow
from test_linear_smooth_and_i18n import _write_synthetic_linear_paut_nde

ALPHA_SAMPLE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)
HITECH_SK90 = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J01-OCR431.nde"
HITECH_SK270 = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt" / "W09-J04-OCS431_sk270.nde"


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_sectorial_merged_bscan_alpha_ndt_no_zebra_repetition_and_exact_sound_path() -> None:
    """AlphaNDT Sectorial Merged B-Scan must produce ONE crisp echo (no 13-stripe zebra ladder) at exact PA1=14.35 mm."""
    with NdeFileReader(ALPHA_SAMPLE) as reader:
        grp = reader.document.groups[0]

        res_m = compute_bscan_result(reader, grp, beam_index=13, merged=True)
        assert res_m.is_merged is True
        assert res_m.is_sectorial is True
        assert res_m.y_axis_kind == "sound_path_mm"
        assert res_m.data.shape == (221, 624)
        assert res_m.us_per_mm == pytest.approx(2000.0 / 3240.0, rel=1e-3)

        # At Scan=85 mm, the real single reflector (68 deg, t=8.86 us, PA1=14.35 mm, amp=352.6%)
        # must appear as ONE tight peak above 70% (not 13 repeated horizontal bands!)
        col = res_m.data[85]
        strong_peaks = [
            i
            for i in range(1, col.size - 1)
            if col[i] > 70.0 and col[i] >= col[i - 1] and col[i] >= col[i + 1]
        ]
        assert len(strong_peaks) == 1, f"Expected 1 crisp peak >70%, got {len(strong_peaks)}: {strong_peaks}"
        pk_idx = strong_peaks[0]
        assert float(col[pk_idx]) == pytest.approx(352.62, abs=1.0)
        assert float(res_m.y_mm[pk_idx]) == pytest.approx(14.353, abs=0.05)
        assert float(res_m.y_mm[pk_idx] * res_m.us_per_mm) == pytest.approx(8.86, abs=0.05)

        # Unmerged single-beam B-Scan (beam 13 = 68 deg) reports exact TrueDepth = 5.38 mm
        res_s = compute_bscan_result(reader, grp, beam_index=13, merged=False)
        assert res_s.is_merged is False
        assert res_s.y_axis_kind == "depth_mm"
        pk_s = int(np.nanargmax(res_s.data[85]))
        assert float(res_s.y_mm[pk_s]) == pytest.approx(5.377, abs=0.05)
        assert float(res_s.y_mm[pk_s] * res_s.us_per_mm) == pytest.approx(8.86, abs=0.05)


def test_sectorial_merged_bscan_hitech_ndt_exact_pa1_and_dual_composite() -> None:
    """Hitech NDT Sectorial Merged B-Scan matches exact PA1=22.35 mm and composites mismatched grids cleanly."""
    with NdeFileReader(HITECH_SK270) as reader:
        grp = reader.document.groups[0]
        res = compute_bscan_result(reader, grp, beam_index=30, merged=True)
        assert res.y_axis_kind == "sound_path_mm"
        col = res.data[148]
        pk = int(np.nanargmax(col))
        assert float(col[pk]) == pytest.approx(106.9, abs=1.0)
        assert float(res.y_mm[pk]) == pytest.approx(22.35, abs=0.08)
        assert float(res.y_mm[pk] * res.us_per_mm) == pytest.approx(13.84, abs=0.08)

    # Composite with differing Y grids (verifies resampling path doesn't silently drop second side!)
    y_a = np.linspace(5.0, 20.0, 100)
    y_b = np.linspace(8.0, 26.0, 120)
    d_a = np.zeros((10, 100), dtype=np.float32)
    d_b = np.zeros((10, 120), dtype=np.float32)
    d_a[3, 19:22] = [72.0, 85.0, 72.0]  # realistic pulse centered at y = 8.03 mm
    d_b[7, 99:102] = [78.0, 92.0, 78.0]  # realistic pulse centered at y = 23.13 mm (outside d_a range!)
    r_a = BScanResult(d_a, np.arange(10, dtype=np.float64), y_a, "sound_path_mm", 0.617, True, True)
    r_b = BScanResult(d_b, np.arange(10, dtype=np.float64), y_b, "sound_path_mm", 0.617, True, True)
    comp = composite_bscan_results([r_a, r_b])
    assert comp.y_mm[0] == pytest.approx(5.0)
    assert comp.y_mm[-1] == pytest.approx(26.0)
    assert np.isfinite(comp.data[3, 0]) and np.isfinite(comp.data[3, -1])
    assert float(np.nanmax(comp.data[3])) > 80.0
    assert float(np.nanmax(comp.data[7])) > 85.0


@pytest.mark.parametrize("angle_deg", [0.0, 45.0])
def test_linear_paut_merged_bscan_stays_truedepth_with_varying_offsets(tmp_path: Path, angle_deg: float) -> None:
    """Linear PAUT (constant refracted angle) Merged B-Scan uses TrueDepth and aligns varying ultrasoundOffset cleanly."""
    nde = _write_synthetic_linear_paut_nde(
        tmp_path / f"lin_{int(angle_deg)}.nde",
        refracted_angle_deg=angle_deg,
        varying_us_offset=True,
    )
    with NdeFileReader(nde) as reader:
        grp = reader.document.groups[0]
        res = compute_bscan_result(reader, grp, merged=True)
        assert res.is_sectorial is False
        assert res.y_axis_kind == "depth_mm"
        assert np.all(np.isnan(res.data[5, :]))  # hasData == 0 dropout masked
        col = res.data[20]
        pk = int(np.nanargmax(col))
        assert float(res.y_mm[pk]) == pytest.approx(12.0, abs=0.25)
        # No repeated echoes along depth — only 1 crisp peak > 50%
        pks = [i for i in range(1, col.size - 1) if col[i] > 50.0 and col[i] >= col[i - 1] and col[i] >= col[i + 1]]
        assert len(pks) == 1


def test_gui_bscan_axes_and_toggle_merged_vs_single_bilingual() -> None:
    """GUI BScanView switches left axis between Sound Path PA and Depth while hiding right axis; AScanView keeps Time axis."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        app.processEvents()
        aw = win.analysis_workspace

        assert aw._bscan_y_axis_kind == "sound_path_mm"
        assert aw.bscan_view.plot.getAxis("left").labelText == ""
        assert not aw.bscan_view.plot.getAxis("left").label.isVisible()
        assert "Đường âm" in aw.bscan_view.plot.getAxis("left").logical_label
        assert not aw.bscan_view.plot.getAxis("right").isVisible()
        assert aw.ascan_view.plot.getAxis("right").isVisible()
        assert aw.ascan_view.plot.getAxis("right").labelText == ""
        assert "Thời gian" in aw.ascan_view.plot.getAxis("right").logical_label

        # Switch live to English
        set_language("en")
        app.processEvents()
        assert "Sound Path" in aw.bscan_view.plot.getAxis("left").logical_label
        assert not aw.bscan_view.plot.getAxis("right").isVisible()
        assert "Time" in aw.ascan_view.plot.getAxis("right").logical_label
        assert "Sound Path" in aw.bscan_view.title_label.text()

        # Toggle Merged B-Scan OFF -> switches to Single Beam TrueDepth (Depth mm)
        win.ribbon.merged_bscan_btn.click()
        app.processEvents()
        assert aw._bscan_y_axis_kind == "depth_mm"
        assert "Depth" in aw.bscan_view.plot.getAxis("left").logical_label
        assert "Single Beam" in aw.bscan_view.title_label.text()
        by0, by1 = aw.bscan_view.plot.viewRange()[1]
        assert min(by0, by1) < 4.0 and max(by0, by1) < 12.0  # 68 deg TrueDepth range (~3.26..10.83 mm)
    finally:
        set_language("vi")
        win.close()
        app.processEvents()
