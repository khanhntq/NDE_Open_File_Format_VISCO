"""Tests for Peak-Preserving Anisotropic Diffusion, Linear PAUT C/B/S-Scan, A-Scan Peak Label & VI/EN i18n."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import h5py
import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp import (
    SScanReconstructor,
    anisotropic_diffusion_peak_preserving,
    compute_bscan_scaled,
    compute_cscan_chunked,
)
from opennde_studio.i18n import get_language, set_language
from opennde_studio.io import NdeFileReader
from opennde_studio.ui.about_dialog import AboutDialog
from opennde_studio.ui.main_window import OpenNdeMainWindow


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _write_synthetic_linear_paut_nde(
    path: Path,
    *,
    refracted_angle_deg: float = 0.0,
    descending_v: bool = False,
    varying_us_offset: bool = False,
    raster_4d: bool = False,
) -> Path:
    """Create a minimal valid NDE v4.4.0 Linear PAUT .nde file with known reflector & dropout."""
    n_scan = 40
    n_beam = 16
    n_us = 512
    n_v = 3 if raster_4d else 1
    vel = 5900.0 if refracted_angle_deg < 1.0 else 3240.0
    cos_a = float(np.cos(np.deg2rad(refracted_angle_deg)))
    us_res = 25e-9  # 40 MHz -> 12.8 µs window
    base_us_offset = 1.0e-6

    v_mm_arr = np.linspace(-15.0, 15.0, n_beam)
    if descending_v:
        v_mm_arr = v_mm_arr[::-1]

    beams_json = []
    t0_per_beam = np.zeros(n_beam, dtype=np.float64)
    for b_i in range(n_beam):
        # Simulate sloped wedge where ultrasoundOffset shifts significantly per beam
        beam_us_off = (b_i * 0.25e-6) if varying_us_offset else 0.0
        t0_per_beam[b_i] = base_us_offset + beam_us_off
        beams_json.append(
            {
                "id": b_i,
                "refractedAngle": float(refracted_angle_deg),
                "skewAngle": 90.0,
                "velocity": float(vel),
                "ultrasoundOffset": float(beam_us_off),
                "vCoordinateOffset": float(v_mm_arr[b_i] * 1e-3),
                "uCoordinateOffset": 0.0,
            }
        )

    # TrueDepth target reflector at 12.0 mm across beams 4..11 at scan 15..25
    target_depth_mm = 12.0
    if raster_4d:
        amp = np.full((n_scan, n_v, n_beam, n_us), 300, dtype=np.int16)  # ~1.8% background
        status = np.ones((n_scan, n_v, n_beam), dtype=np.uint8)
    else:
        amp = np.full((n_scan, n_beam, n_us), 300, dtype=np.int16)
        status = np.ones((n_scan, n_beam), dtype=np.uint8)

    rng = np.random.default_rng(42)
    amp = (amp + rng.integers(0, 600, size=amp.shape)).astype(np.int16)

    for b_i in range(4, 12):
        # t_echo = 2 * depth / (vel * cos_a)
        t_echo_s = (2.0 * target_depth_mm * 1e-3) / (vel * cos_a)
        k_echo = int(round((t_echo_s - t0_per_beam[b_i]) / us_res))
        assert 5 < k_echo < n_us - 5
        ks = np.arange(n_us, dtype=np.float64)
        pulse = (20000.0 * np.exp(-0.5 * ((ks - k_echo) / 4.0) ** 2)).astype(np.int16)
        if raster_4d:
            amp[15:26, 1, b_i, :] = np.maximum(amp[15:26, 1, b_i, :], pulse[None, :])
        else:
            amp[15:26, b_i, :] = np.maximum(amp[15:26, b_i, :], pulse[None, :])

    # Inject encoder dropouts (hasData == 0) WITH garbage 32767 saturated values to test masking!
    if raster_4d:
        status[5, :, :] = 0
        amp[5, :, :, :] = 32767
    else:
        status[5, :] = 0
        amp[5, :, :] = 32767

    dims = [
        {"axis": "UCoordinate", "quantity": n_scan, "offset": 0.0, "resolution": 0.001},
    ]
    if raster_4d:
        dims.append({"axis": "VCoordinate", "quantity": n_v, "offset": 0.0, "resolution": 0.032})
    dims.extend(
        [
            {"axis": "Beam", "quantity": n_beam, "beams": beams_json},
            {"axis": "Ultrasound", "quantity": n_us, "offset": base_us_offset, "resolution": us_res},
        ]
    )
    status_dims = [d for d in dims if d["axis"] != "Ultrasound"]

    props = {
        "file": {
            "formatVersion": "4.4.0",
            "scenario": "Linear PAUT Test",
            "creationDate": "2026-12-25T10:00:00Z",
            "createdBy": {"applicationName": "OpenNDE Studio Test", "applicationVersion": "1.2.0"},
        }
    }
    setup = {
        "version": "4.4.0",
        "specimens": [
            {
                "id": 0,
                "plateGeometry": {"thickness": 0.025},
                "material": {"longitudinalVelocity": 5900.0, "transverseVelocity": 3240.0},
            }
        ],
        "groups": [
            {
                "id": 0,
                "name": "LIN-0" if refracted_angle_deg < 1.0 else f"LIN-{int(refracted_angle_deg)}",
                "datasets": [
                    {
                        "id": 0,
                        "path": "/Public/Groups/0/Datasets/0-AScanAmplitude",
                        "dataClass": "AScanAmplitude",
                        "dataValue": {
                            "unit": "Percent",
                            "min": 0.0,
                            "max": 32767.0,
                            "unitMin": 0.0,
                            "unitMax": 200.0,
                        },
                        "dimensions": dims,
                    },
                    {
                        "id": 1,
                        "path": "/Public/Groups/0/Datasets/1-AScanStatus",
                        "dataClass": "AScanStatus",
                        "dataValue": {
                            "unit": "Bitfield",
                            "hasDataMask": 1,
                            "saturatedMask": 2,
                            "noSynchroMask": 4,
                        },
                        "dimensions": status_dims,
                    },
                ],
                "processes": [
                    {
                        "id": 0,
                        "implementation": "Hardware",
                        "ultrasonicPhasedArray": {
                            "waveMode": "Longitudinal" if refracted_angle_deg < 1.0 else "Transverse",
                            "velocity": float(vel),
                            "gain": 24.0,
                            "rectification": "FullWave",
                            "digitizingFrequency": 40.0e6,
                            "pulseEcho": {
                                "linearFormation": {
                                    "beamRefractedAngle": float(refracted_angle_deg),
                                }
                            },
                        },
                    },
                    {
                        "id": 1,
                        "implementation": "Software",
                        "ultrasonicGates": [
                            {
                                "id": 0,
                                "name": "Gate A",
                                "geometry": "SoundPath",
                                "threshold": 20.0,
                                "thresholdPolarity": "Positive",
                                "start": float(base_us_offset),
                                "length": float(n_us * us_res),
                            }
                        ],
                    },
                ],
            }
        ],
    }

    with h5py.File(path, "w") as h5:
        h5.create_dataset("Properties", data=np.bytes_(json.dumps(props)))
        pub = h5.create_group("Public")
        pub.create_dataset("Setup", data=np.bytes_(json.dumps(setup)))
        ds_grp = h5.create_group("/Public/Groups/0/Datasets")
        ds_grp.create_dataset("0-AScanAmplitude", data=amp)
        ds_grp.create_dataset("1-AScanStatus", data=status)

    return path


def test_anisotropic_diffusion_smooths_noise_preserves_peaks_and_nan_boundaries() -> None:
    rng = np.random.default_rng(123)
    img = rng.normal(loc=10.0, scale=4.5, size=(64, 64)).astype(np.float32)
    img = np.clip(img, 0.0, 25.0)
    # Place two sharp defect peaks (one local 82%, one global 145%)
    img[20, 20] = 82.5
    img[40, 45] = 145.0
    # Add NaN fan exterior mask
    img[:8, :] = np.nan

    smoothed = anisotropic_diffusion_peak_preserving(img, n_iter=6, kappa=14.0, peak_protect_floor=15.0)

    # 1. NaN region remains strictly NaN with zero NaN leakage into valid interior
    assert np.all(np.isnan(smoothed[:8, :]))
    assert np.all(np.isfinite(smoothed[8:, :]))

    # 2. Highest global peak & sharp local peak are strictly preserved (never attenuated!)
    assert float(smoothed[40, 45]) >= 145.0 - 1e-4
    assert float(smoothed[20, 20]) >= 82.5 - 1e-4
    assert float(np.nanmax(smoothed)) == pytest.approx(float(np.nanmax(img)), abs=1e-4)

    # 3. Background noise variance is visibly smoothed (reduced by > 50%)
    bg_raw = img[10:18, 30:55]
    bg_smooth = smoothed[10:18, 30:55]
    assert float(np.var(bg_smooth)) < 0.5 * float(np.var(bg_raw))


def test_anisotropic_diffusion_preserves_bipolar_rf_peaks_and_troughs() -> None:
    rng = np.random.default_rng(7)
    rf = rng.normal(0.0, 5.0, size=(48, 48)).astype(np.float32)
    rf[15, 20] = +95.0
    rf[28, 30] = -92.0

    out = anisotropic_diffusion_peak_preserving(rf, n_iter=5, kappa=12.0, peak_protect_floor=15.0)
    assert float(out[15, 20]) >= 95.0 - 1e-4
    assert float(out[28, 30]) <= -92.0 + 1e-4


@pytest.mark.parametrize("descending_v", [False, True])
def test_linear_paut_cscan_truedepth_bscan_and_sscan(tmp_path: Path, descending_v: bool) -> None:
    nde_path = _write_synthetic_linear_paut_nde(
        tmp_path / f"linear_45_desc_{descending_v}.nde",
        refracted_angle_deg=45.0,
        descending_v=descending_v,
        varying_us_offset=True,
    )

    with NdeFileReader(nde_path) as reader:
        grp = reader.document.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None

        # 1. C-Scan MUST detect Index V (mm), NOT constant Beam Angle (45°)
        cs = compute_cscan_chunked(reader, grp, gate=grp.primary_gate)
        assert cs.secondary_axis_kind == "v_mm"
        assert cs.secondary_label == "Index V (mm)"
        assert abs(float(cs.secondary_coords[-1] - cs.secondary_coords[0])) == pytest.approx(30.0, abs=0.1)
        # Dropout row 5 MUST be NaN (garbage 32767 masked out!)
        assert np.all(np.isnan(cs.peak_amp_pct[5, :]))
        assert np.nanmax(cs.peak_amp_pct) == pytest.approx(122.1, abs=5.0)

        # 2. Merged B-Scan MUST align varying ultrasoundOffset beams onto unified TrueDepth 12.0 mm!
        bs, scan_mm, depth_mm = compute_bscan_scaled(reader, grp, merged=True)
        assert bs.shape[0] == 40
        assert np.all(np.isnan(bs[5, :]))  # Dropout row masked out -> NOT 200% garbage!
        peak_s, peak_d_idx = np.unravel_index(int(np.nanargmax(bs)), bs.shape)
        assert 15 <= peak_s <= 25
        assert depth_mm[peak_d_idx] == pytest.approx(12.0, abs=0.45)

        # 3. Linear S-Scan reconstruction uses parallel rays & places echo at W ~ 12 mm
        recon = SScanReconstructor(ds, nx=180, ny=140, thickness_mm=25.0)
        assert recon.enabled is True
        assert recon.is_sectorial is False
        s_img = recon.reconstruct(reader.read_scan_slice(ds, 20, 0))
        assert np.nanmax(s_img.image) > 100.0
        px, py = np.unravel_index(int(np.nanargmax(s_img.image)), s_img.image.shape)
        w_peak = s_img.w_min_mm + (py / max(1, s_img.image.shape[1] - 1)) * (s_img.w_max_mm - s_img.w_min_mm)
        assert w_peak == pytest.approx(12.0, abs=0.6)

    # 4. GUI check: C-Scan QRectF height MUST be ~30 mm (NOT collapsed to 0.001 mm blank white!)
    app = _get_app()
    win = OpenNdeMainWindow()
    win.resize(1280, 800)
    win.show()
    win.open_nde_file(nde_path)
    app.processEvents()

    aw = win.analysis_workspace
    rect = aw.cscan_view.img_item.mapRectToParent(aw.cscan_view.img_item.boundingRect())
    assert rect.height() == pytest.approx(30.0, abs=0.5)
    assert rect.width() == pytest.approx(39.0, abs=0.5)
    assert float(np.nanmax(aw.cscan_view.img_item.image)) > 100.0
    assert float(np.nanmax(aw.bscan_view.img_item.image)) > 100.0

    win.close()
    app.processEvents()


def test_linear_4d_raster_paut_cscan_and_cursor_mapping(tmp_path: Path) -> None:
    nde_path = _write_synthetic_linear_paut_nde(
        tmp_path / "linear_4d_raster.nde",
        refracted_angle_deg=0.0,
        varying_us_offset=False,
        raster_4d=True,
    )
    app = _get_app()
    win = OpenNdeMainWindow()
    win.show()
    win.open_nde_file(nde_path)
    app.processEvents()

    aw = win.analysis_workspace
    assert aw._cscan is not None
    assert aw._cscan.secondary_axis_kind == "v_mm"
    assert aw._cscan.peak_amp_pct.shape == (40, 3 * 16)
    assert aw._cscan.sec_to_v_idx is not None
    assert aw._cscan.sec_to_beam_idx is not None
    # Initial cursor picks the peak on v_idx == 1!
    assert aw._v_idx == 1
    assert 4 <= aw._beam_idx <= 11

    win.close()
    app.processEvents()


def test_video_smooth_toggle_preserves_raw_ascan_and_displays_peak_label() -> None:
    app = _get_app()
    set_language("vi")
    fixture = (
        Path(__file__).resolve().parent
        / "fixtures"
        / "alpha_ndt"
        / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
    )
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    win.open_nde_file(fixture)
    app.processEvents()

    aw = win.analysis_workspace

    # 1. A-Scan peak amplitude text label MUST be visible next to peak dot with exact % text
    assert aw.ascan_view.peak_label.isVisible() is True
    lbl_text = aw.ascan_view.peak_label.toPlainText().strip()
    assert lbl_text.endswith("%")
    lbl_val = float(lbl_text.rstrip("%"))
    assert lbl_val > 150.0  # Real AlphaNDT peak echo!

    # 2. Capture raw A-Scan waveform + smoothed B/C/S-Scan images (Video Smooth ON by default)
    assert win.ribbon.video_smooth_btn.isChecked() is True
    ascan_x_on, ascan_y_on = aw.ascan_view.curve.getData()
    assert ascan_x_on is not None and ascan_y_on is not None
    ascan_x_on = ascan_x_on.copy()
    ascan_y_on = ascan_y_on.copy()
    c_on = aw.cscan_view.img_item.image.copy()
    b_on = aw.bscan_view.img_item.image.copy()
    s_on = aw.sscan_view.img_item.image.copy()

    # 3. Toggle Video Smooth OFF from Display ribbon
    win.ribbon.video_smooth_btn.click()
    app.processEvents()
    assert win.ribbon.video_smooth_btn.isChecked() is False

    ascan_x_off, ascan_y_off = aw.ascan_view.curve.getData()
    c_off = aw.cscan_view.img_item.image.copy()
    b_off = aw.bscan_view.img_item.image.copy()
    s_off = aw.sscan_view.img_item.image.copy()

    # A-Scan waveform MUST remain 100% bit-for-bit unmodified!
    np.testing.assert_array_equal(ascan_x_on, ascan_x_off)
    np.testing.assert_array_equal(ascan_y_on, ascan_y_off)

    # B/C/S-Scan images MUST differ (bicubic anti-aliasing active) while preserving peak fidelity!
    assert c_on.shape != c_off.shape or not np.allclose(c_on, c_off, equal_nan=True)
    assert b_on.shape != b_off.shape or not np.allclose(b_on, b_off, equal_nan=True)
    assert s_on.shape != s_off.shape or not np.allclose(s_on, s_off, equal_nan=True)
    # Clamped Catmull-Rom with center-aligned grid preserves exact raw peaks on C-Scan & B-Scan!
    assert float(np.nanmax(c_on)) == pytest.approx(float(np.nanmax(c_off)), abs=1e-2)
    assert float(np.nanmax(b_on)) == pytest.approx(float(np.nanmax(b_off)), abs=1e-2)
    # Polar bicubic S-Scan preserves or improves peak resolution over baseline bilinear without overshoot
    assert float(np.nanmax(s_on)) >= float(np.nanmax(s_off)) - 2.0
    assert float(np.nanmin(c_on)) >= 0.0 and float(np.nanmin(b_on)) >= 0.0 and float(np.nanmin(s_on)) >= 0.0

    win.close()
    app.processEvents()


def test_bilingual_vi_en_live_switching_across_entire_ui() -> None:
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.show()
    win.load_demo_weld()
    app.processEvents()

    try:
        # Vietnamese default
        assert get_language() == "vi"
        assert win.ribbon._nav_buttons["display"].text() == "Hiển thị"
        assert "BẬT" in win.ribbon.video_smooth_btn.text()
        assert "Hợp lệ" in win.ribbon.badge_label.text()
        assert win.inspector.tabs.tabText(0) == "Thông số NDT"
        assert win.readout_strip.box_scan._hdr.text() == "VỊ TRÍ QUÉT"
        assert "Xuất File .NDE" in win.merge_workspace.btn_export.text()
        assert "Khung " in win.statusBar().currentMessage()

        # Switch live to English via top-bar language combobox
        win.ribbon.lang_combo.setCurrentIndex(1)
        app.processEvents()

        assert get_language() == "en"
        assert win.ribbon._nav_buttons["display"].text() == "Display"
        assert "ON" in win.ribbon.video_smooth_btn.text()
        assert "NDE 4.4.0 Valid" in win.ribbon.badge_label.text()
        assert win.inspector.tabs.tabText(0) == "NDT Parameters"
        assert win.readout_strip.box_scan._hdr.text() == "SCAN"
        assert "Export Merged .NDE" in win.merge_workspace.btn_export.text()
        assert win.analysis_workspace.ascan_view.plot.getAxis("bottom").labelText == ""
        assert "Amplitude" in win.analysis_workspace.ascan_view.plot.getAxis("bottom").logical_label
        assert "Frame " in win.statusBar().currentMessage()

        dlg_en = AboutDialog(win)
        assert dlg_en.tabs.tabText(0) == "Overview && VISCO"
        dlg_en.close()

        # Switch live back to Vietnamese
        win.ribbon.lang_combo.setCurrentIndex(0)
        app.processEvents()

        assert get_language() == "vi"
        assert win.ribbon._nav_buttons["display"].text() == "Hiển thị"
        assert "BẬT" in win.ribbon.video_smooth_btn.text()
        assert win.analysis_workspace.ascan_view.plot.getAxis("bottom").labelText == ""
        assert "Biên độ" in win.analysis_workspace.ascan_view.plot.getAxis("bottom").logical_label
        assert "Khung " in win.statusBar().currentMessage()
    finally:
        set_language("vi")
        win.close()
        app.processEvents()
