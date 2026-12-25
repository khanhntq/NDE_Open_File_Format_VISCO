"""Multi-file setup compatibility gatekeeper, dual-sided/multi-pass merge planner, and overlap auto-aligner."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import numpy as np

from opennde_studio.dsp.gates import compute_cscan_chunked
from opennde_studio.dsp.sscan_reconstruct import skew_flips_v_axis
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import DatasetInfo, NdeDocument


class MergeMode(str, Enum):
    """How multiple .nde files are combined into output inspection groups."""

    AUTO_BY_SKEW = "auto_by_skew"  # Default: different skews (e.g. 90° & 270°) -> separate Groups; same skew -> stitch
    SEPARATE_GROUPS = "separate_groups"  # Keep every file as independent Group(s) aligned on unified scan axis
    STITCH_SINGLE_GROUP = "stitch_single_group"  # Stitch all files sequentially into one shared Group set


class OverlapMode(str, Enum):
    """How overlapping scan coordinates within the same stitched group are resolved."""

    CUT_POINT = "cut_point"  # Clean seam transition at user-chosen cut_point_mm
    VALID_DATA_PRIORITY = "valid_data_priority"  # Fill encoder dropouts (hasData=0) from overlap
    MAX_PEAK = "max_peak"  # Keep A-Scan with higher peak amplitude per (scan, beam)


class PrivateGroupMode(str, Enum):
    """How Evident proprietary /Private group is handled in the merged output."""

    CLEAN_NDE_44 = "clean_nde_44"  # Pure Open NDE v4.4.0 (/Properties + /Public only)
    PRESERVE_PRIMARY_PRIVATE = "preserve_primary_private"  # Copy /Private from primary file for OmniPC tests


@dataclass
class MergeSegmentConfig:
    """User-editable merge parameters for a single .nde scan pass."""

    file_path: Path
    scan_offset_mm: float = 0.0
    skew_angle_deg: float | None = None  # None -> use file's original skew; editable e.g. 90° / 270°
    original_skew_deg: float = 90.0
    reverse_scan: bool = False
    probe_rotated_180: bool = False
    gain_compensation_db: float = 0.0
    enabled: bool = True

    @property
    def effective_skew_deg(self) -> float:
        return self.original_skew_deg if self.skew_angle_deg is None else self.skew_angle_deg

    @property
    def skew_modified(self) -> bool:
        return (
            self.skew_angle_deg is not None
            and abs((self.skew_angle_deg - self.original_skew_deg + 180.0) % 360.0 - 180.0) > 1e-3
        )

    @property
    def flips_v_coordinate(self) -> bool:
        return skew_flips_v_axis(self.original_skew_deg, self.effective_skew_deg)


_FILENAME_SKEW_RE = re.compile(r"(?:^|[_\-\s])sk(?:ew)?[_\-]?(\d{1,3})(?:deg)?(?:$|[_\-\s.])", re.IGNORECASE)
_STANDARD_SKEW_ANGLES = {0.0, 90.0, 180.0, 270.0}


def detect_document_skew(doc: NdeDocument) -> float:
    """Detect primary PAUT/UT probe skew angle (in degrees, e.g. 90.0 or 270.0) from a document."""
    for grp in doc.groups:
        ds = grp.primary_ascan_dataset
        if ds and ds.beam_dimension and ds.beam_dimension.beams:
            return float(ds.beam_dimension.beams[0].skew_angle)
    if doc.wedges:
        return float(doc.wedges[0].skew_angle)
    return 90.0


def suggest_skew_from_filename(file_path: Path) -> float | None:
    """Infer an optional standard skew angle (0/90/180/270°) from field naming tags like '_sk270' or '_Skew270'."""
    match = _FILENAME_SKEW_RE.search(file_path.stem)
    if not match:
        return None
    angle = float(int(match.group(1)) % 360)
    return angle if angle in _STANDARD_SKEW_ANGLES else None


@dataclass(slots=True)
class CompatibilityReport:
    """Result of checking whether N .nde files can be safely merged into one weld file."""

    is_compatible: bool
    hard_errors: list[str] = field(default_factory=list)
    soft_warnings: list[str] = field(default_factory=list)
    primary_scan_axis: str = "UCoordinate"
    scan_resolution_m: float = 0.001
    group_count: int = 0  # Total output groups after applying MergeMode
    suggested_gain_deltas_db: list[float] = field(default_factory=list)


@dataclass(slots=True)
class PlannedSegment:
    """Resolved coordinate range of one scan pass on the unified weld axis."""

    segment_index: int
    config: MergeSegmentConfig
    original_start_mm: float
    original_end_mm: float
    effective_start_mm: float
    effective_end_mm: float
    quantity: int
    merged_start_idx: int
    merged_end_idx: int  # exclusive index in unified grid
    detected_version: str
    has_private: bool
    bucket_index: int = 0


@dataclass(slots=True)
class GroupBucket:
    """A set of segments that stitch into the same output group stream (e.g. Skew 90° or Skew 270°)."""

    bucket_index: int
    label: str
    skew_angle_deg: float
    segment_indices: list[int] = field(default_factory=list)


@dataclass(slots=True)
class OverlapRegion:
    """Overlap zone between two segments belonging to the same stitched group bucket."""

    seg_a_index: int
    seg_b_index: int
    start_mm: float
    end_mm: float
    cut_point_mm: float
    bucket_index: int = 0

    @property
    def width_mm(self) -> float:
        return max(0.0, self.end_mm - self.start_mm)


@dataclass
class MergePlan:
    """Complete execution plan for merging N .nde files (Dual-Sided Multi-Group or Single-Group Stitch)."""

    merge_mode: MergeMode
    compatibility: CompatibilityReport
    segments: list[PlannedSegment]
    buckets: list[GroupBucket]
    overlaps: list[OverlapRegion]
    gaps: list[tuple[float, float]]
    u_min_mm: float
    u_max_mm: float
    merged_quantity: int
    scan_resolution_mm: float
    scan_axis_name: str

    @property
    def total_length_mm(self) -> float:
        return max(0.0, self.u_max_mm - self.u_min_mm)

    @property
    def is_multi_group_merge(self) -> bool:
        return len(self.buckets) > 1

    def cut_point_between(self, seg_a: int, seg_b: int) -> float | None:
        for ov in self.overlaps:
            if (ov.seg_a_index == seg_a and ov.seg_b_index == seg_b) or (
                ov.seg_a_index == seg_b and ov.seg_b_index == seg_a
            ):
                return ov.cut_point_mm
        return None


def _partition_into_buckets(
    docs: list[NdeDocument],
    configs: list[MergeSegmentConfig],
    merge_mode: MergeMode,
) -> list[GroupBucket]:
    """Partition active segments into output group buckets according to merge_mode."""
    if not configs:
        return []

    if merge_mode == MergeMode.STITCH_SINGLE_GROUP:
        skew0 = configs[0].effective_skew_deg
        return [
            GroupBucket(
                bucket_index=0,
                label=f"Stitched (Skew {skew0:.0f}°)",
                skew_angle_deg=skew0,
                segment_indices=list(range(len(configs))),
            )
        ]

    if merge_mode == MergeMode.SEPARATE_GROUPS:
        return [
            GroupBucket(
                bucket_index=i,
                label=f"Pass {i + 1} (Skew {cfg.effective_skew_deg:.0f}°)",
                skew_angle_deg=cfg.effective_skew_deg,
                segment_indices=[i],
            )
            for i, cfg in enumerate(configs)
        ]

    # AUTO_BY_SKEW: group segments with matching normalized skew (within 0.5°) into the same bucket
    buckets: list[GroupBucket] = []
    for idx, cfg in enumerate(configs):
        skew = cfg.effective_skew_deg % 360.0
        matched: GroupBucket | None = None
        for b in buckets:
            diff = abs(((skew - b.skew_angle_deg + 180.0) % 360.0) - 180.0)
            if diff <= 0.5:
                matched = b
                break
        if matched is not None:
            matched.segment_indices.append(idx)
        else:
            b_idx = len(buckets)
            buckets.append(
                GroupBucket(
                    bucket_index=b_idx,
                    label=f"Skew {skew:.0f}°",
                    skew_angle_deg=skew,
                    segment_indices=[idx],
                )
            )
    return buckets


class SetupCompatibilityChecker:
    """Verifies that multiple .nde files can be safely merged under the selected MergeMode."""

    RES_TOL_M = 1e-6
    ANGLE_TOL_DEG = 0.05
    US_TOL_S = 1e-10

    @classmethod
    def check(
        cls,
        docs: list[NdeDocument],
        configs: list[MergeSegmentConfig] | None = None,
        merge_mode: MergeMode = MergeMode.AUTO_BY_SKEW,
    ) -> CompatibilityReport:
        if len(docs) < 2:
            return CompatibilityReport(
                is_compatible=False,
                hard_errors=["Cần ít nhất 2 file .nde để thực hiện nối dữ liệu mối hàn."],
            )

        if configs is None:
            configs = [
                MergeSegmentConfig(
                    file_path=d.file_path,
                    original_skew_deg=detect_document_skew(d),
                )
                for d in docs
            ]

        ref = docs[0]
        if not ref.groups:
            return CompatibilityReport(
                is_compatible=False,
                hard_errors=[f"File gốc '{ref.file_path.name}' không chứa nhóm dữ liệu nào."],
            )

        ref_ds = _primary_merge_dataset(ref.groups[0])
        if ref_ds is None or ref_ds.scan_dimension is None:
            return CompatibilityReport(
                is_compatible=False,
                hard_errors=[f"File '{ref.file_path.name}' thiếu trục quét (UCoordinate/VCoordinate)."],
            )

        scan_axis = ref_ds.scan_dimension.axis
        scan_res = ref_ds.scan_dimension.resolution
        hard_errors: list[str] = []
        soft_warnings: list[str] = []

        # 1. Global scan axis & resolution check across ALL files (required for unified weld grid)
        for idx, doc in enumerate(docs[1:], start=1):
            label = f"File #{idx + 1} ({doc.file_path.name})"
            if not doc.groups:
                hard_errors.append(f"{label}: Không chứa nhóm dữ liệu nào.")
                continue
            ds = _primary_merge_dataset(doc.groups[0])
            if ds is None or ds.scan_dimension is None:
                hard_errors.append(f"{label}: Thiếu trục quét.")
                continue
            if ds.scan_dimension.axis != scan_axis:
                hard_errors.append(
                    f"{label}: Trục quét khác nhau ({ds.scan_dimension.axis} vs {scan_axis})."
                )
            elif abs(ds.scan_dimension.resolution - scan_res) > cls.RES_TOL_M:
                hard_errors.append(
                    f"{label}: Bước quét {scan_axis} không khớp "
                    f"({ds.scan_dimension.resolution * 1000:.3f} mm vs {scan_res * 1000:.3f} mm)."
                )
            if doc.detected_version != ref.detected_version:
                soft_warnings.append(
                    f"{label}: Phiên bản NDE khác nhau (v{doc.detected_version} vs v{ref.detected_version}) "
                    "→ sẽ tự động chuẩn hóa lên chuẩn mở NDE Open File Format v4.4.0."
                )

        # 2. Per-bucket strict compatibility checks (only needed when >=2 files stitch into the same Group!)
        buckets = _partition_into_buckets(docs, configs, merge_mode)
        gain_deltas = [0.0] * len(docs)
        total_out_groups = 0

        for bucket in buckets:
            b_ref_idx = bucket.segment_indices[0]
            b_ref = docs[b_ref_idx]
            total_out_groups += len(b_ref.groups)
            b_ref_gain = _group_gain_db(b_ref.groups[0]) if b_ref.groups else None

            for seg_i in bucket.segment_indices[1:]:
                doc = docs[seg_i]
                label = f"File #{seg_i + 1} ({doc.file_path.name})"
                cur_gain = _group_gain_db(doc.groups[0]) if doc.groups else None
                if b_ref_gain is not None and cur_gain is not None and abs(cur_gain - b_ref_gain) > 0.05:
                    delta_g = b_ref_gain - cur_gain
                    gain_deltas[seg_i] = delta_g
                    soft_warnings.append(
                        f"{label}: Gain thu nhận khác nhau ({cur_gain:.1f} dB vs {b_ref_gain:.1f} dB; "
                        f"gợi ý bù {delta_g:+.1f} dB)."
                    )

                cls._check_stitch_pair(b_ref, doc, label, scan_axis, hard_errors)

        # Informative note for dual-sided multi-group merge
        if len(buckets) > 1:
            skew_list = ", ".join(b.label for b in buckets)
            soft_warnings.append(
                f"Chế độ gộp đa phía / đa Group ({skew_list}): xuất {total_out_groups} Group độc lập "
                "trên cùng trục tọa độ mối hàn chuẩn mở NDE Open File Format v4.4.0."
            )

        return CompatibilityReport(
            is_compatible=len(hard_errors) == 0,
            hard_errors=hard_errors,
            soft_warnings=soft_warnings,
            primary_scan_axis=scan_axis,
            scan_resolution_m=scan_res,
            group_count=total_out_groups,
            suggested_gain_deltas_db=gain_deltas,
        )

    @classmethod
    def _check_stitch_pair(
        cls,
        ref: NdeDocument,
        doc: NdeDocument,
        label: str,
        scan_axis: str,
        hard_errors: list[str],
    ) -> None:
        if len(doc.groups) != len(ref.groups):
            hard_errors.append(
                f"{label}: Số lượng Group không khớp ({len(doc.groups)} vs {len(ref.groups)})."
            )
            return

        for g_ref, g_cur in zip(ref.groups, doc.groups):
            if len(g_cur.datasets) != len(g_ref.datasets):
                hard_errors.append(
                    f"{label} Group '{g_cur.name}': Số lượng dataset không khớp "
                    f"({len(g_cur.datasets)} vs {len(g_ref.datasets)})."
                )
                continue

            for ds_ref, ds_cur in zip(g_ref.datasets, g_cur.datasets):
                if ds_cur.data_class != ds_ref.data_class:
                    hard_errors.append(
                        f"{label} Group '{g_cur.name}': Sai khác dataClass "
                        f"({ds_cur.data_class} vs {ds_ref.data_class})."
                    )
                if ds_cur.dtype_str and ds_ref.dtype_str and ds_cur.dtype_str != ds_ref.dtype_str:
                    hard_errors.append(
                        f"{label} {ds_cur.data_class}: Sai khác kiểu dữ liệu HDF5 "
                        f"({ds_cur.dtype_str} vs {ds_ref.dtype_str})."
                    )
                if [d.axis for d in ds_cur.dimensions] != [d.axis for d in ds_ref.dimensions]:
                    hard_errors.append(
                        f"{label} {ds_cur.data_class}: Thứ tự trục không khớp "
                        f"({[d.axis for d in ds_cur.dimensions]} vs {[d.axis for d in ds_ref.dimensions]})."
                    )
                    continue

                for d_ref, d_cur in zip(ds_ref.dimensions, ds_cur.dimensions):
                    if d_ref.axis == scan_axis:
                        if abs(d_cur.resolution - d_ref.resolution) > cls.RES_TOL_M:
                            hard_errors.append(
                                f"{label} {ds_cur.data_class}: Bước quét {scan_axis} không khớp "
                                f"({d_cur.resolution * 1000:.3f} mm vs {d_ref.resolution * 1000:.3f} mm)."
                            )
                    elif d_ref.axis == "Beam":
                        if len(d_cur.beams) != len(d_ref.beams):
                            hard_errors.append(
                                f"{label} {ds_cur.data_class}: Số lượng tia Beam không khớp "
                                f"({len(d_cur.beams)} vs {len(d_ref.beams)})."
                            )
                        elif d_ref.beams:
                            max_diff = max(
                                abs(a.refracted_angle - b.refracted_angle)
                                for a, b in zip(d_ref.beams, d_cur.beams)
                            )
                            if max_diff > cls.ANGLE_TOL_DEG:
                                hard_errors.append(
                                    f"{label} {ds_cur.data_class}: Dải góc khúc xạ Beam lệch {max_diff:.2f}°."
                                )
                    elif d_ref.axis == "Ultrasound":
                        if d_cur.quantity != d_ref.quantity:
                            hard_errors.append(
                                f"{label} {ds_cur.data_class}: Số mẫu A-Scan (Ultrasound) không khớp "
                                f"({d_cur.quantity} vs {d_ref.quantity})."
                            )
                        if abs(d_cur.resolution - d_ref.resolution) > cls.US_TOL_S:
                            hard_errors.append(
                                f"{label} {ds_cur.data_class}: Tần số lấy mẫu Ultrasound không khớp."
                            )
                    else:
                        if d_cur.quantity != d_ref.quantity:
                            hard_errors.append(
                                f"{label} {ds_cur.data_class}: Kích thước trục {d_ref.axis} không khớp "
                                f"({d_cur.quantity} vs {d_ref.quantity})."
                            )


class UnifiedCoordinatePlanner:
    """Computes global weld grid, group buckets, segment intervals, intra-bucket overlaps, and gaps."""

    @staticmethod
    def build_plan(
        docs: list[NdeDocument],
        configs: list[MergeSegmentConfig],
        *,
        merge_mode: MergeMode = MergeMode.AUTO_BY_SKEW,
        custom_cut_points_mm: dict[tuple[int, int], float] | None = None,
    ) -> MergePlan:
        active_pairs = [(d, c) for d, c in zip(docs, configs) if c.enabled]
        active_docs = [p[0] for p in active_pairs]
        active_cfgs = [p[1] for p in active_pairs]

        compat = SetupCompatibilityChecker.check(active_docs, active_cfgs, merge_mode=merge_mode)
        buckets = _partition_into_buckets(active_docs, active_cfgs, merge_mode)
        seg_to_bucket = {
            s_idx: b.bucket_index for b in buckets for s_idx in b.segment_indices
        }

        res_mm = compat.scan_resolution_m * 1000.0
        if res_mm <= 0.0:
            res_mm = 1.0

        raw_ranges: list[tuple[float, float, float, float, int]] = []
        for doc, cfg in zip(active_docs, active_cfgs):
            ds = _primary_merge_dataset(doc.groups[0]) if doc.groups else None
            scan_dim = ds.scan_dimension if ds else None
            qty = scan_dim.quantity if scan_dim else 1
            orig_start = (scan_dim.offset * 1000.0) if scan_dim else 0.0
            orig_end = orig_start + max(0, qty - 1) * res_mm
            eff_start = orig_start + cfg.scan_offset_mm
            eff_end = eff_start + max(0, qty - 1) * res_mm
            raw_ranges.append((orig_start, orig_end, eff_start, eff_end, qty))

        if not raw_ranges:
            return MergePlan(
                merge_mode=merge_mode,
                compatibility=compat,
                segments=[],
                buckets=[],
                overlaps=[],
                gaps=[],
                u_min_mm=0.0,
                u_max_mm=0.0,
                merged_quantity=0,
                scan_resolution_mm=res_mm,
                scan_axis_name=compat.primary_scan_axis,
            )

        u_min_mm = min(r[2] for r in raw_ranges)
        u_max_mm = max(r[3] for r in raw_ranges)
        merged_qty = int(round((u_max_mm - u_min_mm) / res_mm)) + 1

        planned: list[PlannedSegment] = []
        for idx, ((doc, cfg), (orig_s, orig_e, eff_s, eff_e, qty)) in enumerate(
            zip(zip(active_docs, active_cfgs), raw_ranges)
        ):
            m_start = int(round((eff_s - u_min_mm) / res_mm))
            m_end = m_start + qty
            merged_qty = max(merged_qty, m_end)
            planned.append(
                PlannedSegment(
                    segment_index=idx,
                    config=cfg,
                    original_start_mm=orig_s,
                    original_end_mm=orig_e,
                    effective_start_mm=u_min_mm + m_start * res_mm,
                    effective_end_mm=u_min_mm + (m_end - 1) * res_mm,
                    quantity=qty,
                    merged_start_idx=m_start,
                    merged_end_idx=m_end,
                    detected_version=doc.detected_version,
                    has_private=doc.has_private_group,
                    bucket_index=seg_to_bucket.get(idx, 0),
                )
            )

        u_max_mm = u_min_mm + max(0, merged_qty - 1) * res_mm

        # Detect overlaps ONLY between segments sharing the SAME stitched bucket!
        custom_cuts = custom_cut_points_mm or {}
        overlaps: list[OverlapRegion] = []
        for bucket in buckets:
            b_segs = bucket.segment_indices
            for ii in range(len(b_segs)):
                for jj in range(ii + 1, len(b_segs)):
                    i = b_segs[ii]
                    j = b_segs[jj]
                    a = planned[i]
                    b = planned[j]
                    ov_start = max(a.effective_start_mm, b.effective_start_mm)
                    ov_end = min(a.effective_end_mm, b.effective_end_mm)
                    if ov_end >= ov_start:
                        mid = 0.5 * (ov_start + ov_end)
                        cut = custom_cuts.get((i, j), mid)
                        cut = float(np.clip(cut, ov_start, ov_end))
                        overlaps.append(
                            OverlapRegion(
                                seg_a_index=i,
                                seg_b_index=j,
                                start_mm=ov_start,
                                end_mm=ov_end,
                                cut_point_mm=cut,
                                bucket_index=bucket.bucket_index,
                            )
                        )

        # Compute uncovered gap intervals across the union of segments
        covered = np.zeros(merged_qty, dtype=bool)
        for seg in planned:
            covered[seg.merged_start_idx : seg.merged_end_idx] = True
        gaps: list[tuple[float, float]] = []
        in_gap = False
        g_start = 0
        for idx_c, is_cov in enumerate(covered):
            if not is_cov and not in_gap:
                in_gap = True
                g_start = idx_c
            elif is_cov and in_gap:
                in_gap = False
                gaps.append((u_min_mm + g_start * res_mm, u_min_mm + (idx_c - 1) * res_mm))
        if in_gap:
            gaps.append((u_min_mm + g_start * res_mm, u_min_mm + (merged_qty - 1) * res_mm))

        return MergePlan(
            merge_mode=merge_mode,
            compatibility=compat,
            segments=planned,
            buckets=buckets,
            overlaps=overlaps,
            gaps=gaps,
            u_min_mm=u_min_mm,
            u_max_mm=u_max_mm,
            merged_quantity=merged_qty,
            scan_resolution_mm=res_mm,
            scan_axis_name=compat.primary_scan_axis,
        )


def auto_align_consecutive_segments(
    readers: list[NdeFileReader],
    configs: list[MergeSegmentConfig],
    *,
    group_index: int = 0,
    min_overlap_mm: float = 10.0,
    max_overlap_mm: float = 200.0,
) -> list[float]:
    """Estimate optimal sequential scan_offset_mm via C-Scan cross-correlation in overlap window."""
    if len(readers) < 2:
        return [c.scan_offset_mm for c in configs]

    offsets = [c.scan_offset_mm for c in configs]
    cscan_profiles: list[tuple[np.ndarray, float, float]] = []

    for reader, cfg in zip(readers, configs):
        doc = reader.document
        grp = doc.groups[min(group_index, len(doc.groups) - 1)]
        gate = grp.gates[0] if grp.gates else None
        cs = compute_cscan_chunked(reader, grp, gate=gate)
        amp = np.nan_to_num(cs.peak_amp_pct, nan=0.0)
        if cfg.reverse_scan:
            amp = amp[::-1, :]
        orig_off = float(cs.scan_coords_mm[0]) if cs.scan_coords_mm.size else 0.0
        res_mm = (
            float(cs.scan_coords_mm[1] - cs.scan_coords_mm[0])
            if cs.scan_coords_mm.size > 1
            else 1.0
        )
        cscan_profiles.append((amp, orig_off, max(res_mm, 1e-6)))

    for k in range(1, len(readers)):
        prev_amp, prev_orig_off, res_mm = cscan_profiles[k - 1]
        cur_amp, cur_orig_off, _ = cscan_profiles[k]
        prev_eff_start = prev_orig_off + offsets[k - 1]
        n_prev = prev_amp.shape[0]
        n_cur = cur_amp.shape[0]

        min_steps = max(4, int(round(min_overlap_mm / res_mm)))
        max_steps = min(int(round(max_overlap_mm / res_mm)), n_prev - 1, n_cur - 1)
        if max_steps < min_steps:
            offsets[k] = prev_eff_start + n_prev * res_mm - cur_orig_off
            continue

        best_score = -1e9
        best_ov = min_steps
        for ov in range(min_steps, max_steps + 1):
            a = prev_amp[n_prev - ov :, :].ravel().astype(np.float64)
            b = cur_amp[:ov, :].ravel().astype(np.float64)
            a_z = a - np.mean(a)
            b_z = b - np.mean(b)
            denom = float(np.linalg.norm(a_z) * np.linalg.norm(b_z))
            if denom < 1e-9:
                continue
            ncc = float(np.dot(a_z, b_z) / denom)
            energy_weight = min(1.0, float(np.std(a) + np.std(b)) / 8.0)
            score = ncc * (0.5 + 0.5 * energy_weight)
            if score > best_score:
                best_score = score
                best_ov = ov

        best_eff_start = prev_eff_start + (n_prev - best_ov) * res_mm
        offsets[k] = round(best_eff_start - cur_orig_off, 4)

    return offsets


def _primary_merge_dataset(group) -> DatasetInfo | None:
    for ds in group.datasets:
        if ds.data_class in ("AScanAmplitude", "TfmValue", "CScanPeak", "Impedance"):
            return ds
    return group.datasets[0] if group.datasets else None


def _group_gain_db(group) -> float | None:
    proc = group.primary_acquisition_process
    return proc.gain_db if proc else None
