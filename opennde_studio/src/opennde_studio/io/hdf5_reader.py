"""Lazy HDF5 reader for Evident .nde files (v3.x through v4.4.0)."""

from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path
from typing import Any

import h5py
import numpy as np

from opennde_studio.io.schema_upgrader import Nde44Upgrader, normalize_rfc3339
from opennde_studio.io.validator import NdeSchemaValidator
from opennde_studio.models import (
    BeamInfo,
    DataMappingInfo,
    DatasetInfo,
    DataValueInfo,
    DimensionInfo,
    GateInfo,
    GroupInfo,
    NdeDocument,
    ProbeInfo,
    ProcessInfo,
    PropertiesInfo,
    SpecimenInfo,
    WedgeInfo,
    WeldGeometryInfo,
)


def _decode_json_dataset(ds: h5py.Dataset) -> dict[str, Any]:
    raw = ds[()]
    if isinstance(raw, bytes):
        text = raw.decode("utf-8")
    elif isinstance(raw, np.ndarray):
        item = raw.item()
        text = item.decode("utf-8") if isinstance(item, bytes) else str(item)
    else:
        text = str(raw)
    return json.loads(text)


class NdeFileReader:
    """Lazy-loading, memory-efficient reader for .nde HDF5 files."""

    def __init__(self, file_path: str | Path, cache_slices: int = 128) -> None:
        self.file_path = Path(file_path)
        self._h5: h5py.File | None = None
        self._doc: NdeDocument | None = None
        self._cache_limit = cache_slices
        self._slice_cache: OrderedDict[tuple[Any, ...], np.ndarray] = OrderedDict()

    def open(self) -> NdeDocument:
        if self._h5 is not None and self._doc is not None:
            return self._doc

        if not self.file_path.is_file():
            raise FileNotFoundError(f"NDE file not found: {self.file_path}")

        self._h5 = h5py.File(self.file_path, "r")
        self._doc = self._parse_document(self._h5)
        return self._doc

    def close(self) -> None:
        self._slice_cache.clear()
        if self._h5 is not None:
            try:
                self._h5.close()
            finally:
                self._h5 = None

    def __enter__(self) -> NdeFileReader:
        self.open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def document(self) -> NdeDocument:
        if self._doc is None:
            return self.open()
        return self._doc

    @property
    def h5(self) -> h5py.File:
        if self._h5 is None:
            self.open()
        assert self._h5 is not None
        return self._h5

    # ------------------------------------------------------------------
    # Hyperslab data accessors (never load entire GB-sized datasets at once)
    # ------------------------------------------------------------------

    def get_hdf5_dataset(self, path: str) -> h5py.Dataset:
        ds = self.h5[path]
        if not isinstance(ds, h5py.Dataset):
            raise TypeError(f"HDF5 path {path} is not a dataset")
        return ds

    def read_scan_slice(
        self,
        dataset: DatasetInfo,
        scan_index: int,
        v_index: int = 0,
    ) -> np.ndarray:
        """Read a single scan position slice: returns 2D [Beam, Ultrasound] or 1D [Ultrasound]."""
        key = ("scan_slice", dataset.path, scan_index, v_index)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        h5_ds = self.get_hdf5_dataset(dataset.path)
        slices: list[int | slice] = []
        for dim in dataset.dimensions:
            if dim.axis == "UCoordinate":
                idx = int(np.clip(scan_index, 0, max(0, dim.quantity - 1)))
                slices.append(idx)
            elif dim.axis == "VCoordinate":
                # If UCoordinate is absent (V is primary scan axis), use scan_index
                if dataset.axis_index("UCoordinate") is None:
                    idx = int(np.clip(scan_index, 0, max(0, dim.quantity - 1)))
                else:
                    idx = int(np.clip(v_index, 0, max(0, dim.quantity - 1)))
                slices.append(idx)
            else:
                slices.append(slice(None))

        arr = np.asarray(h5_ds[tuple(slices)])
        self._cache_put(key, arr)
        return arr

    def read_status_slice(
        self,
        status_dataset: DatasetInfo,
        scan_index: int,
        v_index: int = 0,
    ) -> np.ndarray:
        """Read bitfield status for a single scan position."""
        return self.read_scan_slice(status_dataset, scan_index, v_index)

    def read_bscan_volume_slice(
        self,
        dataset: DatasetInfo,
        beam_index: int = 0,
        v_index: int = 0,
        merged: bool = False,
        chunk_steps: int = 128,
    ) -> np.ndarray:
        """Read 2D B-Scan [Scan, Ultrasound] for one beam or max-merged across all beams."""
        key = ("bscan", dataset.path, beam_index, v_index, merged)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        h5_ds = self.get_hdf5_dataset(dataset.path)
        scan_axis = dataset.scan_axis_index
        beam_axis = dataset.axis_index("Beam")
        us_axis = dataset.axis_index("Ultrasound")
        if scan_axis is None or us_axis is None:
            raise ValueError(f"Dataset {dataset.path} is missing scan or Ultrasound axes")

        n_scan = dataset.dimensions[scan_axis].quantity
        n_us = dataset.dimensions[us_axis].quantity

        if not merged or beam_axis is None:
            slices: list[int | slice] = []
            for idx, dim in enumerate(dataset.dimensions):
                if idx == scan_axis or idx == us_axis:
                    slices.append(slice(None))
                elif idx == beam_axis:
                    slices.append(int(np.clip(beam_index, 0, max(0, dim.quantity - 1))))
                else:
                    slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
            arr = np.asarray(h5_ds[tuple(slices)])
            if scan_axis > us_axis:
                arr = arr.T
            self._cache_put(key, arr)
            return arr

        # Merged B-Scan: stream in chunks along scan axis to bound memory usage
        out = np.empty((n_scan, n_us), dtype=h5_ds.dtype)
        for start in range(0, n_scan, chunk_steps):
            stop = min(start + chunk_steps, n_scan)
            slices = []
            kept_axes: list[str] = []
            for idx, dim in enumerate(dataset.dimensions):
                if idx == scan_axis:
                    slices.append(slice(start, stop))
                    kept_axes.append("scan")
                elif idx == beam_axis:
                    slices.append(slice(None))
                    kept_axes.append("beam")
                elif idx == us_axis:
                    slices.append(slice(None))
                    kept_axes.append("us")
                else:
                    slices.append(int(np.clip(v_index, 0, max(0, dim.quantity - 1))))
            chunk = np.asarray(h5_ds[tuple(slices)])
            b_pos = kept_axes.index("beam")
            reduced = np.max(chunk, axis=b_pos)
            rem_axes = [a for a in kept_axes if a != "beam"]
            if rem_axes == ["us", "scan"]:
                reduced = reduced.T
            out[start:stop, :] = reduced

        self._cache_put(key, out)
        return out

    def _cache_get(self, key: tuple[Any, ...]) -> np.ndarray | None:
        if key in self._slice_cache:
            self._slice_cache.move_to_end(key)
            return self._slice_cache[key]
        return None

    def _cache_put(self, key: tuple[Any, ...], value: np.ndarray) -> None:
        self._slice_cache[key] = value
        self._slice_cache.move_to_end(key)
        while len(self._slice_cache) > self._cache_limit:
            self._slice_cache.popitem(last=False)

    # ------------------------------------------------------------------
    # Document parser
    # ------------------------------------------------------------------

    def _parse_document(self, h5_file: h5py.File) -> NdeDocument:
        is_legacy_v3 = "/Public/Setup" not in h5_file and "/Domain/Setup" in h5_file

        if is_legacy_v3:
            raw_setup = _decode_json_dataset(h5_file["/Domain/Setup"])
            raw_properties = self._extract_v3_properties(h5_file, raw_setup)
            detected_version = str(raw_setup.get("version", "3.3.0"))
        else:
            if "/Public/Setup" not in h5_file:
                raise ValueError("Invalid .nde file: missing /Public/Setup (and /Domain/Setup).")
            raw_setup = _decode_json_dataset(h5_file["/Public/Setup"])
            if "/Properties" in h5_file:
                raw_properties = _decode_json_dataset(h5_file["/Properties"])
            else:
                raw_properties = Nde44Upgrader.upgrade_properties(
                    None, source_version=str(raw_setup.get("version", "4.0.0"))
                )
            detected_version = str(
                raw_setup.get("version")
                or raw_properties.get("file", {}).get("formatVersion")
                or "4.0.0"
            )

        has_private = "/Private" in h5_file or "/Applications" in h5_file
        private_root = (
            "/Private"
            if "/Private" in h5_file
            else ("/Applications" if "/Applications" in h5_file else None)
        )

        # Validate raw metadata against 4.4.0 schema to surface compliance badge
        validation = NdeSchemaValidator.validate_all(
            raw_properties, raw_setup, h5_file=h5_file, detected_version=detected_version
        )

        # Normalize legacy v3.x setup structure in-memory (keeping actual HDF5 /Domain/DataGroups paths)
        parsed_setup = Nde44Upgrader.normalize_v3_for_reading(raw_setup)

        # Build typed domain models
        props_info = self._parse_properties(raw_properties, detected_version)
        groups = self._parse_groups(parsed_setup, h5_file)
        specimens = self._parse_specimens(parsed_setup)
        probes = self._parse_probes(parsed_setup)
        wedges = self._parse_wedges(parsed_setup)
        data_mappings = self._parse_data_mappings(parsed_setup)

        return NdeDocument(
            file_path=self.file_path,
            file_size_bytes=self.file_path.stat().st_size,
            detected_version=detected_version,
            is_legacy_v3=is_legacy_v3,
            has_private_group=has_private,
            private_root_name=private_root,
            properties=props_info,
            scenario=str(parsed_setup.get("scenario", "General Mapping")),
            groups=groups,
            specimens=specimens,
            probes=probes,
            wedges=wedges,
            data_mappings=data_mappings,
            acquisition_units=list(parsed_setup.get("acquisitionUnits", [])),
            motion_devices=list(parsed_setup.get("motionDevices", [])),
            raw_properties=raw_properties,
            raw_setup=raw_setup,
            validation=validation,
        )

    @staticmethod
    def _extract_v3_properties(h5_file: h5py.File, raw_setup: dict[str, Any]) -> dict[str, Any]:
        def _attr_str(*keys: str, default: str = "") -> str:
            for k in keys:
                if k in h5_file.attrs:
                    val = h5_file.attrs[k]
                    if isinstance(val, bytes):
                        return val.decode("utf-8", errors="replace").strip()
                    if isinstance(val, np.ndarray):
                        item = val.item()
                        return item.decode("utf-8", errors="replace").strip() if isinstance(item, bytes) else str(item).strip()
                    return str(val).strip()
            return default

        ver = str(raw_setup.get("version") or _attr_str("Format version", "formatVersion", default="3.3.0"))
        orig_ver = _attr_str("Original Format version", "creationFormatVersion", default=ver)
        cdate = normalize_rfc3339(_attr_str("Date created", "creationDate", default="2024-01-01T00:00:00Z"))
        mdate = _attr_str("Date modified", "modificationDate", default="")

        file_obj: dict[str, Any] = {
            "createdByAppName": _attr_str("Original Application name", "Application name", "createdByAppName", default="MXU"),
            "createdByAppVersion": _attr_str("Original Application version", "Application version", "createdByAppVersion"),
            "createdByAppCompany": _attr_str("Original Company name", "Company name", "createdByAppCompany"),
            "creationDate": cdate,
            "creationFormatVersion": orig_ver,
            "modifiedByAppName": _attr_str("Application name", "modifiedByAppName"),
            "modifiedByAppVersion": _attr_str("Application version", "modifiedByAppVersion"),
            "modifiedByAppCompany": _attr_str("Company name", "modifiedByAppCompany"),
            "formatVersion": ver,
            "notice": _attr_str("Notice", "notice"),
        }
        if mdate:
            file_obj["modificationDate"] = normalize_rfc3339(mdate)
        file_obj = {k: v for k, v in file_obj.items() if isinstance(v, str) and len(v) > 0}

        return {
            "$schema": f"./Properties-Schema-{ver}.json",
            "file": file_obj,
            "methods": ["UT"],
        }

    @staticmethod
    def _parse_properties(raw: dict[str, Any], detected_version: str) -> PropertiesInfo:
        f = raw.get("file", {})
        return PropertiesInfo(
            schema_ref=str(raw.get("$schema", "")),
            format_version=str(f.get("formatVersion", detected_version)),
            creation_date=str(f.get("creationDate", "")),
            created_by_app_name=str(f.get("createdByAppName", "")),
            created_by_app_version=str(f.get("createdByAppVersion", "")),
            created_by_app_company=str(f.get("createdByAppCompany", "")),
            creation_format_version=str(f.get("creationFormatVersion", "")),
            modified_by_app_name=str(f.get("modifiedByAppName", "")),
            modified_by_app_version=str(f.get("modifiedByAppVersion", "")),
            modified_by_app_company=str(f.get("modifiedByAppCompany", "")),
            modification_date=str(f.get("modificationDate", "")),
            notice=str(f.get("notice", "")),
            description=str(f.get("description", "")),
            methods=list(raw.get("methods", ["UT"])),
        )

    @classmethod
    def _parse_groups(cls, raw_setup: dict[str, Any], h5_file: h5py.File) -> list[GroupInfo]:
        groups_out: list[GroupInfo] = []
        for g in raw_setup.get("groups", []):
            gid = int(g.get("id", 0))
            name = str(g.get("name", f"GR-{gid + 1}"))
            processes = [cls._parse_process(p) for p in g.get("processes", [])]

            # Build per-beam lookup from acquisition process if available
            proc_beams: dict[int, dict[str, Any]] = {}
            for p in g.get("processes", []):
                pa = p.get("ultrasonicPhasedArray") or p.get("ultrasonicConventional")
                if isinstance(pa, dict):
                    for idx, b in enumerate(pa.get("beams", [])):
                        proc_beams[int(b.get("id", idx))] = b

            datasets: list[DatasetInfo] = []
            for ds in g.get("datasets", []):
                path = str(ds.get("path", ""))
                h5_shape: tuple[int, ...] = ()
                dtype_str = ""
                if path and path in h5_file and isinstance(h5_file[path], h5py.Dataset):
                    h5_ds = h5_file[path]
                    h5_shape = tuple(int(x) for x in h5_ds.shape)
                    dtype_str = str(h5_ds.dtype)

                dv_raw = ds.get("dataValue", {})
                dv = DataValueInfo(
                    unit=str(dv_raw.get("unit", "Percent")),
                    min_val=float(dv_raw.get("min", 0.0)),
                    max_val=float(dv_raw.get("max", 1.0)),
                    unit_min=float(dv_raw.get("unitMin", 0.0)),
                    unit_max=float(dv_raw.get("unitMax", 100.0)),
                    has_data_mask=int(dv_raw.get("hasData", 1)),
                    saturated_mask=int(dv_raw.get("saturated", 2)),
                    no_synchro_mask=int(dv_raw.get("noSynchro", 4)),
                )

                dims: list[DimensionInfo] = []
                for dim in ds.get("dimensions", []):
                    axis = str(dim.get("axis", ""))
                    if axis == "Beam":
                        beams_list: list[BeamInfo] = []
                        for b_idx, b in enumerate(dim.get("beams", [])):
                            bid = int(b.get("id", b_idx))
                            pb = proc_beams.get(bid, {})
                            beams_list.append(
                                BeamInfo(
                                    beam_id=bid,
                                    velocity=float(b.get("velocity", 3240.0)),
                                    skew_angle=float(b.get("skewAngle", 90.0)),
                                    refracted_angle=float(b.get("refractedAngle", 0.0)),
                                    u_offset=float(b.get("uCoordinateOffset", 0.0)),
                                    v_offset=float(b.get("vCoordinateOffset", 0.0)),
                                    ultrasound_offset=float(b.get("ultrasoundOffset", 0.0)),
                                    beam_delay=float(pb.get("beamDelay", 0.0)),
                                    ascan_start=float(pb.get("ascanStart", 0.0)),
                                    ascan_length=float(
                                        pb.get("ascanLength", pb.get("acanLength", 0.0))
                                    ),
                                    gain_offset=float(pb.get("gainOffset", 0.0)),
                                )
                            )
                        dims.append(
                            DimensionInfo(
                                axis="Beam",
                                quantity=len(beams_list),
                                beams=beams_list,
                            )
                        )
                    else:
                        dims.append(
                            DimensionInfo(
                                axis=axis,
                                quantity=int(dim.get("quantity", 0)),
                                resolution=float(dim.get("resolution", 0.0)),
                                offset=float(dim.get("offset", 0.0)),
                                unit=dim.get("unit"),
                                name=dim.get("name"),
                            )
                        )

                datasets.append(
                    DatasetInfo(
                        dataset_id=int(ds.get("id", 0)),
                        data_class=str(ds.get("dataClass", "")),
                        path=path,
                        data_value=dv,
                        dimensions=dims,
                        name=ds.get("name"),
                        storage_mode=ds.get("storageMode"),
                        dtype_str=dtype_str,
                        hdf5_shape=h5_shape,
                    )
                )

            groups_out.append(
                GroupInfo(
                    group_id=gid,
                    name=name,
                    datasets=datasets,
                    processes=processes,
                )
            )
        return groups_out

    @staticmethod
    def _parse_process(p: dict[str, Any]) -> ProcessInfo:
        pid = int(p.get("id", 0))
        impl = str(p.get("implementation", "Hardware"))
        dm_id = p.get("dataMappingId")

        known_types = (
            "ultrasonicPhasedArray",
            "ultrasonicConventional",
            "ultrasonicMatrixCapture",
            "totalFocusingMethod",
            "ultrasonicGates",
            "ultrasonicTcg",
            "gain",
            "thickness",
            "tfmBoxGates",
            "eddyCurrent",
        )
        proc_type = "unknown"
        payload: Any = {}
        for key in known_types:
            if key in p:
                proc_type = key
                payload = p[key]
                break

        info = ProcessInfo(
            process_id=pid,
            process_type=proc_type,
            implementation=impl,
            data_mapping_id=int(dm_id) if dm_id is not None else None,
            raw=p,
        )

        if proc_type == "ultrasonicPhasedArray" and isinstance(payload, dict):
            info.wave_mode = payload.get("waveMode")
            info.velocity = float(payload["velocity"]) if "velocity" in payload else None
            info.gain_db = float(payload["gain"]) if "gain" in payload else None
            info.rectification = payload.get("rectification")
            info.digitizing_frequency_hz = (
                float(payload["digitizingFrequency"]) if "digitizingFrequency" in payload else None
            )
            pe = payload.get("pulseEcho") or payload.get("pitchCatch") or payload.get("tandem") or {}
            info.probe_id = pe.get("probeId", pe.get("pulserProbeId"))
            for form_key in ("sectorialFormation", "linearFormation", "compoundFormation"):
                if form_key in pe:
                    info.formation_type = form_key
                    form = pe[form_key]
                    angles = form.get("beamRefractedAngles")
                    if isinstance(angles, dict):
                        info.angle_start = float(angles.get("start", 0.0))
                        info.angle_stop = float(angles.get("stop", 0.0))
                        info.angle_step = float(angles.get("step", 1.0))
                    elif "beamRefractedAngle" in form:
                        ang = float(form["beamRefractedAngle"])
                        info.angle_start = ang
                        info.angle_stop = ang
                        info.angle_step = 0.0
                    break
            if isinstance(payload.get("gates"), list):
                info.gates = _parse_gates_list(payload["gates"])

        elif proc_type == "ultrasonicConventional" and isinstance(payload, dict):
            info.wave_mode = payload.get("waveMode")
            info.velocity = float(payload["velocity"]) if "velocity" in payload else None
            info.gain_db = float(payload["gain"]) if "gain" in payload else None
            info.rectification = payload.get("rectification")
            info.digitizing_frequency_hz = (
                float(payload["digitizingFrequency"]) if "digitizingFrequency" in payload else None
            )
            pe = payload.get("pulseEcho") or payload.get("pitchCatch") or {}
            info.probe_id = pe.get("probeId", pe.get("pulserProbeId"))
            if isinstance(payload.get("gates"), list):
                info.gates = _parse_gates_list(payload["gates"])

        elif proc_type == "ultrasonicGates" and isinstance(payload, list):
            info.gates = _parse_gates_list(payload)

        elif proc_type == "gain" and isinstance(payload, (int, float)):
            info.gain_db = float(payload)

        return info

    @staticmethod
    def _parse_specimens(raw_setup: dict[str, Any]) -> list[SpecimenInfo]:
        out: list[SpecimenInfo] = []
        for s in raw_setup.get("specimens", []):
            sid = int(s.get("id", 0))
            geom_type = "unspecifiedGeometry"
            geom: dict[str, Any] = {}
            for key in ("plateGeometry", "pipeGeometry", "barGeometry", "unspecifiedGeometry"):
                if key in s:
                    geom_type = key
                    geom = s[key]
                    break

            mat = geom.get("material", {})
            lw = mat.get("longitudinalWave", {})
            tw = mat.get("transversalVerticalWave") or mat.get("transversalWave") or {}

            weld_obj = s.get("weldGeometry")
            weld_info: WeldGeometryInfo | None = None
            if isinstance(weld_obj, dict):
                upper = weld_obj.get("upperCap", {})
                lower = weld_obj.get("lowerCap", {})
                land = weld_obj.get("land", {})
                root = weld_obj.get("root", {})
                hot_pass = weld_obj.get("hotPass", {})
                fills = [
                    (float(fi.get("angle", 0.0)), float(fi.get("height", 0.0)))
                    for fi in weld_obj.get("fills", [])
                ]
                weld_info = WeldGeometryInfo(
                    weld_angle=float(weld_obj.get("weldAngle", 30.0)),
                    bevel_shape=str(weld_obj.get("bevelShape", "V")),
                    symmetry=str(weld_obj.get("symmetry", "Symmetric")),
                    offset=float(weld_obj.get("offset", 0.0)),
                    haz_width=float(weld_obj.get("heatAffectedZoneWidth", 0.0)),
                    upper_cap_width=float(upper.get("width", 0.0)),
                    upper_cap_height=float(upper.get("height", 0.0)),
                    lower_cap_width=float(lower.get("width", 0.0)),
                    lower_cap_height=float(lower.get("height", 0.0)),
                    land_height=float(land.get("height", 0.0)),
                    root_angle=float(root["angle"]) if "angle" in root else None,
                    root_height=float(root.get("height", 0.0)),
                    hot_pass_angle=float(hot_pass["angle"]) if "angle" in hot_pass else None,
                    hot_pass_height=float(hot_pass.get("height", 0.0)),
                    fills=fills,
                )

            out.append(
                SpecimenInfo(
                    specimen_id=sid,
                    geometry_type=geom_type,
                    thickness=float(geom.get("thickness", geom.get("diameter", 0.025))),
                    width=float(geom["width"]) if "width" in geom else None,
                    length=float(geom["length"]) if "length" in geom else None,
                    outer_radius=float(geom["outerRadius"]) if "outerRadius" in geom else None,
                    material_name=str(mat.get("name", "Steel")),
                    longitudinal_velocity=float(lw.get("nominalVelocity", 5890.0)),
                    shear_velocity=float(tw.get("nominalVelocity", 3240.0)),
                    weld=weld_info,
                )
            )
        return out

    @staticmethod
    def _parse_probes(raw_setup: dict[str, Any]) -> list[ProbeInfo]:
        out: list[ProbeInfo] = []
        for p in raw_setup.get("probes", []):
            pid = int(p.get("id", 0))
            probe_type = ""
            payload: dict[str, Any] = {}
            for key in (
                "phasedArrayLinear",
                "phasedArrayMatrix",
                "conventionalRound",
                "conventionalRectangular",
                "eddyCurrentProbe",
            ):
                if key in p:
                    probe_type = key
                    payload = p[key]
                    break
            pa_axis = payload.get("primaryAxis", {})
            pitch = float(pa_axis.get("elementLength", 0.0)) + float(pa_axis.get("elementGap", 0.0))
            elem_qty = int(pa_axis.get("elementQuantity", len(payload.get("elements", [])) or 1))
            wa = p.get("wedgeAssociation", {})
            out.append(
                ProbeInfo(
                    probe_id=pid,
                    model=str(p.get("model", "Unknown")),
                    serie=str(p.get("serie", "")),
                    probe_type=probe_type,
                    central_frequency_hz=float(payload.get("centralFrequency", 5e6)),
                    element_count=elem_qty,
                    pitch_m=pitch,
                    wedge_id=int(wa["wedgeId"]) if "wedgeId" in wa else None,
                )
            )
        return out

    @staticmethod
    def _parse_wedges(raw_setup: dict[str, Any]) -> list[WedgeInfo]:
        out: list[WedgeInfo] = []
        for w in raw_setup.get("wedges", []):
            wid = int(w.get("id", 0))
            body = (
                w.get("angleBeamWedge")
                or w.get("flatWedge")
                or w.get("fluidColumn")
                or w.get("eddyCurrentWedge")
                or {}
            )
            mls = body.get("mountingLocations", [{}])
            ml = mls[0] if mls else {}
            pos = w.get("positioning", {})
            out.append(
                WedgeInfo(
                    wedge_id=wid,
                    model=str(w.get("model", "Unknown")),
                    serie=str(w.get("serie", "")),
                    wedge_angle=float(ml.get("wedgeAngle", 0.0)),
                    longitudinal_velocity=float(body.get("longitudinalVelocity", 2330.0)),
                    primary_offset=float(ml.get("primaryOffset", 0.0)),
                    secondary_offset=float(ml.get("secondaryOffset", 0.0)),
                    tertiary_offset=float(ml.get("tertiaryOffset", 0.0)),
                    u_offset=float(pos.get("uCoordinateOffset", 0.0)),
                    v_offset=float(pos.get("vCoordinateOffset", 0.0)),
                    skew_angle=float(pos.get("skewAngle", 90.0)),
                )
            )
        return out

    @staticmethod
    def _parse_data_mappings(raw_setup: dict[str, Any]) -> list[DataMappingInfo]:
        out: list[DataMappingInfo] = []
        for dm in raw_setup.get("dataMappings", []):
            mid = int(dm.get("id", 0))
            sid = int(dm.get("specimenId", 0))
            surf_id = int(dm.get("surfaceId", 0))
            if "discreteGrid" in dm:
                dg = dm["discreteGrid"]
                dims = [
                    DimensionInfo(
                        axis=str(d.get("axis", "")),
                        quantity=int(d.get("quantity", 0)),
                        resolution=float(d.get("resolution", 0.0)),
                        offset=float(d.get("offset", 0.0)),
                        unit=d.get("unit"),
                        name=d.get("name"),
                        motion_device_id=d.get("motionDeviceId"),
                    )
                    for d in dg.get("dimensions", [])
                ]
                out.append(
                    DataMappingInfo(
                        mapping_id=mid,
                        specimen_id=sid,
                        surface_id=surf_id,
                        strategy="discreteGrid",
                        scan_pattern=str(dg.get("scanPattern", "OneLineScan")),
                        u_orientation=str(dg.get("uCoordinateOrientation", "Length")),
                        dimensions=dims,
                    )
                )
            elif "allCycle" in dm:
                ac = dm["allCycle"]
                paths = [str(eds.get("path", "")) for eds in ac.get("datasets", []) if eds.get("path")]
                dims = []
                for eds in ac.get("datasets", []):
                    for d in eds.get("dimensions", []):
                        dims.append(
                            DimensionInfo(
                                axis=str(d.get("axis", "AcquisitionCycle")),
                                quantity=int(d.get("quantity", 0)),
                                motion_device_id=d.get("motionDeviceId"),
                                orientation=d.get("orientation"),
                            )
                        )
                out.append(
                    DataMappingInfo(
                        mapping_id=mid,
                        specimen_id=sid,
                        surface_id=surf_id,
                        strategy="allCycle",
                        dimensions=dims,
                        encoder_dataset_paths=paths,
                    )
                )
        return out


def _parse_gates_list(raw_gates: list[dict[str, Any]]) -> list[GateInfo]:
    out: list[GateInfo] = []
    for g in raw_gates:
        sync = g.get("synchronization", {})
        out.append(
            GateInfo(
                gate_id=int(g.get("id", 0)),
                name=str(g.get("name", f"Gate {g.get('id', 0)}")),
                geometry=str(g.get("geometry", "SoundPath")),
                threshold=float(g.get("threshold", 20.0)),
                threshold_polarity=str(g.get("thresholdPolarity", "Positive")),
                sync_mode=str(sync.get("mode", "Pulse")),
                start=float(g.get("start", 0.0)),
                length=float(g.get("length", 0.0)),
                starts=[float(x) for x in g.get("starts", [])],
                lengths=[float(x) for x in g.get("lengths", [])],
                produce_cscan_data=bool(g.get("produceCscanData", False)),
            )
        )
    return out
