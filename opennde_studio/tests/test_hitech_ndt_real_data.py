"""Integration tests using real-world OmniScan X3 / OmniPC .nde sample files from Hitech NDT.

Sample data attribution:
  High Technology Nondestructive Testing Service Co., Ltd. (HITECH NDT)
  https://hitechndt.vn/vi/trang-chu/

Fixtures:
  - W09-J01-OCR431.nde       (NDE v4.0.0, PAUT 7.5 MHz 16-el, 45°–75°, 2.6 mm V-weld, Skew 90°)
  - W09-J04-OCS431_sk270.nde (NDE v4.0.0, opposite-side scan tagged _sk270, internal metadata 90°)
"""

from __future__ import annotations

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
    compute_bscan_scaled,
    compute_cscan_chunked,
    compute_gate_readout,
    compute_weld_overlay,
    scale_values,
)
from opennde_studio.dsp.merge_planner import (
    MergeMode,
    MergeSegmentConfig,
    PrivateGroupMode,
    UnifiedCoordinatePlanner,
    detect_document_skew,
    suggest_skew_from_filename,
)
from opennde_studio.io import (
    Nde44Upgrader,
    NdeFileReader,
    NdeSchemaValidator,
)
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
from opennde_studio.ui.main_window import OpenNdeMainWindow

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "hitech_ndt"
FILE_SIDE_A = FIXTURE_DIR / "W09-J01-OCR431.nde"
FILE_SIDE_B = FIXTURE_DIR / "W09-J04-OCS431_sk270.nde"


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


@pytest.mark.parametrize("sample_path", [FILE_SIDE_A, FILE_SIDE_B])
def test_hitech_ndt_real_file_read_and_upgrade_to_nde44(sample_path: Path) -> None:
    assert sample_path.is_file(), f"Missing Hitech NDT real sample fixture: {sample_path}"

    with NdeFileReader(sample_path) as reader:
        doc = reader.document
        assert doc.detected_version == "4.0.0"
        assert doc.has_private_group is True
        assert doc.private_root_name == "/Private"
        assert len(doc.groups) == 1
        assert doc.primary_specimen is not None
        assert doc.primary_specimen.thickness == pytest.approx(0.0026, abs=1e-5)
        assert doc.primary_specimen.weld is not None
        assert doc.primary_specimen.weld.bevel_shape == "V"
        assert detect_document_skew(doc) == pytest.approx(90.0)

        grp = doc.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None
        assert ds.hdf5_shape == (151, 31, 568)
        assert ds.data_value.unit_max == pytest.approx(200.0)
        assert ds.beam_dimension is not None
        assert len(ds.beam_dimension.beams) == 31
        assert ds.beam_dimension.beams[0].ultrasound_offset == pytest.approx(5.54e-6, abs=1e-9)

        # Native Gate A uses per-beam TrueDepth starts/lengths
        assert len(grp.gates) >= 1
        g0 = grp.gates[0]
        assert g0.geometry == "TrueDepth"
        assert len(g0.starts) == 31
        assert len(g0.lengths) == 31

        # Raw NDE 4.0.0 has empty createdByAppName -> upgrader normalizes to strictly valid NDE 4.4.0
        up_props = Nde44Upgrader.upgrade_properties(doc.raw_properties, source_version=doc.detected_version)
        up_setup, _ = Nde44Upgrader.upgrade_setup(doc.raw_setup, h5_file=reader.h5)
        report = NdeSchemaValidator.validate_all(up_props, up_setup, h5_file=reader.h5)
        assert report.is_valid_44 is True, report.errors
        assert up_props["file"]["formatVersion"] == "4.4.0"
        assert up_props["file"]["modifiedByAppCompany"] == "VISCO"


