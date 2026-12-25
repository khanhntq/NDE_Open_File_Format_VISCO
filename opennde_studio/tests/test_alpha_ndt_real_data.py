"""Integration & regression tests using real-world .nde sample files from AlphaNDT.

Sample data attribution:
  ALPHA INSPECTION JSC (AlphaNDT)
  https://www.alpha-ndt.com/contact
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp import (
    SScanReconstructor,
    compute_bscan_scaled,
    compute_cscan_chunked,
)
from opennde_studio.io import (
    Nde44Upgrader,
    NdeFileReader,
    NdeSchemaValidator,
)
from opennde_studio.ui.main_window import OpenNdeMainWindow

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "alpha_ndt"


def _discover_alpha_ndt_files() -> list[Path]:
    if not FIXTURE_DIR.is_dir():
        return []
    files = sorted(
        p for p in FIXTURE_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".nde", ".h5"}
    )
    return files


def _get_app() -> QApplication:
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_alpha_ndt_real_files_read_and_upgrade_to_nde44() -> None:
    files = _discover_alpha_ndt_files()
    if not files:
        pytest.skip("No AlphaNDT .nde fixture uploaded yet under tests/fixtures/alpha_ndt/")

    for sample_path in files:
        with NdeFileReader(sample_path) as reader:
            doc = reader.document
            assert len(doc.groups) >= 1, f"{sample_path.name}: no groups parsed from setup JSON"

            upgraded_props, upgraded_setup = Nde44Upgrader.upgrade(doc.raw_properties, doc.raw_setup)
            val = NdeSchemaValidator.validate_all(upgraded_props, upgraded_setup)
            assert val.is_valid_44, f"{sample_path.name}: NDE 4.4.0 upgrade errors: {val.errors}"


def test_alpha_ndt_real_files_dsp_and_gui_display() -> None:
    files = _discover_alpha_ndt_files()
    if not files:
        pytest.skip("No AlphaNDT .nde fixture uploaded yet under tests/fixtures/alpha_ndt/")

    app = _get_app()
    for sample_path in files:
        with NdeFileReader(sample_path) as reader:
            doc = reader.document
            displayed_any_group = False
            for grp in doc.groups:
                ds = grp.primary_ascan_dataset
                if ds is None:
                    continue
                displayed_any_group = True
                gate_a = grp.gates[0] if grp.gates else None
                cscan = compute_cscan_chunked(reader, grp, gate=gate_a)
                assert cscan.peak_amp_pct.size > 0
                assert np.any(np.isfinite(cscan.peak_amp_pct)), f"{sample_path.name}/{grp.name}: C-Scan is all NaN"

                bscan, scan_mm, depth_mm = compute_bscan_scaled(reader, grp, merged=True)
                assert bscan.size > 0 and scan_mm.size > 0 and depth_mm.size > 0
                assert np.any(np.isfinite(bscan)), f"{sample_path.name}/{grp.name}: B-Scan is all NaN"

                thickness_mm = doc.primary_specimen.thickness * 1000.0 if doc.primary_specimen else 25.0
                recon = SScanReconstructor(ds, nx=120, ny=90, thickness_mm=thickness_mm)
                raw_slice = reader.read_scan_slice(ds, 0, 0)
                s_img = recon.reconstruct(raw_slice)
                assert s_img.size > 0
                assert np.any(np.isfinite(s_img)), f"{sample_path.name}/{grp.name}: S-Scan is all NaN"

            assert displayed_any_group, f"{sample_path.name}: no group exposes a displayable primary dataset"

        # Verify GUI open & rendering across every selectable group
        win = OpenNdeMainWindow()
        win.resize(1280, 800)
        win.show()
        win.open_nde_file(sample_path)
        app.processEvents()

        aw = win.analysis_workspace
        assert aw._doc is not None
        assert win.inspector.tree.topLevelItemCount() >= 3
        ax, ay = aw.ascan_view.curve.getData()
        assert ax is not None and ay is not None and len(ax) > 0 and len(ay) > 0
        assert aw.cscan_view.img_item.image is not None and aw.cscan_view.img_item.image.size > 0
        assert aw.bscan_view.img_item.image is not None and aw.bscan_view.img_item.image.size > 0

        for idx in range(win.ribbon.group_combo.count()):
            win.ribbon.group_combo.setCurrentIndex(idx)
            app.processEvents()

        win.close()
        app.processEvents()
