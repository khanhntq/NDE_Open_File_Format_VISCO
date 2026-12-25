"""Upgrade NDE v3.x and v4.0–4.3 metadata cleanly to Evident NDE v4.4.0."""

from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from typing import Any

import h5py

from opennde_studio import __app_name__, __company__, __nde_target_version__, __version__

_COMPACT_TZ_RE = re.compile(r"([+-]\d{2})(\d{2})$")

_V3_ACQ_KEY_TO_V4: dict[str, str] = {
    "paut": "ultrasonicPhasedArray",
    "ut": "ultrasonicConventional",
    "conventional": "ultrasonicConventional",
    "tofd": "ultrasonicConventional",
    "utMatrixCapture": "ultrasonicMatrixCapture",
    "tfm": "totalFocusingMethod",
}

_V3_THICKNESS_TIME_TO_V4: dict[str, str] = {
    "Peak": "MaximumPeak",
    "MaximumPeak": "MaximumPeak",
    "FirstPeak": "FirstPeak",
    "LastPeak": "LastPeak",
    "Crossing": "Crossing",
}

_V3_U_ORIENTATION_TO_V4: dict[str, str] = {
    "ScanAround": "Around",
    "ScanAlong": "Along",
    "ScanWidth": "Width",
    "ScanLength": "Length",
    "Around": "Around",
    "Along": "Along",
    "Width": "Width",
    "Length": "Length",
}