def test_hitech_ndt_truedepth_gate_ultrasound_offset_and_sscan_dsp() -> None:
    with NdeFileReader(FILE_SIDE_A) as reader:
        doc = reader.document
        grp = doc.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None and ds.ultrasound_dimension is not None and ds.beam_dimension is not None

        # Per-beam TrueDepth C-Scan must detect the real >100% weld echo (not collapse to sample 0!)
        cs = compute_cscan_chunked(reader, grp, gate=grp.gates[0])
        assert cs.peak_amp_pct.shape == (151, 31)
        assert float(np.nanmax(cs.peak_amp_pct)) > 100.0
        assert float(np.nanmin(cs.peak_tof_us)) >= 5.539

        # Verify readout at C-Scan maximum uses positive beam.ultrasound_offset (TOF >= 5.54 µs, DA1 inside 2.6 mm)
        best_s, best_b = np.unravel_index(int(np.nanargmax(cs.peak_amp_pct)), cs.peak_amp_pct.shape)
        raw_slice = reader.read_scan_slice(ds, int(best_s))
        beam = ds.beam_dimension.beams[int(best_b)]
        ascan_pct = scale_values(raw_slice[int(best_b)], ds.data_value)
        ro = compute_gate_readout(
            ascan_pct,
            ds.ultrasound_dimension.offset,
            ds.ultrasound_dimension.resolution,
            beam.velocity,
            scan_mm=float(best_s),
            index_mm=0.0,
            thickness_mm=doc.primary_specimen.thickness * 1000.0,
            beam=beam,
            gate=grp.gates[0],
            beam_idx=int(best_b),
        )
        assert ro.amp_pct > 100.0
        assert ro.tof_us > 5.54
        assert ro.pa1_mm > 8.9
        assert 0.0 <= ro.da1_mm <= 2.65
        assert ro.sa1_mm > 8.0

        # S-Scan must span across weld centerline (v=0) and preserve strong indication
        recon = SScanReconstructor(ds, nx=240, ny=180, thickness_mm=2.6)
        assert recon.v_min_mm < 0.0 < recon.v_max_mm
        assert recon.w_max_mm < 25.0  # Properly fitted to thin-wall 2.6 mm geometry (not wasted 30 mm floor)
        sscan = recon.reconstruct(raw_slice)
        assert float(np.nanmax(sscan.image)) > 90.0

        # B-Scan depth axis starts cleanly above 0 mm due to beam.ultrasound_offset = 5.54 µs
        _, s_mm, d_mm = compute_bscan_scaled(reader, grp, beam_index=int(best_b), merged=True)
        assert s_mm[-1] == pytest.approx(150.0)
        assert d_mm[0] > 1.5

        # Weld overlay produces realistic 2.6 mm skip lines (1T, 2T, 3T, 4T)
        ov = compute_weld_overlay(doc.primary_specimen, max_depth_mm=recon.w_max_mm)
        assert ov.thickness_mm == pytest.approx(2.6)
        assert len(ov.skip_depths_mm) == 4


def test_hitech_ndt_dual_sided_90_270_same_start_merge_bit_exact(tmp_path: Path) -> None:
    assert suggest_skew_from_filename(FILE_SIDE_A) is None
    assert suggest_skew_from_filename(FILE_SIDE_B) == 270.0

    cfgs = [
        MergeSegmentConfig(file_path=FILE_SIDE_A, scan_offset_mm=0.0, skew_angle_deg=90.0, original_skew_deg=90.0),
        MergeSegmentConfig(file_path=FILE_SIDE_B, scan_offset_mm=0.0, skew_angle_deg=270.0, original_skew_deg=90.0),
    ]
    out_path = tmp_path / "HitechNDT_W09_DualSided_90_270_NDE44.nde"
    res = Hdf5ChunkedMerger.merge(
        cfgs,
        out_path,
        MergeExportOptions(
            merge_mode=MergeMode.AUTO_BY_SKEW,
            private_mode=PrivateGroupMode.PRESERVE_PRIMARY_PRIVATE,
        ),
    )

    assert res.groups_merged == 2
    assert res.datasets_merged == 4
    assert res.preserved_private is True

    with (
        NdeFileReader(FILE_SIDE_A) as r1,
        NdeFileReader(FILE_SIDE_B) as r2,
        NdeFileReader(out_path) as rm,
    ):
        mdoc = rm.document
        assert mdoc.detected_version == "4.4.0"
        assert mdoc.validation.is_valid_44 is True, mdoc.validation.errors
        assert mdoc.has_private_group is True
        assert "Private/MXU" in rm.h5
        assert len(mdoc.groups) == 2

        g1, g2 = mdoc.groups[0], mdoc.groups[1]
        ds1, ds2 = g1.primary_ascan_dataset, g2.primary_ascan_dataset
        assert ds1 is not None and ds2 is not None
        assert ds1.beam_dimension is not None and ds2.beam_dimension is not None

        # GR-1 keeps 90° and negative V offset; GR-2 flips to 270° and mirrored positive V offset
        b1_0 = ds1.beam_dimension.beams[0]
        b2_0 = ds2.beam_dimension.beams[0]
        assert b1_0.skew_angle == pytest.approx(90.0)
        assert b2_0.skew_angle == pytest.approx(270.0)
        assert b1_0.v_offset < 0.0
        assert b2_0.v_offset == pytest.approx(-b1_0.v_offset, abs=1e-6)

        # Bit-exact int16 A-Scan preservation for both sides
        orig_a = r1.h5[r1.document.groups[0].primary_ascan_dataset.path][:]
        orig_b = r2.h5[r2.document.groups[0].primary_ascan_dataset.path][:]
        merged_a = rm.h5[ds1.path][:]
        merged_b = rm.h5[ds2.path][:]
        assert np.array_equal(merged_a, orig_a)
        assert np.array_equal(merged_b, orig_b)


