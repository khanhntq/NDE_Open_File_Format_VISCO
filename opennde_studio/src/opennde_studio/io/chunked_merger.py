"""Memory-bounded Chunked HDF5 Hyperslab Merger producing Evident NDE v4.4.0 compliant .nde files.

Supports:
- Dual-Sided / Opposite-Skew Multi-Group Merge (e.g. Skew 90° + Skew 270° starting at 0 mm or shifted via Scan Offset),
  with full Evident NDE v4.4.0 ID remapping (groups, probes, wedges, HDF5 paths, beam skewAngle & mirrored vCoordinateOffset).
- Sequential Single-Group Stitch Merge (same skew passes with Scan Offset, Reverse Scan, Overlap modes, and Gap Fill).
- Hybrid 4-file merges (e.g., 2 sequential passes on Skew 90° + 2 sequential passes on Skew 270° -> 2 continuous Groups!).
"""

from __future__ import annotations

import copy
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import h5py
import numpy as np

from opennde_studio.dsp.merge_planner import (
    GroupBucket,
    MergeMode,
    MergePlan,
    MergeSegmentConfig,
    OverlapMode,
    PlannedSegment,
    PrivateGroupMode,
    UnifiedCoordinatePlanner,
    detect_document_skew,
)
from opennde_studio.dsp.scaling import apply_gain_offset_raw
from opennde_studio.dsp.sscan_reconstruct import skew_flips_v_axis
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.io.schema_upgrader import Nde44Upgrader
from opennde_studio.io.validator import NdeSchemaValidator
from opennde_studio.models import DatasetInfo, GroupInfo, NdeDocument, ValidationReport

ProgressCallback = Callable[[float, str], None]


@dataclass(slots=True)
class MergeExportOptions:
    """Configuration options for exporting a merged Evident NDE v4.4.0 file."""

    merge_mode: MergeMode = MergeMode.AUTO_BY_SKEW
    overlap_mode: OverlapMode = OverlapMode.CUT_POINT
    private_mode: PrivateGroupMode = PrivateGroupMode.CLEAN_NDE_44
    apply_gain_compensation: bool = False
    chunk_steps: int = 64
    compression: str | None = "gzip"
    compression_opts: int | None = 2
    custom_cut_points_mm: dict[tuple[int, int], float] = field(default_factory=dict)
    description: str = ""
    notice: str = ""


@dataclass(slots=True)
class MergeExportResult:
    """Summary returned after a successful merged .nde export."""

    output_path: Path
    validation: ValidationReport
    plan: MergePlan
    groups_merged: int
    datasets_merged: int
    preserved_private: bool
    upgrade_notes: list[str]
    elapsed_seconds: float