def rfc3339_now() -> str:
    """Return current UTC timestamp formatted per RFC 3339."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def normalize_rfc3339(ts: str | None) -> str:
    """Normalize timestamps like '2025-03-14T07:28:47+0700' (MXU v3.x) into strict RFC 3339 '+07:00'."""
    if not ts:
        return rfc3339_now()
    cleaned = str(ts).strip()
    if not cleaned:
        return rfc3339_now()
    cleaned = _COMPACT_TZ_RE.sub(r"\1:\2", cleaned)
    if "T" not in cleaned and " " in cleaned:
        cleaned = cleaned.replace(" ", "T", 1)
    if not cleaned.endswith("Z") and not re.search(r"[+-]\d{2}:\d{2}$", cleaned):
        cleaned = cleaned + "Z"
    return cleaned


class Nde44Upgrader:
    """Normalizes /Properties and /Public/Setup dictionaries to strict Evident NDE v4.4.0."""

    @staticmethod
    def upgrade_properties(
        raw_properties: dict[str, Any] | None,
        *,
        source_version: str = "4.4.0",
        description: str | None = None,
        notice: str | None = None,
        methods: list[str] | None = None,
    ) -> dict[str, Any]:
        """Produce a strictly valid Properties-Schema-4.4.0 JSON dictionary."""
        props = copy.deepcopy(raw_properties) if raw_properties else {}
        file_obj = copy.deepcopy(props.get("file", {}))

        now_iso = rfc3339_now()
        creation_date = normalize_rfc3339(file_obj.get("creationDate")) if file_obj.get("creationDate") else now_iso
        orig_ver = file_obj.get("creationFormatVersion") or file_obj.get("formatVersion") or source_version

        allowed_file_keys = {
            "createdByAppName",
            "createdByAppVersion",
            "createdByAppCompany",
            "creationDate",
            "creationFormatVersion",
            "modifiedByAppName",
            "modifiedByAppVersion",
            "modifiedByAppCompany",
            "modificationDate",
            "formatVersion",
            "notice",
            "description",
        }
        cleaned_file: dict[str, Any] = {
            k: v
            for k, v in file_obj.items()
            if k in allowed_file_keys and isinstance(v, str) and len(v) > 0
        }
        cleaned_file["creationDate"] = creation_date
        if orig_ver:
            cleaned_file["creationFormatVersion"] = str(orig_ver)
        cleaned_file["modifiedByAppName"] = __app_name__
        cleaned_file["modifiedByAppVersion"] = __version__
        cleaned_file["modifiedByAppCompany"] = __company__
        cleaned_file["modificationDate"] = now_iso
        cleaned_file["formatVersion"] = __nde_target_version__
        if notice:
            cleaned_file["notice"] = notice
        if description:
            cleaned_file["description"] = description

        raw_methods = methods or props.get("methods") or ["UT"]
        valid_methods = [m for m in raw_methods if m in ("UT", "ET")] or ["UT"]

        return {
            "$schema": f"./Properties-Schema-{__nde_target_version__}.json",
            "file": cleaned_file,
            "methods": valid_methods,
        }

    @classmethod
    def has_v3_structure(cls, raw_setup: dict[str, Any]) -> bool:
        """Return True if raw_setup uses legacy NDE v3.x schema keys (dataEncodings, group.paut, group.dataset)."""
        if "dataEncodings" in raw_setup and "dataMappings" not in raw_setup:
            return True
        for g in raw_setup.get("groups", []):
            if not isinstance(g, dict):
                continue
            if isinstance(g.get("dataset"), dict) and "datasets" not in g:
                return True
            if "processes" not in g and any(k in g for k in _V3_ACQ_KEY_TO_V4):
                return True
        return False

    @classmethod
    def normalize_v3_for_reading(cls, raw_setup: dict[str, Any]) -> dict[str, Any]:
        """Convert v3.x Setup dict into v4-shaped dict for in-memory reading WITHOUT rewriting HDF5 paths."""
        if not cls.has_v3_structure(raw_setup):
            return raw_setup
        setup = copy.deepcopy(raw_setup)
        cls._migrate_v3_structure(setup, notes=[], rewrite_paths=False, strip_v3_gate_extras=False)
        return setup

    @classmethod
    def upgrade_setup(
        cls,
        raw_setup: dict[str, Any],
        *,
        h5_file: h5py.File | None = None,
    ) -> tuple[dict[str, Any], list[str]]:
        """Upgrade a v3.x or v4.0–4.3 Setup JSON dictionary to strict NDE v4.4.0.

        Returns:
            (upgraded_setup, notes) where notes lists any automatic compatibility migrations applied.
        """
        setup = copy.deepcopy(raw_setup)
        notes: list[str] = []

        orig_ver = str(setup.get("version", ""))
        setup["$schema"] = f"./Setup-Schema-{__nde_target_version__}.json"
        setup["version"] = __nde_target_version__
        if orig_ver and orig_ver != __nde_target_version__:
            notes.append(f"Upgraded Setup schema version from {orig_ver} to {__nde_target_version__}.")

        # Migrate legacy NDE v3.x structures (dataEncodings, group.paut/ut/tofd, singular group.dataset)
        if cls.has_v3_structure(setup):
            cls._migrate_v3_structure(setup, notes, rewrite_paths=True, strip_v3_gate_extras=True)

        # Ensure scenario is valid in 4.4.0
        if setup.get("scenario") not in ("General Weld", "General Mapping"):
            setup["scenario"] = "General Weld" if _has_weld_geometry(setup) else "General Mapping"
            notes.append(f"Normalized scenario to '{setup['scenario']}'.")

        # Ensure dataMappings exists if referenced or needed for 4.4.0 required process.dataMappingId
        default_dm_id = cls._ensure_default_data_mapping(setup, notes)

        # Normalize groups, datasets, and processes
        for group in setup.get("groups", []):
            gid = group.get("id", 0)
            # Upgrade legacy v3 paths (/Domain/DataGroups/N/...) to v4 (/Public/Groups/N/Datasets/...)
            for ds in group.get("datasets", []):
                old_path = ds.get("path", "")
                if old_path.startswith("/Domain/DataGroups/"):
                    ds_id = ds.get("id", 0)
                    ds_cls = ds.get("dataClass", "AScanAmplitude")
                    ds["path"] = f"/Public/Groups/{gid}/Datasets/{ds_id}-{ds_cls}"
                    notes.append(f"Migrated legacy v3 path {old_path} -> {ds['path']}.")

            # 4.4.0 REQUIREMENT: every process object requires dataMappingId
            for proc in group.get("processes", []):
                if "dataMappingId" not in proc:
                    proc["dataMappingId"] = default_dm_id
                    notes.append(
                        f"Added required v4.4.0 dataMappingId={default_dm_id} "
                        f"to Group {gid} Process {proc.get('id', 0)}."
                    )

        # Fix deprecated pocketDepth on fluidColumn wedges (removed in 4.1.0)
        for wedge in setup.get("wedges", []):
            fc = wedge.get("fluidColumn")
            if isinstance(fc, dict) and "pocketDepth" in fc:
                del fc["pocketDepth"]
                notes.append(
                    f"Removed deprecated fluidColumn.pocketDepth on wedge id={wedge.get('id')}."
                )

        # Remove legacy v3.x motionDevices[].encoder.acquisitionDirection (removed in v4.0)
        for md in setup.get("motionDevices", []):
            enc = md.get("encoder") if isinstance(md, dict) else None
            if isinstance(enc, dict) and "acquisitionDirection" in enc:
                del enc["acquisitionDirection"]
                notes.append(
                    f"Removed legacy v3 motionDevices[{md.get('id')}].encoder.acquisitionDirection."
                )

        # Workaround Evident MXU 6.0.2 multiple-TFM group ID mismatch when HDF5 handle is available
        if h5_file is not None and "/Public/Groups" in h5_file:
            cls._fix_mxu_602_tfm_group_paths(setup, h5_file, notes)

        return setup, notes

    @classmethod
    def _migrate_v3_structure(
        cls,
        setup: dict[str, Any],
        notes: list[str],
        *,
        rewrite_paths: bool,
        strip_v3_gate_extras: bool,
    ) -> None:
        """Convert NDE v3.0–3.3.0 Setup keys into v4.4.0 schema equivalents in-place."""
        # 1. dataEncodings -> dataMappings (lifting specimenId & surfaceId up one level)
        if "dataEncodings" in setup and "dataMappings" not in setup:
            raw_encodings = setup.pop("dataEncodings") or []
            dms: list[dict[str, Any]] = []
            for idx, de in enumerate(raw_encodings):
                if not isinstance(de, dict):
                    continue
                dm: dict[str, Any] = {"id": int(de.get("id", idx))}
                spec_id = de.get("specimenId")
                surf_id = de.get("surfaceId")
                for k, v in de.items():
                    if k in ("id", "specimenId", "surfaceId"):
                        continue
                    if isinstance(v, dict):
                        v_copy = copy.deepcopy(v)
                        if "specimenId" in v_copy:
                            spec_id = v_copy.pop("specimenId")
                        if "surfaceId" in v_copy:
                            surf_id = v_copy.pop("surfaceId")
                        if "uCoordinateOrientation" in v_copy:
                            u_ori = str(v_copy["uCoordinateOrientation"])
                            v_copy["uCoordinateOrientation"] = _V3_U_ORIENTATION_TO_V4.get(u_ori, "Length")
                        dm[k] = v_copy
                    else:
                        dm[k] = copy.deepcopy(v)
                dm["specimenId"] = int(spec_id) if spec_id is not None else 0
                dm["surfaceId"] = int(surf_id) if surf_id is not None else 0
                dms.append(dm)
            setup["dataMappings"] = dms
            notes.append(f"Migrated legacy v3 dataEncodings ({len(dms)}) -> dataMappings.")

        # 2. Migrate each legacy v3 group (paut/ut/tofd/utMatrixCapture + singular dataset dict)
        for g in setup.get("groups", []):
            if not isinstance(g, dict):
                continue
            gid = int(g.get("id", 0))

            # 2a. Singular dataset dict -> datasets list
            outputs: list[dict[str, Any]] = []
            if isinstance(g.get("dataset"), dict) and "datasets" not in g:
                ds_obj = g.pop("dataset")
                datasets, outputs = cls._convert_v3_dataset_dict(
                    gid, ds_obj, rewrite_paths=rewrite_paths, notes=notes
                )
                g["datasets"] = datasets

            # 2b. Legacy acquisition object (paut/ut/tofd/utMatrixCapture/tfm) -> processes list
            if "processes" not in g:
                acq_v3_key = next((k for k in _V3_ACQ_KEY_TO_V4 if k in g), None)
                if acq_v3_key is not None:
                    acq_v4_key = _V3_ACQ_KEY_TO_V4[acq_v3_key]
                    acq_body = copy.deepcopy(g.pop(acq_v3_key))
                    dm_id = int(acq_body.pop("dataEncodingId", 0))
                    acq_body.pop("highAmplitude", None)
                    sw_proc = acq_body.pop("softwareProcess", None)

                    if strip_v3_gate_extras:
                        for gt in acq_body.get("gates", []):
                            if isinstance(gt, dict):
                                for obsolete_k in ("peakDetection", "produceCscanData", "timeSelection"):
                                    gt.pop(obsolete_k, None)

                    # Strip v3-only tcg.enabled on per-beam TCG objects
                    for beam in acq_body.get("beams", []):
                        if isinstance(beam, dict) and isinstance(beam.get("tcg"), dict):
                            tcg = beam["tcg"]
                            if "enabled" in tcg:
                                enabled = bool(tcg.pop("enabled"))
                                if not enabled or not tcg.get("points"):
                                    beam.pop("tcg", None)

                    procs: list[dict[str, Any]] = [
                        {
                            "id": 0,
                            "inputs": [],
                            "outputs": outputs,
                            "dataMappingId": dm_id,
                            "implementation": "Hardware",
                            acq_v4_key: acq_body,
                        }
                    ]

                    # Migrate nested softwareProcess (e.g. thickness) into a chained v4 Software process
                    if isinstance(sw_proc, dict) and isinstance(sw_proc.get("thickness"), dict):
                        thick_v4 = cls._convert_v3_thickness(sw_proc["thickness"])
                        if thick_v4 is not None:
                            inp_obj: dict[str, Any] = {"id": 0, "processId": 0, "groupId": gid}
                            procs.append(
                                {
                                    "id": 1,
                                    "inputs": [inp_obj],
                                    "outputs": [],
                                    "dataMappingId": dm_id,
                                    "implementation": "Software",
                                    "thickness": thick_v4,
                                }
                            )

                    g["processes"] = procs
                    notes.append(
                        f"Migrated legacy v3 Group {gid} '{acq_v3_key}' -> processes[0].{acq_v4_key}."
                    )

    @staticmethod
    def _convert_v3_dataset_dict(
        gid: int,
        ds_obj: dict[str, Any],
        *,
        rewrite_paths: bool,
        notes: list[str],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Convert NDE v3.x singular `dataset` object into v4.4.0 `datasets` list + process `outputs`."""
        datasets: list[dict[str, Any]] = []
        outputs: list[dict[str, Any]] = []
        storage_mode = ds_obj.get("storageMode")
        next_ds_id = 0

        def _append_dataset(
            raw_entry: dict[str, Any],
            data_class: str,
            *,
            is_bitfield: bool = False,
        ) -> None:
            nonlocal next_ds_id
            ds_id = next_ds_id
            next_ds_id += 1

            entry = copy.deepcopy(raw_entry)
            old_path = str(entry.get("path", ""))
            if rewrite_paths and old_path.startswith("/Domain/DataGroups/"):
                new_path = f"/Public/Groups/{gid}/Datasets/{ds_id}-{data_class}"
                notes.append(f"Migrated legacy v3 path {old_path} -> {new_path}.")
            else:
                new_path = old_path or f"/Public/Groups/{gid}/Datasets/{ds_id}-{data_class}"

            if is_bitfield:
                dv_new = copy.deepcopy(entry.get("dataValue", {"hasData": 1, "saturated": 2, "noSynchro": 4, "unit": "Bitfield"}))
            else:
                # CRITICAL v3.x scaling merge: dataSampling.{min,max} -> raw integer range,
                # v3 dataValue.{min,max} -> physical unitMin/unitMax!
                samp = entry.pop("dataSampling", None)
                dv_old = entry.get("dataValue", {})
                if isinstance(samp, dict) and ("min" in samp or "max" in samp):
                    dv_new = {
                        "min": samp.get("min", 0),
                        "max": samp.get("max", 32767),
                        "unitMin": float(dv_old.get("min", 0.0)),
                        "unitMax": float(dv_old.get("max", 100.0)),
                        "unit": str(dv_old.get("unit", "Percent")),
                    }
                elif "unitMin" in dv_old or "unitMax" in dv_old:
                    dv_new = copy.deepcopy(dv_old)
                else:
                    dv_new = {
                        "min": dv_old.get("min", 0),
                        "max": dv_old.get("max", 32767),
                        "unitMin": float(dv_old.get("min", 0.0)),
                        "unitMax": float(dv_old.get("max", 100.0)),
                        "unit": str(dv_old.get("unit", "Percent")),
                    }

            v4_ds: dict[str, Any] = {
                "id": ds_id,
                "dataClass": data_class,
                "dataTransformations": [{"processId": 0}],
                "dataValue": dv_new,
                "path": new_path,
                "dimensions": copy.deepcopy(entry.get("dimensions", [])),
            }
            if storage_mode in ("Paintbrush", "Independent"):
                v4_ds["storageMode"] = storage_mode
            datasets.append(v4_ds)
            outputs.append({"id": ds_id, "datasetId": ds_id})

        ascan = ds_obj.get("ascan")
        if isinstance(ascan, dict):
            if isinstance(ascan.get("amplitude"), dict):
                _append_dataset(ascan["amplitude"], "AScanAmplitude")
            if isinstance(ascan.get("status"), dict):
                _append_dataset(ascan["status"], "AScanStatus", is_bitfield=True)
            if isinstance(ascan.get("firingSource"), dict):
                _append_dataset(ascan["firingSource"], "FiringSource")

        cscan = ds_obj.get("cscan")
        if isinstance(cscan, dict):
            for key, dcls, bf in (
                ("peak", "CScanPeak", False),
                ("amplitude", "CScanPeak", False),
                ("time", "CScanTime", False),
                ("position", "CScanTime", False),
                ("status", "CScanStatus", True),
            ):
                if isinstance(cscan.get(key), dict):
                    _append_dataset(cscan[key], dcls, is_bitfield=bf)

        tfm = ds_obj.get("tfm")
        if isinstance(tfm, dict):
            if isinstance(tfm.get("value"), dict):
                _append_dataset(tfm["value"], "TfmValue")
            elif isinstance(tfm.get("amplitude"), dict):
                _append_dataset(tfm["amplitude"], "TfmValue")
            if isinstance(tfm.get("status"), dict):
                _append_dataset(tfm["status"], "TfmStatus", is_bitfield=True)

        return datasets, outputs

    @staticmethod
    def _convert_v3_thickness(raw_thick: dict[str, Any]) -> dict[str, Any] | None:
        gates_out: list[dict[str, Any]] = []
        for g in raw_thick.get("gates", []):
            if not isinstance(g, dict):
                continue
            det = g.get("gateDetection") or _V3_THICKNESS_TIME_TO_V4.get(str(g.get("timeSelection", "Peak")), "MaximumPeak")
            gates_out.append({"id": int(g.get("id", 0)), "gateDetection": det})
        if not gates_out:
            return None
        return {
            "min": float(raw_thick.get("min", 0.0)),
            "max": float(raw_thick.get("max", 0.025)),
            "gates": gates_out,
        }

    @staticmethod
    def _ensure_default_data_mapping(setup: dict[str, Any], notes: list[str]) -> int:
        dms = setup.get("dataMappings")
        if isinstance(dms, list) and len(dms) > 0:
            return int(dms[0].get("id", 0))

        # Synthesize a valid discreteGrid dataMapping from the first dataset's U/V dimensions
        specimens = setup.get("specimens", [])
        spec_id = int(specimens[0].get("id", 0)) if specimens else 0
        surf_id = 0
        if specimens:
            for geom_key in ("plateGeometry", "pipeGeometry", "barGeometry", "unspecifiedGeometry"):
                geom = specimens[0].get(geom_key)
                if isinstance(geom, dict) and geom.get("surfaces"):
                    surf_id = int(geom["surfaces"][0].get("id", 0))
                    break

        dims: list[dict[str, Any]] = []
        for group in setup.get("groups", []):
            for ds in group.get("datasets", []):
                for dim in ds.get("dimensions", []):
                    if dim.get("axis") in ("UCoordinate", "VCoordinate"):
                        dims.append(
                            {
                                "axis": dim["axis"],
                                "quantity": int(dim.get("quantity", 1)),
                                "resolution": float(dim.get("resolution", 0.001)),
                                "offset": float(dim.get("offset", 0.0)),
                            }
                        )
                if dims:
                    break
            if dims:
                break

        if not dims:
            dims = [{"axis": "UCoordinate", "quantity": 1, "resolution": 0.001, "offset": 0.0}]

        scan_pattern = "RasterScan" if len(dims) >= 2 and dims[1]["quantity"] > 1 else "OneLineScan"
        setup["dataMappings"] = [
            {
                "id": 0,
                "specimenId": spec_id,
                "surfaceId": surf_id,
                "discreteGrid": {
                    "scanPattern": scan_pattern,
                    "uCoordinateOrientation": "Length",
                    "dimensions": dims,
                },
            }
        ]
        notes.append("Synthesized missing dataMappings[0] required for NDE v4.4.0 compliance.")
        return 0

    @staticmethod
    def _fix_mxu_602_tfm_group_paths(
        setup: dict[str, Any],
        h5_file: h5py.File,
        notes: list[str],
    ) -> None:
        """Remap sequential TFM HDF5 paths if MXU 6.0.2 mismatched HDF5 group IDs vs JSON IDs."""
        groups = setup.get("groups", [])
        if not groups:
            return
        missing_any = any(
            ds.get("path") and ds["path"] not in h5_file
            for g in groups
            for ds in g.get("datasets", [])
        )
        if not missing_any:
            return

        h5_groups_root = h5_file["/Public/Groups"]
        h5_group_ids = sorted(
            [k for k in h5_groups_root.keys() if k.isdigit()],
            key=int,
        )
        if len(h5_group_ids) != len(groups):
            return

        for group, actual_gid in zip(groups, h5_group_ids):
            for ds in group.get("datasets", []):
                old_path = ds.get("path", "")
                if old_path and old_path not in h5_file:
                    leaf = old_path.rsplit("/", 1)[-1]
                    candidate = f"/Public/Groups/{actual_gid}/Datasets/{leaf}"
                    if candidate in h5_file:
                        ds["path"] = candidate
                        notes.append(
                            f"Applied MXU 6.0.2 TFM path remapping: {old_path} -> {candidate}"
                        )


def _has_weld_geometry(setup: dict[str, Any]) -> bool:
    for spec in setup.get("specimens", []):
        if "weldGeometry" in spec:
            return True
    return False
