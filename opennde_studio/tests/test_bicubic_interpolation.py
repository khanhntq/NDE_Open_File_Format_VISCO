"""Unit & GUI tests for Fast Bicubic B-Spline (Sigg & Hadwiger) and 4-neighbor Clamped Catmull-Rom."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp import (
    SMOOTH_MODEL_BSPLINE,
    SMOOTH_MODEL_CATMULL_ROM,
    SScanReconstructor,
    catmull_rom_weights,
    compute_viewport_resample_grid,
    resample_2d_bicubic,
    sample_2d_curvilinear_bicubic,
    sigg_hadwiger_weights,
)
from opennde_studio.i18n import set_language
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import (
    BeamInfo,
    DatasetInfo,
    DataValueInfo,
    DimensionInfo,
)
from opennde_studio.ui.main_window import OpenNdeMainWindow
from opennde_studio.ui.settings_dialog import SettingsDialog

ALPHA_FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _reference_16tap_bspline(src: np.ndarray, uu: np.ndarray, vv: np.ndarray) -> np.ndarray:
    """Direct 16-tap uniform cubic B-spline reference with clamp-to-edge boundaries."""
    nx, ny = src.shape
    uc = np.clip(uu, 0.0, float(nx - 1))
    vc = np.clip(vv, 0.0, float(ny - 1))
    i0 = np.floor(uc).astype(np.int32)
    j0 = np.floor(vc).astype(np.int32)
    au = uc - i0
    av = vc - j0

    def _basis(a: np.ndarray) -> list[np.ndarray]:
        a2 = a * a
        a3 = a2 * a
        return [
            (1.0 - a) ** 3 / 6.0,
            (3.0 * a3 - 6.0 * a2 + 4.0) / 6.0,
            (-3.0 * a3 + 3.0 * a2 + 3.0 * a + 1.0) / 6.0,
            a3 / 6.0,
        ]

    wu = _basis(au)
    wv = _basis(av)
    acc = np.zeros(uc.shape, dtype=np.float64)
    for du, w_u in zip((-1, 0, 1, 2), wu):
        iu = np.clip(i0 + du, 0, nx - 1)
        for dv, w_v in zip((-1, 0, 1, 2), wv):
            iv = np.clip(j0 + dv, 0, ny - 1)
            acc += w_u * w_v * src[iu, iv]
    return acc.astype(np.float32)


def test_sigg_hadwiger_weights_and_exact_16tap_bspline_equivalence() -> None:
    alpha = np.linspace(0.0, 1.0, 101)
    g0, g1, h0, h1 = sigg_hadwiger_weights(alpha)
    np.testing.assert_allclose(g0 + g1, 1.0, atol=1e-12)
    assert float(g0.min()) >= (1.0 / 6.0) - 1e-12
    assert float(g1.min()) >= (1.0 / 6.0) - 1e-12
    assert float(h0.min()) >= -1.0 - 1e-12 and float(h0.max()) <= 0.0 + 1e-12
    assert float(h1.min()) >= 1.0 - 1e-12 and float(h1.max()) <= 2.0 + 1e-12

    rng = np.random.default_rng(7)
    src = rng.uniform(0.0, 250.0, size=(28, 24)).astype(np.float32)

    # 1. Separable 2D grid equivalence (including boundary samples u=0, nx-1)
    u = np.linspace(0.0, 27.0, 137)
    v = np.linspace(0.0, 23.0, 119)
    UU, VV = np.meshgrid(u, v, indexing="ij")
    ref_sep = _reference_16tap_bspline(src, UU, VV)
    got_sep = resample_2d_bicubic(src, u, v, method=SMOOTH_MODEL_BSPLINE)
    np.testing.assert_allclose(got_sep, ref_sep, atol=1e-4)

    # 2. Arbitrary curvilinear 4-bilinear-fetch equivalence
    uu = rng.uniform(0.0, 27.0, size=(90, 90))
    vv = rng.uniform(0.0, 23.0, size=(90, 90))
    ref_curv = _reference_16tap_bspline(src, uu, vv)
    got_curv = sample_2d_curvilinear_bicubic(src, uu, vv, method=SMOOTH_MODEL_BSPLINE)
    np.testing.assert_allclose(got_curv, ref_curv, atol=1e-4)

    # 3. Convex-hull zero-overshoot property
    assert float(got_sep.min()) >= float(src.min()) - 1e-4
    assert float(got_sep.max()) <= float(src.max()) + 1e-4


def test_catmull_rom_clamped_preserves_peaks_and_blocks_ringing_halos() -> None:
    alpha = np.linspace(0.0, 1.0, 51)
    c0, c1, c2, c3 = catmull_rom_weights(alpha)
    np.testing.assert_allclose(c0 + c1 + c2 + c3, 1.0, atol=1e-12)
    assert (c0[0], c1[0], c2[0], c3[0]) == pytest.approx((0.0, 1.0, 0.0, 0.0))

    # Harsh 0% -> 350% step edge + isolated 280% single-sample spike
    img = np.zeros((24, 24), dtype=np.float32)
    img[6:12, 6:12] = 350.0
    img[17, 17] = 280.0

    # Upsample 8x hitting every integer sample center exactly
    u = np.linspace(0.0, 23.0, 23 * 8 + 1)
    v = np.linspace(0.0, 23.0, 23 * 8 + 1)
    out = resample_2d_bicubic(img, u, v, method=SMOOTH_MODEL_CATMULL_ROM)

    # Strict 4-neighbor clamp: ZERO negative undershoot (halo) and ZERO overshoot > 350%
    assert float(out.min()) >= 0.0
    assert float(out.max()) <= 350.0
    # Exact vertex interpolation: every raw sample including isolated 280% spike preserved!
    np.testing.assert_allclose(out[::8, ::8], img, atol=1e-4)
    assert float(out[17 * 8, 17 * 8]) == pytest.approx(280.0, abs=1e-4)

    # Curvilinear path obeys identical 4-neighbor clamp
    UU, VV = np.meshgrid(u, v, indexing="ij")
    out_curv = sample_2d_curvilinear_bicubic(img, UU, VV, method=SMOOTH_MODEL_CATMULL_ROM)
    np.testing.assert_allclose(out_curv, out, atol=1e-4)
    assert float(out_curv.min()) >= 0.0 and float(out_curv.max()) <= 350.0

    # Signed bipolar RF signal (-90% .. +90%) also clamped symmetrically without overshoot
    rf = np.zeros((16, 16), dtype=np.float32)
    rf[4:8, 4:8] = 90.0
    rf[8:12, 4:8] = -90.0
    u_rf = np.linspace(0.0, 15.0, 121)
    v_rf = np.linspace(0.0, 15.0, 121)
    out_rf = resample_2d_bicubic(rf, u_rf, v_rf, method=SMOOTH_MODEL_CATMULL_ROM)
    assert float(out_rf.min()) >= -90.0 - 1e-4
    assert float(out_rf.max()) <= 90.0 + 1e-4


def test_bicubic_models_preserve_nan_dropouts_without_border_darkening() -> None:
    img = np.full((24, 20), 150.0, dtype=np.float32)
    img[:6, :] = np.nan  # Dropout strip

    u = np.linspace(0.0, 23.0, 116)
    v = np.linspace(0.0, 19.0, 96)
    for model in (SMOOTH_MODEL_CATMULL_ROM, SMOOTH_MODEL_BSPLINE):
        out = resample_2d_bicubic(img, u, v, method=model)
        # Dropout zone (u < 5.5) stays strictly NaN
        assert np.all(np.isnan(out[u < 5.49, :]))
        # Valid region (u > 5.51) stays finite AND bright (zero darkening from NaN zero-fill!)
        valid_zone = out[u > 5.51, :]
        assert np.all(np.isfinite(valid_zone))
        np.testing.assert_allclose(valid_zone, 150.0, atol=1e-3)


def test_polar_sscan_viewport_bicubic_with_varying_per_beam_wedge_delays() -> None:
    """Verify polar-domain bicubic reconstruction stays accurate when each beam has a distinct ultrasoundOffset."""
    n_beams = 15
    n_samples = 240
    vel = 3240.0
    us_res = 20.0e-9
    us_offset = 0.0
    angles = np.linspace(45.0, 73.0, n_beams)

    # Deliberately vary per-beam wedge delay ultrasoundOffset by 0.25 µs per beam!
    beams = [
        BeamInfo(
            beam_id=i,
            velocity=vel,
            skew_angle=90.0,
            refracted_angle=float(ang),
            u_offset=0.0,
            v_offset=0.0,
            ultrasound_offset=float(i * 0.25e-6),
        )
        for i, ang in enumerate(angles)
    ]
    ds = DatasetInfo(
        dataset_id=0,
        data_class="AScanAmplitude",
        path="/Public/Groups/0/Datasets/0-AScanAmplitude",
        data_value=DataValueInfo(unit="Percent", min_val=0.0, max_val=200.0, unit_min=0.0, unit_max=200.0),
        dimensions=[
            DimensionInfo(axis="Beam", quantity=n_beams, beams=beams),
            DimensionInfo(axis="Ultrasound", quantity=n_samples, offset=us_offset, resolution=us_res),
        ],
    )

    # Inject a bright constant-radius reflector at R = 10.0 mm across all beams
    raw = np.zeros((n_beams, n_samples), dtype=np.float32)
    r_target_mm = 10.0
    t_target = 2.0 * (r_target_mm / 1000.0) / vel
    for i, b in enumerate(beams):
        s_center = (t_target - (us_offset + b.ultrasound_offset)) / us_res
        s_idx = np.arange(n_samples, dtype=np.float64)
        raw[i, :] = 160.0 * np.exp(-0.5 * ((s_idx - s_center) / 2.2) ** 2)

    recon = SScanReconstructor(ds, nx=240, ny=180, thickness_mm=12.0)
    assert recon._uniform_vel_t0 is False

    # Deep zoom right onto the R = 10 mm arc around 59 deg (V ~ 8.6 mm, W ~ 5.1 mm)
    zoom_bounds = (6.5, 10.5, 3.5, 7.0)
    for model in (SMOOTH_MODEL_CATMULL_ROM, SMOOTH_MODEL_BSPLINE):
        im = recon.reconstruct_viewport(raw, bounds_mm=zoom_bounds, nx=200, ny=180, method=model)
        assert im.image.shape == (200, 180)
        assert float(np.nanmin(im.image)) >= 0.0
        assert float(np.nanmax(im.image)) <= float(raw.max()) + 1e-3
        assert float(np.nanmax(im.image)) > 140.0


def test_viewport_resample_grid_exact_full_bounds_and_deep_zoom_crop() -> None:
    full = (0.0, 220.0, 55.0, 75.0)
    # Full view: odd integer multiplier hits exact sample centers & full bounds
    grid_full = compute_viewport_resample_grid(full, None, (221, 21), (600, 300))
    assert grid_full is not None
    u_f, v_f, sub_f = grid_full
    assert sub_f == full
    assert u_f.size % 221 == 0 and (u_f.size // 221) % 2 == 1
    assert v_f.size % 21 == 0 and (v_f.size // 21) % 2 == 1

    # 10x Deep zoom: crops to visible window and allocates full screen pixel density!
    grid_z = compute_viewport_resample_grid(full, (80.0, 92.0, 62.0, 66.0), (221, 21), (600, 300))
    assert grid_z is not None
    u_z, v_z, sub_z = grid_z
    assert sub_z[1] - sub_z[0] < 15.0
    assert sub_z[3] - sub_z[2] < 5.0
    assert u_z.size >= 500
    assert v_z.size >= 250


def test_deep_zoom_viewport_resampling_model_switching_and_settings_dialog() -> None:
    app = _get_app()
    set_language("vi")
    assert ALPHA_FIXTURE.is_file()

    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    win.open_nde_file(ALPHA_FIXTURE)
    app.processEvents()

    try:
        aw = win.analysis_workspace

        # Default: Video Smooth ON with Catmull-Rom (4-pt Clamp)
        assert win.ribbon.video_smooth_btn.isChecked() is True
        assert win.ribbon.smooth_model_combo.currentData() == SMOOTH_MODEL_CATMULL_ROM
        assert "[CR]" in aw.cscan_view.title_label.text()
        assert "[CR]" in aw.bscan_view.title_label.text()
        assert "[CR]" in aw.sscan_view.title_label.text()

        # Snapshot raw A-Scan waveform
        ax_cr, ay_cr = aw.ascan_view.curve.getData()
        ax_cr, ay_cr = ax_cr.copy(), ay_cr.copy()

        # Capture full-bounds extents before deep zoom
        b_full_h = aw.bscan_view.img_item.mapRectToParent(aw.bscan_view.img_item.boundingRect()).height()

        # Deep 10x zoom right onto the 352.6% flaw across C-Scan & S-Scan (linking B-Scan X & PA-Y!)
        aw.cscan_view.plot.setXRange(76.0, 94.0, padding=0.0)
        aw.cscan_view.plot.setYRange(60.0, 68.0, padding=0.0)
        aw.sscan_view.plot.setXRange(-5.0, 3.0, padding=0.0)
        aw.sscan_view.plot.setYRange(3.5, 7.0, padding=0.0)
        app.processEvents()
        aw.flush_viewport_resamples()
        app.processEvents()

        c_rect = aw.cscan_view.img_item.mapRectToParent(aw.cscan_view.img_item.boundingRect())
        b_rect = aw.bscan_view.img_item.mapRectToParent(aw.bscan_view.img_item.boundingRect())
        s_rect = aw.sscan_view.img_item.mapRectToParent(aw.sscan_view.img_item.boundingRect())
        assert c_rect.width() < 25.0 and aw.cscan_view.img_item.image.shape[0] >= 128
        assert b_rect.width() < 25.0 and b_rect.height() < 0.65 * b_full_h and aw.bscan_view.img_item.image.shape[1] >= 128
        assert s_rect.width() < 15.0 and aw.sscan_view.img_item.image.shape[0] >= 160

        c_cr_zoom = aw.cscan_view.img_item.image.copy()
        b_cr_zoom = aw.bscan_view.img_item.image.copy()
        s_cr_zoom = aw.sscan_view.img_item.image.copy()

        # Switch live to Fast Bicubic B-Spline (Sigg & Hadwiger) from Display ribbon
        win.ribbon.smooth_model_combo.setCurrentIndex(1)
        aw.flush_viewport_resamples()
        app.processEvents()
        assert win.ribbon.smooth_model_combo.currentData() == SMOOTH_MODEL_BSPLINE
        assert "[BS]" in aw.cscan_view.title_label.text()
        assert "[BS]" in aw.bscan_view.title_label.text()
        assert "[BS]" in aw.sscan_view.title_label.text()

        c_bs_zoom = aw.cscan_view.img_item.image.copy()
        b_bs_zoom = aw.bscan_view.img_item.image.copy()
        s_bs_zoom = aw.sscan_view.img_item.image.copy()
        assert c_cr_zoom.shape == c_bs_zoom.shape and not np.allclose(c_cr_zoom, c_bs_zoom, equal_nan=True)
        assert b_cr_zoom.shape == b_bs_zoom.shape and not np.allclose(b_cr_zoom, b_bs_zoom, equal_nan=True)
        assert s_cr_zoom.shape == s_bs_zoom.shape and not np.allclose(s_cr_zoom, s_bs_zoom, equal_nan=True)

        # A-Scan remains 100% bit-identical under B-Spline!
        ax_bs, ay_bs = aw.ascan_view.curve.getData()
        np.testing.assert_array_equal(ax_cr, ax_bs)
        np.testing.assert_array_equal(ay_cr, ay_bs)

        # SettingsDialog reflects current state and switches cleanly back to Catmull-Rom
        dlg = SettingsDialog(
            video_smooth_enabled=win._video_smooth_enabled,
            smooth_model=win._smooth_model,
            parent=win,
        )
        assert dlg.selected_video_smooth() is True
        assert dlg.selected_smooth_model() == SMOOTH_MODEL_BSPLINE
        dlg.radio_cr.setChecked(True)
        assert dlg.selected_smooth_model() == SMOOTH_MODEL_CATMULL_ROM
        dlg.close()

        # Bilingual EN retranslation of Settings button & smooth model combo
        win.ribbon.lang_combo.setCurrentIndex(1)
        app.processEvents()
        assert win.ribbon.settings_btn.text() == "Settings"
        assert "4-pt Clamp" in win.ribbon.smooth_model_combo.itemText(0)
        assert "Sigg–Hadwiger" in win.ribbon.smooth_model_combo.itemText(1)

        # Quick toggle Video Smooth OFF restores full raw bounds & keeps A-Scan bit-identical
        win.ribbon.video_smooth_btn.click()
        app.processEvents()
        assert win.ribbon.video_smooth_btn.isChecked() is False
        assert "[" not in aw.bscan_view.title_label.text()
        ax_off, ay_off = aw.ascan_view.curve.getData()
        np.testing.assert_array_equal(ax_cr, ax_off)
        np.testing.assert_array_equal(ay_cr, ay_off)
    finally:
        set_language("vi")
        win.close()
        app.processEvents()