class Hdf5ChunkedMerger:
    """Streams chunks along the scan axis to merge N .nde files into a strict NDE v4.4.0 file."""

    @classmethod
    def merge(
        cls,
        configs: list[MergeSegmentConfig],
        output_path: str | Path,
        options: MergeExportOptions | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> MergeExportResult:
        t0 = time.perf_counter()
        opts = options or MergeExportOptions()
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")

        active_cfgs = [c for c in configs if c.enabled]
        if len(active_cfgs) < 2:
            raise ValueError("Cần ít nhất 2 file .nde được bật để tiến hành nối.")

        readers: list[NdeFileReader] = []
        try:
            if progress_cb:
                progress_cb(0.02, "Đang mở và kiểm tra cấu trúc các file .nde...")

            docs: list[NdeDocument] = []
            norm_cfgs: list[MergeSegmentConfig] = []
            for cfg in active_cfgs:
                r = NdeFileReader(cfg.file_path)
                doc = r.open()
                docs.append(doc)
                readers.append(r)
                # Ensure original_skew_deg is accurately populated from the file if caller didn't set it
                c_copy = copy.copy(cfg)
                c_copy.original_skew_deg = detect_document_skew(doc)
                norm_cfgs.append(c_copy)

            plan = UnifiedCoordinatePlanner.build_plan(
                docs,
                norm_cfgs,
                merge_mode=opts.merge_mode,
                custom_cut_points_mm=opts.custom_cut_points_mm,
            )
            if not plan.compatibility.is_compatible:
                raise ValueError(
                    "Các file không tương thích để nối:\n- "
                    + "\n- ".join(plan.compatibility.hard_errors)
                )

            primary_doc = docs[0]
            primary_reader = readers[0]

            if progress_cb:
                progress_cb(0.08, "Đang chuẩn hóa metadata Multi-Group Setup & Properties sang Evident NDE v4.4.0...")

            upgraded_setup, group_jobs, upgrade_notes = cls._build_merged_setup_44(
                docs=docs,
                readers=readers,
                plan=plan,
            )

            bucket_desc = ", ".join(b.label for b in plan.buckets)
            desc = opts.description or (
                f"Merged {len(plan.segments)} weld files [{bucket_desc}] "
                f"({plan.u_min_mm:.1f} to {plan.u_max_mm:.1f} mm, mode={opts.merge_mode.value}) "
                "via OpenNDE Studio"
            )
            upgraded_props = Nde44Upgrader.upgrade_properties(
                primary_doc.raw_properties,
                source_version=primary_doc.detected_version,
                description=desc,
                notice=opts.notice or None,
                methods=primary_doc.properties.methods,
            )

            total_datasets = sum(len(job["ref_group"].datasets) for job in group_jobs)
            done_datasets = 0
            preserved_private = False

            with h5py.File(tmp_path, "w") as dst_h5:
                props_bytes = json.dumps(upgraded_props, indent=2).encode("utf-8")
                setup_bytes = json.dumps(upgraded_setup, indent=2).encode("utf-8")
                dst_h5.create_dataset(
                    "Properties",
                    data=props_bytes,
                    dtype=h5py.string_dtype("utf-8", len(props_bytes)),
                )
                pub_grp = dst_h5.create_group("Public")
                pub_grp.create_dataset(
                    "Setup",
                    data=setup_bytes,
                    dtype=h5py.string_dtype("utf-8", len(setup_bytes)),
                )

                # Stream-merge every output Group (each bucket streams its own segments onto unified grid!)
                for job in group_jobs:
                    b_seg_indices: list[int] = job["bucket_seg_indices"]
                    b_readers = [readers[i] for i in b_seg_indices]
                    b_src_groups = [docs[i].groups[job["local_group_idx"]] for i in b_seg_indices]
                    b_planned_segs = [plan.segments[i] for i in b_seg_indices]
                    ref_group: GroupInfo = job["ref_group"]
                    upgraded_group: dict[str, Any] = job["upgraded_group"]

                    cls._merge_group_datasets(
                        dst_h5=dst_h5,
                        readers=b_readers,
                        ref_group=ref_group,
                        src_groups=b_src_groups,
                        planned_segments=b_planned_segs,
                        upgraded_group=upgraded_group,
                        plan=plan,
                        opts=opts,
                        progress_base=0.10 + 0.78 * (done_datasets / max(1, total_datasets)),
                        progress_span=0.78 * (len(ref_group.datasets) / max(1, total_datasets)),
                        progress_cb=progress_cb,
                    )
                    done_datasets += len(ref_group.datasets)

                if (
                    opts.private_mode == PrivateGroupMode.PRESERVE_PRIMARY_PRIVATE
                    and primary_doc.has_private_group
                    and primary_doc.private_root_name
                ):
                    if progress_cb:
                        progress_cb(0.90, "Đang sao chép nhóm /Private gốc (chế độ thử nghiệm OmniPC)...")
                    primary_reader.h5.copy(primary_doc.private_root_name, dst_h5, name="Private")
                    preserved_private = True

                if progress_cb:
                    progress_cb(0.94, "Đang xác thực chuẩn Evident NDE v4.4.0 (JSON Schema + HDF5 shape)...")
                validation = NdeSchemaValidator.validate_all(
                    upgraded_props,
                    upgraded_setup,
                    h5_file=dst_h5,
                    detected_version="4.4.0",
                )
                if not validation.is_valid_44:
                    raise RuntimeError(
                        "File sau khi nối không vượt qua kiểm định Evident NDE v4.4.0:\n- "
                        + "\n- ".join(validation.errors)
                    )

            os.replace(tmp_path, out_path)
            if progress_cb:
                progress_cb(1.0, f"Hoàn tất xuất file chuẩn NDE v4.4.0: {out_path.name}")

            return MergeExportResult(
                output_path=out_path,
                validation=validation,
                plan=plan,
                groups_merged=len(group_jobs),
                datasets_merged=total_datasets,
                preserved_private=preserved_private,
                upgrade_notes=upgrade_notes,
                elapsed_seconds=time.perf_counter() - t0,
            )
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise
        finally:
            for r in readers:
                r.close()

    # ------------------------------------------------------------------
    # Multi-Group Evident NDE v4.4.0 Setup Assembler & ID Remapper
    # ------------------------------------------------------------------

    @classmethod
    def _build_merged_setup_44(
        cls,
        *,
        docs: list[NdeDocument],
        readers: list[NdeFileReader],
        plan: MergePlan,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
        """Build a valid Evident NDE v4.4.0 Setup dict covering all output group buckets."""
        base_setup, all_notes = Nde44Upgrader.upgrade_setup(docs[0].raw_setup, h5_file=readers[0].h5)

        u_min_m = plan.u_min_mm / 1000.0
        qty = plan.merged_quantity
        axis_name = plan.scan_axis_name
        total_len_m = plan.total_length_mm / 1000.0

        # Ensure dataMappings[0] reflects unified global weld grid
        for dm in base_setup.get("dataMappings", []):
            dg = dm.get("discreteGrid")
            if isinstance(dg, dict):
                for dim in dg.get("dimensions", []):
                    if dim.get("axis") == axis_name:
                        dim["quantity"] = qty
                        dim["offset"] = u_min_m
        default_dm_id = int(base_setup["dataMappings"][0]["id"]) if base_setup.get("dataMappings") else 0

        # Expand specimen length if needed
        for spec in base_setup.get("specimens", []):
            for geom_key in ("plateGeometry", "pipeGeometry"):
                geom = spec.get(geom_key)
                if isinstance(geom, dict) and "length" in geom:
                    geom["length"] = max(float(geom["length"]), total_len_m)

        primary_acq_id = (
            int(base_setup["acquisitionUnits"][0]["id"])
            if base_setup.get("acquisitionUnits")
            else 0
        )

        # Single-bucket fast path (preserves primary probes/wedges directly, still applies skew override if edited!)
        if len(plan.buckets) == 1:
            bucket = plan.buckets[0]
            rep_idx = bucket.segment_indices[0]
            rep_cfg = plan.segments[rep_idx].config
            if rep_cfg.skew_modified:
                cls._apply_skew_to_wedges_and_groups(
                    base_setup.get("wedges", []),
                    base_setup.get("groups", []),
                    orig_skew=rep_cfg.original_skew_deg,
                    target_skew=rep_cfg.effective_skew_deg,
                )
                all_notes.append(
                    f"Applied Skew override {rep_cfg.original_skew_deg:.0f}° → {rep_cfg.effective_skew_deg:.0f}° "
                    f"(vOffset mirrored={rep_cfg.flips_v_coordinate})."
                )
            for grp in base_setup.get("groups", []):
                cls._update_group_scan_dims(grp, axis_name, qty, u_min_m)

            jobs = [
                {
                    "bucket_seg_indices": bucket.segment_indices,
                    "local_group_idx": g_idx,
                    "ref_group": docs[rep_idx].groups[g_idx],
                    "upgraded_group": base_setup["groups"][g_idx],
                }
                for g_idx in range(len(docs[rep_idx].groups))
            ]
            return base_setup, jobs, all_notes

        # Multi-Group Assembly (e.g., Dual-Sided Skew 90° + Skew 270°, or Separate Groups)
        merged_wedges: list[dict[str, Any]] = []
        merged_probes: list[dict[str, Any]] = []
        merged_groups: list[dict[str, Any]] = []
        jobs: list[dict[str, Any]] = []

        next_wedge_id = 0
        next_probe_id = 0
        next_group_id = 0

        for bucket in plan.buckets:
            rep_idx = bucket.segment_indices[0]
            rep_doc = docs[rep_idx]
            rep_cfg = plan.segments[rep_idx].config
            b_setup, b_notes = Nde44Upgrader.upgrade_setup(rep_doc.raw_setup, h5_file=readers[rep_idx].h5)
            all_notes.extend(b_notes)

            # 1. Clone & remap wedges for this bucket
            wedge_id_map: dict[int, int] = {}
            bucket_wedges: list[dict[str, Any]] = []
            for w in copy.deepcopy(b_setup.get("wedges", [])):
                old_wid = int(w.get("id", 0))
                new_wid = next_wedge_id
                next_wedge_id += 1
                wedge_id_map[old_wid] = new_wid
                w["id"] = new_wid
                if isinstance(w.get("positioning"), dict):
                    w["positioning"]["specimenId"] = int(base_setup["specimens"][0]["id"]) if base_setup.get("specimens") else 0
                    w["positioning"]["surfaceId"] = 0
                bucket_wedges.append(w)

            # 2. Clone & remap probes for this bucket
            probe_id_map: dict[int, int] = {}
            for p in copy.deepcopy(b_setup.get("probes", [])):
                old_pid = int(p.get("id", 0))
                new_pid = next_probe_id
                next_probe_id += 1
                probe_id_map[old_pid] = new_pid
                p["id"] = new_pid
                wa = p.get("wedgeAssociation")
                if isinstance(wa, dict) and "wedgeId" in wa:
                    wa["wedgeId"] = wedge_id_map.get(int(wa["wedgeId"]), 0)
                for p_key in ("phasedArrayLinear", "phasedArrayMatrix", "conventionalRound", "conventionalRectangular", "eddyCurrentProbe"):
                    body = p.get(p_key)
                    if isinstance(body, dict):
                        for elem in body.get("elements", []):
                            if isinstance(elem, dict) and "acquisitionUnitId" in elem:
                                elem["acquisitionUnitId"] = primary_acq_id
                merged_probes.append(p)

            # 3. Clone & remap groups for this bucket
            bucket_groups: list[dict[str, Any]] = []
            group_id_map: dict[int, int] = {}
            for g in copy.deepcopy(b_setup.get("groups", [])):
                old_gid = int(g.get("id", 0))
                new_gid = next_group_id
                next_group_id += 1
                group_id_map[old_gid] = new_gid
                g["id"] = new_gid
                orig_name = str(g.get("name", f"GR-{new_gid + 1}"))
                skew_tag = f"Skew {rep_cfg.effective_skew_deg:.0f}°"
                if skew_tag not in orig_name:
                    g["name"] = f"{orig_name} [{skew_tag}]"

                # Remap dataset paths to /Public/Groups/<new_gid>/Datasets/<ds_id>-<dataClass>
                for ds in g.get("datasets", []):
                    ds_id = int(ds.get("id", 0))
                    ds_cls = str(ds.get("dataClass", "AScanAmplitude"))
                    ds["path"] = f"/Public/Groups/{new_gid}/Datasets/{ds_id}-{ds_cls}"
                cls._update_group_scan_dims(g, axis_name, qty, u_min_m)

                # Remap process references (probeId, dataMappingId, groupId)
                for proc in g.get("processes", []):
                    proc["dataMappingId"] = default_dm_id
                    for inp in proc.get("inputs", []):
                        if isinstance(inp, dict) and "groupId" in inp:
                            inp["groupId"] = group_id_map.get(int(inp["groupId"]), new_gid)
                    for ut_key in ("ultrasonicPhasedArray", "ultrasonicConventional", "ultrasonicMatrixCapture", "totalFocusingMethod"):
                        ut_obj = proc.get(ut_key)
                        if not isinstance(ut_obj, dict):
                            continue
                        for mode_key in ("pulseEcho", "pitchCatch", "tandem"):
                            mode_obj = ut_obj.get(mode_key)
                            if not isinstance(mode_obj, dict):
                                continue
                            for pk in ("probeId", "pulserProbeId", "receiverProbeId"):
                                if pk in mode_obj:
                                    mode_obj[pk] = probe_id_map.get(int(mode_obj[pk]), 0)
                bucket_groups.append(g)

            # Apply skew override (and automatic vCoordinateOffset mirror across V=0 when crossing 90° ↔ 270°)
            if rep_cfg.skew_modified:
                cls._apply_skew_to_wedges_and_groups(
                    bucket_wedges,
                    bucket_groups,
                    orig_skew=rep_cfg.original_skew_deg,
                    target_skew=rep_cfg.effective_skew_deg,
                )
                all_notes.append(
                    f"Bucket '{bucket.label}': Applied Skew {rep_cfg.original_skew_deg:.0f}° → "
                    f"{rep_cfg.effective_skew_deg:.0f}° (vOffset mirrored={rep_cfg.flips_v_coordinate})."
                )

            merged_wedges.extend(bucket_wedges)
            merged_groups.extend(bucket_groups)

            for local_g_idx, ug in enumerate(bucket_groups):
                jobs.append(
                    {
                        "bucket_seg_indices": bucket.segment_indices,
                        "local_group_idx": local_g_idx,
                        "ref_group": rep_doc.groups[local_g_idx],
                        "upgraded_group": ug,
                    }
                )

        if merged_wedges:
            base_setup["wedges"] = merged_wedges
        if merged_probes:
            base_setup["probes"] = merged_probes
        base_setup["groups"] = merged_groups

        return base_setup, jobs, all_notes

    @staticmethod
    def _update_group_scan_dims(
        group_dict: dict[str, Any],
        axis_name: str,
        qty: int,
        u_min_m: float,
    ) -> None:
        for ds in group_dict.get("datasets", []):
            for dim in ds.get("dimensions", []):
                if dim.get("axis") == axis_name:
                    dim["quantity"] = qty
                    dim["offset"] = u_min_m

    @staticmethod
    def _apply_skew_to_wedges_and_groups(
        wedges: list[dict[str, Any]],
        groups: list[dict[str, Any]],
        *,
        orig_skew: float,
        target_skew: float,
    ) -> None:
        flip_v = skew_flips_v_axis(orig_skew, target_skew)
        # Only update primary PAUT/UT wedges whose skew matches orig_skew (preserve symmetric TOFD receiver skews)
        for w in wedges:
            pos = w.get("positioning")
            if isinstance(pos, dict) and "skewAngle" in pos:
                w_skew = float(pos["skewAngle"])
                if abs(((w_skew - orig_skew + 180.0) % 360.0) - 180.0) <= 1.0:
                    pos["skewAngle"] = float(target_skew)
                    if flip_v and "vCoordinateOffset" in pos:
                        pos["vCoordinateOffset"] = -float(pos["vCoordinateOffset"])

        for grp in groups:
            for ds in grp.get("datasets", []):
                for dim in ds.get("dimensions", []):
                    if dim.get("axis") == "Beam":
                        for b in dim.get("beams", []):
                            b["skewAngle"] = float(target_skew)
                            if flip_v and "vCoordinateOffset" in b:
                                b["vCoordinateOffset"] = -float(b["vCoordinateOffset"])
            for proc in grp.get("processes", []):
                pa = proc.get("ultrasonicPhasedArray")
                if isinstance(pa, dict):
                    for b in pa.get("beams", []):
                        if "skewAngle" in b and abs(float(b["skewAngle"]) - orig_skew) <= 1.0:
                            b["skewAngle"] = float(target_skew)

    # ------------------------------------------------------------------
    # Chunked HDF5 Dataset Streaming
    # ------------------------------------------------------------------

    @classmethod
    def _merge_group_datasets(
        cls,
        *,
        dst_h5: h5py.File,
        readers: list[NdeFileReader],
        ref_group: GroupInfo,
        src_groups: list[GroupInfo],
        planned_segments: list[PlannedSegment],
        upgraded_group: dict[str, Any],
        plan: MergePlan,
        opts: MergeExportOptions,
        progress_base: float,
        progress_span: float,
        progress_cb: ProgressCallback | None,
    ) -> None:
        ds_indices_by_class: dict[str, int] = {
            ds.data_class: i for i, ds in enumerate(ref_group.datasets)
        }
        handled: set[int] = set()
        n_ds = max(1, len(ref_group.datasets))

        pairs = [
            ("AScanAmplitude", "AScanStatus"),
            ("TfmValue", "TfmStatus"),
            ("CScanPeak", "CScanStatus"),
        ]
        for amp_cls, st_cls in pairs:
            if amp_cls in ds_indices_by_class and st_cls in ds_indices_by_class:
                i_amp = ds_indices_by_class[amp_cls]
                i_st = ds_indices_by_class[st_cls]
                cls._stream_merge_paired(
                    dst_h5=dst_h5,
                    readers=readers,
                    amp_infos=[g.datasets[i_amp] for g in src_groups],
                    st_infos=[g.datasets[i_st] for g in src_groups],
                    planned_segments=planned_segments,
                    dst_amp_path=upgraded_group["datasets"][i_amp]["path"],
                    dst_st_path=upgraded_group["datasets"][i_st]["path"],
                    plan=plan,
                    opts=opts,
                    label=f"{upgraded_group.get('name', ref_group.name)} ({amp_cls} + {st_cls})",
                    progress_base=progress_base + progress_span * (len(handled) / n_ds),
                    progress_span=progress_span * (2.0 / n_ds),
                    progress_cb=progress_cb,
                )
                handled.add(i_amp)
                handled.add(i_st)

        for i, ref_ds in enumerate(ref_group.datasets):
            if i in handled:
                continue
            cls._stream_merge_single(
                dst_h5=dst_h5,
                readers=readers,
                ds_infos=[g.datasets[i] for g in src_groups],
                planned_segments=planned_segments,
                dst_path=upgraded_group["datasets"][i]["path"],
                plan=plan,
                opts=opts,
                label=f"{upgraded_group.get('name', ref_group.name)} ({ref_ds.data_class})",
                progress_base=progress_base + progress_span * (len(handled) / n_ds),
                progress_span=progress_span * (1.0 / n_ds),
                progress_cb=progress_cb,
            )
            handled.add(i)

    @classmethod
    def _stream_merge_paired(
        cls,
        *,
        dst_h5: h5py.File,
        readers: list[NdeFileReader],
        amp_infos: list[DatasetInfo],
        st_infos: list[DatasetInfo],
        planned_segments: list[PlannedSegment],
        dst_amp_path: str,
        dst_st_path: str,
        plan: MergePlan,
        opts: MergeExportOptions,
        label: str,
        progress_base: float,
        progress_span: float,
        progress_cb: ProgressCallback | None,
    ) -> None:
        ref_amp = amp_infos[0]
        ref_st = st_infos[0]
        scan_axis_amp = ref_amp.axis_index(plan.scan_axis_name)
        scan_axis_st = ref_st.axis_index(plan.scan_axis_name)
        if scan_axis_amp is None or scan_axis_st is None:
            raise ValueError(f"Missing scan axis {plan.scan_axis_name} in {label}")

        src_amp_h5 = [r.get_hdf5_dataset(info.path) for r, info in zip(readers, amp_infos)]
        src_st_h5 = [r.get_hdf5_dataset(info.path) for r, info in zip(readers, st_infos)]

        amp_shape = list(src_amp_h5[0].shape)
        amp_shape[scan_axis_amp] = plan.merged_quantity
        st_shape = list(src_st_h5[0].shape)
        st_shape[scan_axis_st] = plan.merged_quantity

        dst_amp = _create_chunked_dataset(
            dst_h5, dst_amp_path, tuple(amp_shape), src_amp_h5[0].dtype, scan_axis_amp, opts
        )
        dst_st = _create_chunked_dataset(
            dst_h5, dst_st_path, tuple(st_shape), src_st_h5[0].dtype, scan_axis_st, opts
        )

        amp_zero = _zero_amplitude_raw(ref_amp, src_amp_h5[0].dtype)
        has_data_mask = ref_st.data_value.has_data_mask

        n_total = plan.merged_quantity
        chunk = max(1, opts.chunk_steps)

        for c_start in range(0, n_total, chunk):
            c_stop = min(c_start + chunk, n_total)
            c_len = c_stop - c_start

            out_amp_shape = list(amp_shape)
            out_amp_shape[scan_axis_amp] = c_len
            out_st_shape = list(st_shape)
            out_st_shape[scan_axis_st] = c_len

            buf_amp = np.full(out_amp_shape, amp_zero, dtype=src_amp_h5[0].dtype)
            buf_st = np.zeros(out_st_shape, dtype=src_st_h5[0].dtype)
            owner_seg = np.full(c_len, -1, dtype=np.int32)

            for local_b_idx, seg in enumerate(planned_segments):
                ov_s = max(c_start, seg.merged_start_idx)
                ov_e = min(c_stop, seg.merged_end_idx)
                if ov_s >= ov_e:
                    continue

                seg_amp = _read_segment_slab(
                    src_amp_h5[local_b_idx],
                    scan_axis_amp,
                    ov_s - seg.merged_start_idx,
                    ov_e - seg.merged_start_idx,
                    seg.quantity,
                    seg.config.reverse_scan,
                )
                seg_st = _read_segment_slab(
                    src_st_h5[local_b_idx],
                    scan_axis_st,
                    ov_s - seg.merged_start_idx,
                    ov_e - seg.merged_start_idx,
                    seg.quantity,
                    seg.config.reverse_scan,
                )

                if opts.apply_gain_compensation and abs(seg.config.gain_compensation_db) > 1e-4:
                    seg_amp = apply_gain_offset_raw(
                        seg_amp, amp_infos[local_b_idx].data_value, seg.config.gain_compensation_db
                    )

                dst_lo = ov_s - c_start
                dst_hi = ov_e - c_start

                amp_view = np.moveaxis(buf_amp, scan_axis_amp, 0)
                st_view = np.moveaxis(buf_st, scan_axis_st, 0)
                seg_amp_v = np.moveaxis(seg_amp, scan_axis_amp, 0)
                seg_st_v = np.moveaxis(seg_st, scan_axis_st, 0)

                for local_i in range(dst_hi - dst_lo):
                    pos = dst_lo + local_i
                    global_idx = c_start + pos
                    prev_owner = int(owner_seg[pos])

                    if prev_owner < 0:
                        amp_view[pos] = seg_amp_v[local_i]
                        st_view[pos] = seg_st_v[local_i]
                        owner_seg[pos] = seg.segment_index
                        continue

                    u_mm = plan.u_min_mm + global_idx * plan.scan_resolution_mm
                    if opts.overlap_mode == OverlapMode.CUT_POINT:
                        cut = plan.cut_point_between(prev_owner, seg.segment_index)
                        take_new = (cut is not None and u_mm >= cut) or (
                            cut is None and seg.effective_start_mm >= plan.segments[prev_owner].effective_start_mm
                        )
                        if take_new:
                            amp_view[pos] = seg_amp_v[local_i]
                            st_view[pos] = seg_st_v[local_i]
                            owner_seg[pos] = seg.segment_index

                    elif opts.overlap_mode == OverlapMode.VALID_DATA_PRIORITY:
                        prev_valid = (st_view[pos].astype(np.int64) & has_data_mask) != 0
                        new_valid = (seg_st_v[local_i].astype(np.int64) & has_data_mask) != 0
                        cut = plan.cut_point_between(prev_owner, seg.segment_index)
                        in_new_side = cut is not None and u_mm >= cut
                        if in_new_side:
                            take_mask = new_valid | (~prev_valid)
                        else:
                            take_mask = (~prev_valid) & new_valid
                        st_view[pos] = np.where(take_mask, seg_st_v[local_i], st_view[pos])
                        extra_dims = amp_view[pos].ndim - take_mask.ndim
                        amp_mask = take_mask[(...,) + (None,) * max(0, extra_dims)]
                        amp_view[pos] = np.where(amp_mask, seg_amp_v[local_i], amp_view[pos])
                        if in_new_side:
                            owner_seg[pos] = seg.segment_index

                    elif opts.overlap_mode == OverlapMode.MAX_PEAK:
                        prev_valid = (st_view[pos].astype(np.int64) & has_data_mask) != 0
                        new_valid = (seg_st_v[local_i].astype(np.int64) & has_data_mask) != 0
                        reduce_axes = tuple(range(prev_valid.ndim, amp_view[pos].ndim))
                        if reduce_axes:
                            prev_peak = np.max(np.abs(amp_view[pos].astype(np.float32)), axis=reduce_axes)
                            new_peak = np.max(np.abs(seg_amp_v[local_i].astype(np.float32)), axis=reduce_axes)
                        else:
                            prev_peak = np.abs(amp_view[pos].astype(np.float32))
                            new_peak = np.abs(seg_amp_v[local_i].astype(np.float32))
                        take_mask = (new_valid & (~prev_valid)) | (new_valid & (new_peak > prev_peak))
                        st_view[pos] = np.where(take_mask, seg_st_v[local_i], st_view[pos])
                        extra_dims = amp_view[pos].ndim - take_mask.ndim
                        amp_mask = take_mask[(...,) + (None,) * max(0, extra_dims)]
                        amp_view[pos] = np.where(amp_mask, seg_amp_v[local_i], amp_view[pos])

            _write_slab(dst_amp, scan_axis_amp, c_start, c_stop, buf_amp)
            _write_slab(dst_st, scan_axis_st, c_start, c_stop, buf_st)

            if progress_cb:
                frac = progress_base + progress_span * (c_stop / max(1, n_total))
                progress_cb(frac, f"Đang nối {label}: {c_stop}/{n_total} bước quét...")

    @classmethod
    def _stream_merge_single(
        cls,
        *,
        dst_h5: h5py.File,
        readers: list[NdeFileReader],
        ds_infos: list[DatasetInfo],
        planned_segments: list[PlannedSegment],
        dst_path: str,
        plan: MergePlan,
        opts: MergeExportOptions,
        label: str,
        progress_base: float,
        progress_span: float,
        progress_cb: ProgressCallback | None,
    ) -> None:
        ref = ds_infos[0]
        scan_axis = ref.axis_index(plan.scan_axis_name)
        src_h5 = [r.get_hdf5_dataset(info.path) for r, info in zip(readers, ds_infos)]

        if scan_axis is None:
            parent, name = dst_path.rsplit("/", 1)
            grp = dst_h5.require_group(parent)
            grp.create_dataset(name, data=src_h5[0][...])
            return

        out_shape = list(src_h5[0].shape)
        out_shape[scan_axis] = plan.merged_quantity
        dst_ds = _create_chunked_dataset(
            dst_h5, dst_path, tuple(out_shape), src_h5[0].dtype, scan_axis, opts
        )
        fill_val = 0 if ref.data_value.is_bitfield else _zero_amplitude_raw(ref, src_h5[0].dtype)
        n_total = plan.merged_quantity
        chunk = max(1, opts.chunk_steps)

        for c_start in range(0, n_total, chunk):
            c_stop = min(c_start + chunk, n_total)
            c_len = c_stop - c_start
            buf_shape = list(out_shape)
            buf_shape[scan_axis] = c_len
            buf = np.full(buf_shape, fill_val, dtype=src_h5[0].dtype)
            owner_seg = np.full(c_len, -1, dtype=np.int32)
            buf_view = np.moveaxis(buf, scan_axis, 0)

            for local_b_idx, seg in enumerate(planned_segments):
                ov_s = max(c_start, seg.merged_start_idx)
                ov_e = min(c_stop, seg.merged_end_idx)
                if ov_s >= ov_e:
                    continue
                slab = _read_segment_slab(
                    src_h5[local_b_idx],
                    scan_axis,
                    ov_s - seg.merged_start_idx,
                    ov_e - seg.merged_start_idx,
                    seg.quantity,
                    seg.config.reverse_scan,
                )
                slab_view = np.moveaxis(slab, scan_axis, 0)
                dst_lo = ov_s - c_start
                for local_i in range(ov_e - ov_s):
                    pos = dst_lo + local_i
                    prev = int(owner_seg[pos])
                    if prev < 0:
                        buf_view[pos] = slab_view[local_i]
                        owner_seg[pos] = seg.segment_index
                    else:
                        u_mm = plan.u_min_mm + (c_start + pos) * plan.scan_resolution_mm
                        cut = plan.cut_point_between(prev, seg.segment_index)
                        if opts.overlap_mode == OverlapMode.MAX_PEAK and not ref.data_value.is_bitfield:
                            if np.max(np.abs(slab_view[local_i])) > np.max(np.abs(buf_view[pos])):
                                buf_view[pos] = slab_view[local_i]
                                owner_seg[pos] = seg.segment_index
                        elif cut is not None and u_mm >= cut:
                            buf_view[pos] = slab_view[local_i]
                            owner_seg[pos] = seg.segment_index

            _write_slab(dst_ds, scan_axis, c_start, c_stop, buf)
            if progress_cb:
                frac = progress_base + progress_span * (c_stop / max(1, n_total))
                progress_cb(frac, f"Đang nối {label}: {c_stop}/{n_total} bước quét...")


def _create_chunked_dataset(
    h5_file: h5py.File,
    path: str,
    shape: tuple[int, ...],
    dtype: np.dtype,
    scan_axis: int,
    opts: MergeExportOptions,
) -> h5py.Dataset:
    parent, name = path.rsplit("/", 1)
    grp = h5_file.require_group(parent)
    chunks = list(shape)
    chunks[scan_axis] = min(max(1, opts.chunk_steps), max(1, shape[scan_axis]))
    kwargs: dict[str, Any] = {"shape": shape, "dtype": dtype, "chunks": tuple(chunks)}
    if opts.compression:
        kwargs["compression"] = opts.compression
        if opts.compression == "gzip" and opts.compression_opts is not None:
            kwargs["compression_opts"] = opts.compression_opts
    return grp.create_dataset(name, **kwargs)


def _read_segment_slab(
    h5_ds: h5py.Dataset,
    scan_axis: int,
    local_start: int,
    local_stop: int,
    seg_quantity: int,
    reverse_scan: bool,
) -> np.ndarray:
    if not reverse_scan:
        src_start, src_stop = local_start, local_stop
    else:
        src_start = seg_quantity - local_stop
        src_stop = seg_quantity - local_start

    slices = [slice(None)] * h5_ds.ndim
    slices[scan_axis] = slice(src_start, src_stop)
    arr = np.asarray(h5_ds[tuple(slices)])
    if reverse_scan:
        arr = np.flip(arr, axis=scan_axis).copy()
    return arr


def _write_slab(
    dst_ds: h5py.Dataset,
    scan_axis: int,
    start: int,
    stop: int,
    data: np.ndarray,
) -> None:
    slices = [slice(None)] * dst_ds.ndim
    slices[scan_axis] = slice(start, stop)
    dst_ds[tuple(slices)] = data


def _zero_amplitude_raw(ds_info: DatasetInfo, dtype: np.dtype) -> Any:
    dv = ds_info.data_value
    if dv.is_bitfield:
        return dtype.type(0)
    denom = dv.unit_max - dv.unit_min
    if abs(denom) < 1e-12:
        return dtype.type(0)
    frac = (0.0 - dv.unit_min) / denom
    raw = dv.min_val + frac * (dv.max_val - dv.min_val)
    if np.issubdtype(dtype, np.integer):
        info = np.iinfo(dtype)
        return dtype.type(int(round(max(info.min, min(info.max, raw)))))
    return dtype.type(raw)