def test_hitech_ndt_sequential_end_to_end_merge_clean_nde44(tmp_path: Path) -> None:
    cfgs = [
        MergeSegmentConfig(file_path=FILE_SIDE_A, scan_offset_mm=0.0, skew_angle_deg=90.0, original_skew_deg=90.0),
        MergeSegmentConfig(file_path=FILE_SIDE_B, scan_offset_mm=151.0, skew_angle_deg=90.0, original_skew_deg=90.0),
    ]
    out_path = tmp_path / "HitechNDT_W09_Sequential_Clean_NDE44.nde"
    res = Hdf5ChunkedMerger.merge(
        cfgs,
        out_path,
        MergeExportOptions(
            merge_mode=MergeMode.AUTO_BY_SKEW,
            private_mode=PrivateGroupMode.CLEAN_NDE_44,
        ),
    )
    assert res.groups_merged == 1
    assert res.preserved_private is False

    with (
        NdeFileReader(FILE_SIDE_A) as r1,
        NdeFileReader(FILE_SIDE_B) as r2,
        NdeFileReader(out_path) as rm,
    ):
        mdoc = rm.document
        assert mdoc.validation.is_valid_44 is True, mdoc.validation.errors
        assert mdoc.has_private_group is False
        ds = mdoc.groups[0].primary_ascan_dataset
        assert ds is not None and ds.scan_dimension is not None
        assert ds.scan_dimension.quantity == 302

        merged = rm.h5[ds.path][:]
        assert np.array_equal(merged[:151], r1.h5[r1.document.groups[0].primary_ascan_dataset.path][:])
        assert np.array_equal(merged[151:], r2.h5[r2.document.groups[0].primary_ascan_dataset.path][:])


def test_hitech_ndt_real_gui_merge_and_dual_sided_analysis(tmp_path: Path) -> None:
    app = _get_app()
    win = OpenNdeMainWindow()
    win.show()

    # Load both real Hitech NDT files into MergeWorkspace -> auto Same-Start + Skew 90° & 270° hint
    win.ribbon.switch_to_merge_tab()
    win.merge_workspace.add_files([FILE_SIDE_A, FILE_SIDE_B])
    app.processEvents()

    assert win.merge_workspace.table.rowCount() == 2
    assert win.merge_workspace._configs[0].scan_offset_mm == 0.0
    assert win.merge_workspace._configs[1].scan_offset_mm == 0.0
    assert win.merge_workspace._configs[0].effective_skew_deg == 90.0
    assert win.merge_workspace._configs[1].effective_skew_deg == 270.0
    assert win.merge_workspace._configs[1].flips_v_coordinate is True
    assert win.merge_workspace.btn_export.isEnabled() is True

    # Export Dual-Sided NDE 4.4.0 & open in AnalysisWorkspace
    merged = tmp_path / "HitechNDT_GUI_DualSided.nde"
    Hdf5ChunkedMerger.merge(
        win.merge_workspace._configs,
        merged,
        MergeExportOptions(merge_mode=MergeMode.AUTO_BY_SKEW),
    )
    win.open_nde_file(merged)
    win.ribbon.switch_to_analysis_tab()
    app.processEvents()

    assert "DUAL-SIDED (90° + 270°)" in win.ribbon.group_combo.currentText()
    badge_txt = win.ribbon.badge_label.text()
    assert "NDE 4.4.0 Valid" in badge_txt or "NDE 4.4.0 Hợp lệ" in badge_txt
    # Dominant indication at Scan 148 mm comes from Skew 270° (GR-2) with >100% peak!
    assert "106.9%" in win.statusBar().currentMessage() or "106.8%" in win.statusBar().currentMessage()
    assert "Skew 270°" in win.statusBar().currentMessage()

    win.close()
    app.processEvents()
