"""Comprehensive tests for Multi-Pass Weld Merge Engine (Bit-Exact, Reverse, Overlap, Gap, /Private)."""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np
import pytest

from opennde_studio.dsp.merge_planner import (
    MergeSegmentConfig,
    OverlapMode,
    PrivateGroupMode,
    SetupCompatibilityChecker,
    UnifiedCoordinatePlanner,
    auto_align_consecutive_segments,
)
from opennde_studio.io import NdeFileReader
from opennde_studio.io.chunked_merger import Hdf5ChunkedMerger, MergeExportOptions
from opennde_studio.io.sample_generator import (
    build_paut_weld_setup_44,
    generate_multipass_weld_demo,
    simulate_paut_weld_arrays,
    write_nde_file,
)


def test_bit_exact_roundtrip_two_pass_reversed_with_auto_align(tmp_path: Path) -> None:
    paths = generate_multipass_weld_demo(tmp_path)
    cfgs = [
        MergeSegmentConfig(file_path=paths["pass1"], scan_offset_mm=0.0, reverse_scan=False),
        MergeSegmentConfig(file_path=paths["pass2"], scan_offset_mm=0.0, reverse_scan=True),
    ]

    # Auto-align must discover the 600.0 mm offset automatically
    readers = [NdeFileReader(c.file_path) for c in cfgs]
    for r in readers:
        r.open()
    try:
        offsets = auto_align_consecutive_segments(readers, cfgs)
    finally:
        for r in readers:
            r.close()
    assert offsets[0] == pytest.approx(0.0)
    assert offsets[1] == pytest.approx(600.0, abs=2.0)

    cfgs[1].scan_offset_mm = 600.0
    out_file = tmp_path / "merged_bit_exact.nde"
    res = Hdf5ChunkedMerger.merge(
        cfgs,
        out_file,
        MergeExportOptions(
            overlap_mode=OverlapMode.CUT_POINT,
            private_mode=PrivateGroupMode.PRESERVE_PRIMARY_PRIVATE,
            chunk_steps=37,  # deliberately non-power-of-2 to test chunk boundaries
        ),
    )

    assert res.validation.is_valid_44 is True
    assert res.preserved_private is True
    assert res.groups_merged == 2
    assert res.datasets_merged == 4
    assert res.plan.merged_quantity == 601

    with h5py.File(paths["master"], "r") as hm, h5py.File(out_file, "r") as ho:
        for ds_path in [
            "/Public/Groups/0/Datasets/0-AScanAmplitude",
            "/Public/Groups/0/Datasets/1-AScanStatus",
            "/Public/Groups/1/Datasets/0-AScanAmplitude",
            "/Public/Groups/1/Datasets/1-AScanStatus",
        ]:
            assert np.array_equal(hm[ds_path][...], ho[ds_path][...]), f"Bit mismatch in {ds_path}"
        assert "/Private/Evident/OmniScanLayoutState" in ho


def test_clean_nde44_mode_omits_private_group(tmp_path: Path) -> None:
    paths = generate_multipass_weld_demo(tmp_path)
    cfgs = [
        MergeSegmentConfig(file_path=paths["pass1"], scan_offset_mm=0.0, reverse_scan=False),
        MergeSegmentConfig(file_path=paths["pass2"], scan_offset_mm=600.0, reverse_scan=True),
    ]
    out_file = tmp_path / "merged_clean_44.nde"
    res = Hdf5ChunkedMerger.merge(
        cfgs,
        out_file,
        MergeExportOptions(private_mode=PrivateGroupMode.CLEAN_NDE_44),
    )
    assert res.validation.is_valid_44 is True
    assert res.preserved_private is False
    with h5py.File(out_file, "r") as ho:
        assert "/Private" not in ho
        assert "/Properties" in ho
        assert "/Public/Setup" in ho


