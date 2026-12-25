"""Multi-file setup compatibility gatekeeper, unified weld coordinate planner, and overlap auto-aligner."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import numpy as np

from opennde_studio.dsp.gates import compute_cscan_chunked
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import DatasetInfo, NdeDocument


class OverlapMode(str, Enum):
    """How overlapping scan coordinates between two weld passes are resolved."""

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
    reverse_scan: bool = False
    probe_rotated_180: bool = False
    gain_compensation_db: float = 0.0
    enabled: bool = True


@dataclass(slots=True)
class CompatibilityReport:
    """Result of checking whether N .nde files can be safely merged into one weld file."""

    is_compatible: bool
    hard_errors: list[str] = field(default_factory=list)
    soft_warnings: list[str] = field(default_factory=list)
    primary_scan_axis: str = "UCoordinate"
    scan_resolution_m: float = 0.001
    group_count: int = 0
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


@dataclass(slots=True)
class OverlapRegion:
    """Overlap zone between two segments on the unified weld coordinate axis."""

    seg_a_index: int
    seg_b_index: int
    start_mm: float
    end_mm: float
    cut_point_mm: float

    @property
    def width_mm(self) -> float:
        return max(0.0, self.end_mm - self.start_mm)


@dataclass
class MergePlan:
    """Complete execution plan for merging N .nde files along the weld scan axis."""

    compatibility: CompatibilityReport
    segments: list[PlannedSegment]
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

    def cut_point_between(self, seg_a: int, seg_b: int) -> float | None:
        for ov in self.overlaps:
            if (ov.seg_a_index == seg_a and ov.seg_b_index == seg_b) or (
                ov.seg_a_index == seg_b and ov.seg_b_index == seg_a
            ):
                return ov.cut_point_mm
        return None


class SetupCompatibilityChecker:
    """Verifies that multiple .nde files share compatible acquisition setups before merging."""

    RES_TOL_M = 1e-6
    ANGLE_TOL_DEG = 0.05
    US_TOL_S = 1e-10

    @classmethod
    def check(cls, docs: list[NdeDocument]) -> CompatibilityReport:
        if len(docs) < 2:
            return CompatibilityReport(
                is_compatible=False,
                hard_errors=["Cần ít nhất 2 file .nde để thực hiện nối dữ liệu mối hàn."],
            )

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

        ref_gain = _group_gain_db(ref.groups[0])
        gain_deltas: list[float] = [0.0]

        for idx, doc in enumerate(docs[1:], start=1):
            label = f"File #{idx + 1} ({doc.file_path.name})"
            if len(doc.groups) != len(ref.groups):
                hard_errors.append(
                    f"{label}: Số lượng Group không khớp ({len(doc.groups)} vs {len(ref.groups)})."
                )
                gain_deltas.append(0.0)
                continue

            if doc.detected_version != ref.detected_version:
                soft_warnings.append(
                    f"{label}: Phiên bản NDE khác nhau (v{doc.detected_version} vs v{ref.detected_version}) "
                    "→ sẽ tự động chuẩn hóa lên Evident NDE v4.4.0."
                )

            cur_gain = _group_gain_db(doc.groups[0])
            delta_g = 0.0
            if ref_gain is not None and cur_gain is not None and abs(cur_gain - ref_gain) > 0.05:
                delta_g = ref_gain - cur_gain
                soft_warnings.append(
                    f"{label}: Gain thu nhận khác nhau ({cur_gain:.1f} dB vs {ref_gain:.1f} dB; "
                    f"gợi ý bù {delta_g:+.1f} dB)."
                )
            gain_deltas.append(delta_g)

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

        return CompatibilityReport(
            is_compatible=len(hard_errors) == 0,
            hard_errors=hard_errors,
            soft_warnings=soft_warnings,
            primary_scan_axis=scan_axis,
            scan_resolution_m=scan_res,
            group_count=len(ref.groups),
            suggested_gain_deltas_db=gain_deltas,
        )


class UnifiedCoordinatePlanner:
    """Computes global weld grid, segment intervals, overlap regions, and gaps."""

    @staticmethod
    def build_plan(
        docs: list[NdeDocument],
        configs: list[MergeSegmentConfig],
        custom_cut_points_mm: dict[tuple[int, int], float] | None = None,
    ) -> MergePlan:
        active_pairs = [(d, c) for d, c in zip(docs, configs) if c.enabled]
        active_docs = [p[0] for p in active_pairs]
        active_cfgs = [p[1] for p in active_pairs]

        compat = SetupCompatibilityChecker.check(active_docs)
        res_mm = compat.scan_resolution_m * 1000.0
        if res_mm <= 0.0:
            res_mm = 1.0

        # Compute raw effective start/end in mm for each segment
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
                compatibility=compat,
                segments=[],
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
                )
            )

        u_max_mm = u_min_mm + max(0, merged_qty - 1) * res_mm

        # Detect overlaps (all pairs sorted by effective_start) and gaps
        custom_cuts = custom_cut_points_mm or {}
        overlaps: list[OverlapRegion] = []
        for i in range(len(planned)):
            for j in range(i + 1, len(planned)):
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
                        )
                    )

        # Compute uncovered gap intervals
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
            compatibility=compat,
            segments=planned,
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
    """Estimate optimal scan_offset_mm for each consecutive segment using C-Scan cross-correlation.

    Assumes segment 0 stays anchored at its current offset and searches for the best overlap
    alignment between the tail of segment k-1 and the head of segment k (respecting reverse_scan).
    """
    if len(readers) < 2:
        return [c.scan_offset_mm for c in configs]

    offsets = [c.scan_offset_mm for c in configs]
    cscan_profiles: list[tuple[np.ndarray, float, float]] = []  # (2D amp, orig_offset_mm, res_mm)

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
            # Fallback to end-to-end append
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
            # Slight preference against tiny spurious overlaps by checking energy
            energy_weight = min(1.0, float(np.std(a) + np.std(b)) / 8.0)
            score = ncc * (0.5 + 0.5 * energy_weight)
            if score > best_score:
                best_score = score
                best_ov = ov

        # Align head of segment k to start at (n_prev - best_ov) steps after prev_eff_start
        # Note: ov steps overlap means index (n_prev - ov) of prev matches index 0 of cur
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
