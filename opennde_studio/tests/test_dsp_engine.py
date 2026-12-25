"""Tests for DSP scaling, skip-leg depth folding, S-Scan reconstruction, C-Scan, and weld overlay."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from opennde_studio.dsp import (
    SScanReconstructor,
    apply_gain_offset_raw,
    compute_bscan_scaled,
    compute_cscan_chunked,
    compute_weld_overlay,
    decode_status_flags,
    fold_depth,
    scale_values,
)
from opennde_studio.io import NdeFileReader
from opennde_studio.io.sample_generator import generate_multipass_weld_demo
from opennde_studio.models import DataValueInfo, SpecimenInfo, WeldGeometryInfo


def test_scaling_and_gain_compensation() -> None:
    dv = DataValueInfo(unit="Percent", min_val=0.0, max_val=32767.0, unit_min=0.0, unit_max=200.0)
    raw = np.array([0, 16384, 32767], dtype=np.int16)
    scaled = scale_values(raw, dv)
    assert np.allclose(scaled, [0.0, 100.0, 200.0], atol=0.05)

    # +6.02 dB doubles amplitude (50% -> ~100%)
    raw_50 = np.array([8192], dtype=np.int16)
    boosted = apply_gain_offset_raw(raw_50, dv, +6.0206)
    assert np.isclose(scale_values(boosted, dv)[0], 100.0, atol=0.2)


def test_status_bitfield_and_fold_depth() -> None:
    dv = DataValueInfo(unit="Bitfield", has_data_mask=1, saturated_mask=2, no_synchro_mask=4)
    hd, sat, ns = decode_status_flags(np.array([0, 1, 3, 5], dtype=np.uint8), dv)
    assert list(hd) == [False, True, True, True]
    assert list(sat) == [False, False, True, False]
    assert list(ns) == [False, False, False, True]

    # 25 mm plate: 10 mm -> 10 mm (1st leg), 35 mm -> 15 mm (2nd leg), 55 mm -> 5 mm (3rd leg)
    assert np.isclose(fold_depth(10.0, 25.0), 10.0)
    assert np.isclose(fold_depth(35.0, 25.0), 15.0)
    assert np.isclose(fold_depth(55.0, 25.0), 5.0)


@pytest.mark.parametrize("shape", ["V", "U"])
@pytest.mark.parametrize("symmetry", ["Symmetric", "StraightLeft", "StraightRight"])
def test_weld_overlay_all_bevel_modes(shape: str, symmetry: str) -> None:
    spec = SpecimenInfo(
        specimen_id=0,
        geometry_type="plateGeometry",
        thickness=0.025,
        weld=WeldGeometryInfo(
            weld_angle=30.0,
            bevel_shape=shape,
            symmetry=symmetry,
            land_height=0.002,
            upper_cap_width=0.030,
            upper_cap_height=0.002,
            haz_width=0.005,
        ),
    )
    ov = compute_weld_overlay(spec, max_depth_mm=60.0)
    assert ov.thickness_mm == pytest.approx(25.0)
    assert ov.skip_depths_mm == [25.0, 50.0]
    assert len(ov.bevel_polylines_leg1) == 3
    assert len(ov.bevel_polylines_leg2) == 3
    assert len(ov.cap_polylines) == 1
    assert len(ov.haz_polylines) == 2


def test_sscan_bscan_cscan_end_to_end(tmp_path: Path) -> None:
    paths = generate_multipass_weld_demo(tmp_path)
    with NdeFileReader(paths["master"]) as reader:
        grp = reader.document.groups[0]
        ds = grp.primary_ascan_dataset
        assert ds is not None

        cs = compute_cscan_chunked(reader, grp, gate=grp.gates[0])
        assert cs.peak_amp_pct.shape == (601, 31)
        assert int(np.sum(~cs.has_data_mask[:, 0])) == 3  # 3 simulated encoder dropouts
        assert np.nanmax(cs.peak_amp_pct) > 85.0

        bs_merged, s_mm, d_mm = compute_bscan_scaled(reader, grp, merged=True)
        assert bs_merged.shape == (601, 360)
        assert s_mm[-1] == pytest.approx(1200.0)

        recon = SScanReconstructor(ds, nx=160, ny=120, thickness_mm=25.0)
        assert recon.enabled is True
        raw_slice = reader.read_scan_slice(ds, 110)
        sscan = recon.reconstruct(raw_slice)
        assert sscan.image.shape == (160, 120)
        assert np.nanmax(sscan.image) > 80.0
