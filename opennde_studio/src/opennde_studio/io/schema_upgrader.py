"""Upgrade NDE v3.x and v4.0–4.3 metadata cleanly to Evident NDE v4.4.0."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any

import h5py

from opennde_studio import __app_name__, __company__, __nde_target_version__, __version__


def rfc3339_now() -> str:
    """Return current UTC timestamp formatted per RFC 3339."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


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
        creation_date = file_obj.get("creationDate") or now_iso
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

        # Workaround Evident MXU 6.0.2 multiple-TFM group ID mismatch when HDF5 handle is available
        if h5_file is not None and "/Public/Groups" in h5_file:
            cls._fix_mxu_602_tfm_group_paths(setup, h5_file, notes)

        return setup, notes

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
