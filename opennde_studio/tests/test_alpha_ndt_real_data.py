"""Integration & regression tests using real-world NDE v3.3.0 .nde sample files from AlphaNDT.

Sample data attribution:
  ALPHA INSPECTION JSC (AlphaNDT)
  https://www.alpha-ndt.com/contact

Fixture:
  - LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde
    Real Evident NDE v3.3.0 (/Domain/Setup, /Domain/DataGroups/0/Datasets/0/{Amplitude,Status},
    /Applications/MXU) from OmniScan X3 / MXU 5.18.1.0, 2-inch pipe (OD=60.3 mm, T=5.54 mm),
    PAUT 7.5 MHz 16-el, 21 beams (55°–75°), 221 scan steps (0–220 mm), 624 A-Scan samples
    (ultrasoundOffset=5.38 µs, dataSampling 0..32767 -> dataValue 0..800% FSH), Gate I / A / B.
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
    scale_values,
)
from opennde_studio.dsp.merge_planner import (
    MergeMode,
    MergeSegmentConfig,
    PrivateGroupMode,
    detect_document_skew,
)
from opennde_studio.io import (
    Nde44Upgrader,
    NdeFileReader,
    NdeSchemaValidator,
)
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
from opennde_studio.ui.main_window import OpenNdeMainWindow

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "alpha_ndt"
ALPHA_SAMPLE = FIXTURE_DIR / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_alpha_ndt_v33_real_file_read_metadata_and_upgrade_to_nde44() -> None:
    assert ALPHA_SAMPLE.is_file(), f"Missing AlphaNDT real sample fixture: {ALPHA_SAMPLE}"

    with NdeFileReader(ALPHA_SAMPLE) as reader:
        doc = reader.document
        assert doc.is_legacy_v3 is True
        assert doc.detected_version == "3.3.0"
        assert doc.has_private_group is True
        assert doc.private_root_name == "/Applications"
        assert doc.properties.created_by_app_name == "MXU"
        assert doc.properties.created_by_app_version == "5.17.1.1"
        assert doc.properties.modified_by_app_version == "5.18.1.0"
        assert doc.properties.creation_date == "2025-03-14T07:28:47+07:00"

        # Specimen: 2-inch pipe (OD=60.3 mm, T=5.54 mm, V-Bevel HotPass 30°)
        assert doc.primary_specimen is not None
        assert doc.primary_specimen.geometry_type == "pipeGeometry"
        assert doc.primary_specimen.thickness == pytest.approx(0.00554, abs=1e-5)
        assert doc.primary_specimen.outer_radius == pytest.approx(0.03015, abs=1e-5)
        assert doc.primary_specimen.weld is not None
        assert doc.primary_specimen.weld.bevel_shape == "V"
        assert doc.primary_specimen.weld.hot_pass_angle == pytest.approx(30.0)

        # DataMapping migrated cleanly from v3 dataEncodings
        assert len(doc.data_mappings) == 1
        assert doc.data_mappings[0].strategy == "discreteGrid"
        assert doc.data_mappings[0].dimensions[0].quantity == 221

        # Group, datasets, dataSampling->dataValue merge, and Gate A selection (skipping Gate I!)
        assert len(doc.groups) == 1
        grp = doc.groups[0]
        assert grp.name == "GR-1"
        assert grp.modality_label == "PAUT Sectorial (55°–75°)"
        assert detect_document_skew(doc) == pytest.approx(90.0)

        ds = grp.primary_ascan_dataset
        assert ds is not None
        assert ds.path == "/Domain/DataGroups/0/Datasets/0/Amplitude"
        assert ds.hdf5_shape == (221, 21, 624)
        assert ds.data_value.min_val == pytest.approx(0.0)
        assert ds.data_value.max_val == pytest.approx(32767.0)
        assert ds.data_value.unit_min == pytest.approx(0.0)
        assert ds.data_value.unit_max == pytest.approx(800.0)

        assert grp.ascan_status_dataset is not None
        assert grp.ascan_status_dataset.path == "/Domain/DataGroups/0/Datasets/0/Status"
        assert grp.ascan_status_dataset.hdf5_shape == (221, 21)

        # Gate A must be selected as primary_gate (NOT Gate I!)
        assert grp.primary_gate is not None
        assert grp.primary_gate.name == "Gate A"
        assert grp.primary_gate.start == pytest.approx(6.16e-6)
        assert grp.primary_gate.length == pytest.approx(8.64e-6)
        assert grp.primary_gate.threshold == pytest.approx(25.0)
        assert grp.secondary_gate is not None
        assert grp.secondary_gate.name == "Gate B"

        # Strict upgrade to NDE v4.4.0 must pass JSON Schema validation 100%!
        up_props = Nde44Upgrader.upgrade_properties(doc.raw_properties, source_version=doc.detected_version)
        up_setup, notes = Nde44Upgrader.upgrade_setup(doc.raw_setup, h5_file=reader.h5)
        assert any("dataEncodings" in n for n in notes)
        assert any("paut" in n for n in notes)
        assert up_setup["groups"][0]["datasets"][0]["path"] == "/Public/Groups/0/Datasets/0-AScanAmplitude"
        val = NdeSchemaValidator.validate_all(up_props, up_setup)
        assert val.is_valid_44 is True, f"NDE 4.4.0 upgrade errors: {val.errors}"


def test_alpha_ndt_v33_dsp_gui_display_and_merge_to_nde44(tmp_path: Path) -> None:
    assert ALPHA_SAMPLE.is_file()
    app = _get_app()

    # 1. Verify DSP signal scaling, C-Scan, B-Scan, S-Scan, and Gate A readout
    with NdeFileReader(ALPHA_SAMPLE) as reader:
        doc = reader.document
        grp = doc.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None
        gate_a = grp.primary_gate
        assert gate_a is not None

        cscan = compute_cscan_chunked(reader, grp, gate=gate_a)
        assert cscan.peak_amp_pct.shape == (221, 21)
        assert np.nanmax(cscan.peak_amp_pct) == pytest.approx(352.62, abs=1.0)
        assert int(np.sum(cscan.peak_amp_pct > 25.0)) > 500

        bscan, scan_mm, depth_mm = compute_bscan_scaled(reader, grp, merged=True)
        assert bscan.shape == (221, 624)
        assert scan_mm[0] == pytest.approx(0.0)
        assert scan_mm[-1] == pytest.approx(220.0)
        assert depth_mm[0] > 2.0 and depth_mm[-1] > depth_mm[0]
        assert float(np.nanmax(bscan)) == pytest.approx(352.62, abs=1.0)

        best_s, best_b = np.unravel_index(int(np.nanargmax(cscan.peak_amp_pct)), cscan.peak_amp_pct.shape)
        raw_slice = reader.read_scan_slice(ds, int(best_s), 0)
        recon = SScanReconstructor(ds, nx=240, ny=180, thickness_mm=5.54)
        s_img = recon.reconstruct(raw_slice)
        assert np.nanmax(s_img.image) > 100.0

        ascan_pct = scale_values(raw_slice[int(best_b)], ds.data_value)
        beam = ds.beam_dimension.beams[int(best_b)]
        ro = compute_gate_readout(
            ascan_pct,
            ds.ultrasound_dimension.offset,
            ds.ultrasound_dimension.resolution,
            beam.velocity,
            scan_mm=float(scan_mm[int(best_s)]),
            index_mm=0.0,
            thickness_mm=5.54,
            beam=beam,
            gate=gate_a,
            beam_idx=int(best_b),
        )
        assert ro.amp_pct > 150.0
        assert 0.0 <= ro.da1_mm <= 5.54

    # 2. Verify full GUI open & OmniPC 4-pane white-BG rendering
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    win.open_nde_file(ALPHA_SAMPLE)
    app.processEvents()

    aw = win.analysis_workspace
    assert aw._doc is not None
    assert "3.3.0" in win.ribbon.badge_label.text()
    assert win.inspector.tree.topLevelItemCount() == 5
    ax, ay = aw.ascan_view.curve.getData()
    assert ax is not None and ay is not None and len(ax) == 624
    assert float(np.nanmax(ax)) > 150.0
    assert aw.cscan_view.img_item.image is not None and aw.cscan_view.img_item.image.size > 0
    assert aw.bscan_view.img_item.image is not None and aw.bscan_view.img_item.image.size > 0
    assert aw.sscan_view.img_item.image is not None and aw.sscan_view.img_item.image.size > 0

    # 3. Verify merging v3.3.0 file into a strict, bit-exact NDE v4.4.0 Dual-Sided file!
    out_path = tmp_path / "AlphaNDT_DualSided_NDE44.nde"
    cfgs = [
        MergeSegmentConfig(file_path=ALPHA_SAMPLE, scan_offset_mm=0.0, skew_angle_deg=90.0),
        MergeSegmentConfig(file_path=ALPHA_SAMPLE, scan_offset_mm=0.0, skew_angle_deg=270.0),
    ]
    res = Hdf5ChunkedMerger.merge(
        cfgs,
        out_path,
        MergeExportOptions(
            merge_mode=MergeMode.AUTO_BY_SKEW,
            private_mode=PrivateGroupMode.CLEAN_NDE_44,
        ),
    )
    assert res.validation.is_valid_44 is True, res.validation.errors
    assert res.groups_merged == 2

    with h5py.File(ALPHA_SAMPLE, "r") as src_h5, h5py.File(out_path, "r") as dst_h5:
        src_amp = src_h5["/Domain/DataGroups/0/Datasets/0/Amplitude"][:]
        dst_amp0 = dst_h5["/Public/Groups/0/Datasets/0-AScanAmplitude"][:]
        dst_amp1 = dst_h5["/Public/Groups/1/Datasets/0-AScanAmplitude"][:]
        np.testing.assert_array_equal(dst_amp0, src_amp)
        np.testing.assert_array_equal(dst_amp1, src_amp)

    # Open the upgraded/merged NDE v4.4.0 file back in GUI
    win.open_nde_file(out_path)
    app.processEvents()
    badge_txt = win.ribbon.badge_label.text()
    assert "NDE 4.4.0 Valid" in badge_txt or "NDE 4.4.0 Hợp lệ" in badge_txt
    assert "DUAL-SIDED" in win.ribbon.group_combo.itemText(0)

    win.close()
    app.processEvents()