def test_gap_filling_sets_hasdata_zero_and_overlap_valid_priority_recovers_dropouts(tmp_path: Path) -> None:
    # Build two 30-step segments (resolution 2 mm -> 0..58 mm each)
    props, setup = build_paut_weld_setup_44(u_quantity=30, u_resolution=0.002, include_tofd_group=False)
    amp1, st1, _, _ = simulate_paut_weld_arrays(setup, dropout_indices=[25, 26], seed=101)
    amp2, st2, _, _ = simulate_paut_weld_arrays(setup, dropout_indices=[], seed=202)
    # Give amp2 strong signal at index 5..6 (which overlaps amp1 index 25..26 when offset = 40 mm!)
    amp2[5:7, :, 100] = 28000

    p1 = write_nde_file(
        tmp_path / "seg1.nde",
        props,
        setup,
        {"/Public/Groups/0/Datasets/0-AScanAmplitude": amp1, "/Public/Groups/0/Datasets/1-AScanStatus": st1},
    )
    p2 = write_nde_file(
        tmp_path / "seg2.nde",
        props,
        setup,
        {"/Public/Groups/0/Datasets/0-AScanAmplitude": amp2, "/Public/Groups/0/Datasets/1-AScanStatus": st2},
    )

    # Case A: Gap of 20 mm (seg1 0..58 mm, seg2 starts at 80 mm -> indices 30..39 are gap!)
    out_gap = tmp_path / "merged_gap.nde"
    res_gap = Hdf5ChunkedMerger.merge(
        [
            MergeSegmentConfig(file_path=p1, scan_offset_mm=0.0),
            MergeSegmentConfig(file_path=p2, scan_offset_mm=80.0),
        ],
        out_gap,
    )
    assert res_gap.validation.is_valid_44 is True
    assert len(res_gap.plan.gaps) == 1
    with h5py.File(out_gap, "r") as ho:
        st_merged = ho["/Public/Groups/0/Datasets/1-AScanStatus"][...]
        assert np.all(st_merged[30:40, :] == 0)  # Gap cells have hasData=0
        assert np.all((st_merged[0:25, :] & 1) == 1)
        assert np.all((st_merged[40:70, :] & 1) == 1)

    # Case B: Overlap with VALID_DATA_PRIORITY recovers seg1 dropouts at 25..26 from seg2[5..6]
    out_rec = tmp_path / "merged_recover.nde"
    res_rec = Hdf5ChunkedMerger.merge(
        [
            MergeSegmentConfig(file_path=p1, scan_offset_mm=0.0),
            MergeSegmentConfig(file_path=p2, scan_offset_mm=40.0),
        ],
        out_rec,
        MergeExportOptions(
            overlap_mode=OverlapMode.VALID_DATA_PRIORITY,
            custom_cut_points_mm={(0, 1): 56.0},  # cut late so 50-52mm belongs to seg1 (which had dropouts!)
        ),
    )
    assert res_rec.validation.is_valid_44 is True
    with h5py.File(out_rec, "r") as ho:
        st_rec = ho["/Public/Groups/0/Datasets/1-AScanStatus"][...]
        amp_rec = ho["/Public/Groups/0/Datasets/0-AScanAmplitude"][...]
        # Dropouts at index 25, 26 must now be recovered from seg2!
        assert np.all((st_rec[25:27, :] & 1) == 1)
        assert np.all(amp_rec[25:27, :, 100] == 28000)

    # Case C: MAX_PEAK picks the higher peak in overlap
    out_max = tmp_path / "merged_maxpeak.nde"
    res_max = Hdf5ChunkedMerger.merge(
        [
            MergeSegmentConfig(file_path=p1, scan_offset_mm=0.0),
            MergeSegmentConfig(file_path=p2, scan_offset_mm=40.0),
        ],
        out_max,
        MergeExportOptions(overlap_mode=OverlapMode.MAX_PEAK),
    )
    assert res_max.validation.is_valid_44 is True
    with h5py.File(out_max, "r") as ho:
        assert np.all(ho["/Public/Groups/0/Datasets/0-AScanAmplitude"][25:27, :, 100] == 28000)


def test_compatibility_checker_blocks_mismatched_setups(tmp_path: Path) -> None:
    props1, setup1 = build_paut_weld_setup_44(u_quantity=20, num_angles=31, include_tofd_group=False)
    props2, setup2 = build_paut_weld_setup_44(u_quantity=20, num_angles=16, include_tofd_group=False)
    a1, s1, _, _ = simulate_paut_weld_arrays(setup1, seed=1)
    a2, s2, _, _ = simulate_paut_weld_arrays(setup2, seed=2)

    p1 = write_nde_file(
        tmp_path / "b31.nde",
        props1,
        setup1,
        {"/Public/Groups/0/Datasets/0-AScanAmplitude": a1, "/Public/Groups/0/Datasets/1-AScanStatus": s1},
    )
    p2 = write_nde_file(
        tmp_path / "b16.nde",
        props2,
        setup2,
        {"/Public/Groups/0/Datasets/0-AScanAmplitude": a2, "/Public/Groups/0/Datasets/1-AScanStatus": s2},
    )

    with NdeFileReader(p1) as r1, NdeFileReader(p2) as r2:
        compat = SetupCompatibilityChecker.check([r1.document, r2.document])
        assert compat.is_compatible is False
        assert any("Beam" in e for e in compat.hard_errors)

    with pytest.raises(ValueError, match="không tương thích"):
        Hdf5ChunkedMerger.merge(
            [MergeSegmentConfig(file_path=p1), MergeSegmentConfig(file_path=p2)],
            tmp_path / "should_fail.nde",
        )
