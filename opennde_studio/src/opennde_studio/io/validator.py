"""Evident NDE v4.4.0 JSON Schema & HDF5 structural validator."""

from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import fastjsonschema
import h5py

from opennde_studio.models import ValidationReport


def _locate_schema_dir() -> Path:
    """Locate bundled Evident NDE v4.4.0 schemas (works in dev, wheel, and PyInstaller)."""
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "opennde_studio" / "resources" / "schemas")
        candidates.append(Path(sys._MEIPASS) / "resources" / "schemas")
    pkg_dir = Path(__file__).resolve().parent.parent / "resources" / "schemas"
    candidates.append(pkg_dir)
    # Fallback to repository-level schemas/ directory
    repo_root = Path(__file__).resolve().parents[4] / "schemas"
    candidates.append(repo_root)

    for candidate in candidates:
        if (candidate / "Setup-Schema-4.4.0.json").is_file():
            return candidate
    raise FileNotFoundError(
        "Could not locate Evident NDE v4.4.0 JSON Schemas "
        f"(searched: {[str(c) for c in candidates]})"
    )


@lru_cache(maxsize=1)
def _compiled_validators() -> tuple[Any, Any]:
    schema_dir = _locate_schema_dir()
    with (schema_dir / "Properties-Schema-4.4.0.json").open("r", encoding="utf-8") as fh:
        props_schema = json.load(fh)
    with (schema_dir / "Setup-Schema-4.4.0.json").open("r", encoding="utf-8") as fh:
        setup_schema = json.load(fh)
    return fastjsonschema.compile(props_schema), fastjsonschema.compile(setup_schema)


class NdeSchemaValidator:
    """Validates Properties JSON, Setup JSON, and HDF5 dataset shapes against Evident NDE v4.4.0."""

    @staticmethod
    def validate_properties(properties: dict[str, Any]) -> tuple[bool, list[str]]:
        props_validator, _ = _compiled_validators()
        try:
            props_validator(properties)
            return True, []
        except fastjsonschema.JsonSchemaException as exc:
            return False, [f"Properties JSON error: {exc.message}"]

    @staticmethod
    def validate_setup(setup: dict[str, Any]) -> tuple[bool, list[str]]:
        _, setup_validator = _compiled_validators()
        try:
            setup_validator(setup)
            return True, []
        except fastjsonschema.JsonSchemaException as exc:
            return False, [f"Setup JSON error: {exc.message}"]

    @staticmethod
    def validate_hdf5_consistency(
        h5_file: h5py.File,
        setup: dict[str, Any],
    ) -> tuple[bool, list[str], list[str]]:
        """Check that every dataset path declared in Setup exists in HDF5 with matching shape."""
        errors: list[str] = []
        warnings: list[str] = []

        for group in setup.get("groups", []):
            gid = group.get("id", "?")
            for ds in group.get("datasets", []):
                path = ds.get("path")
                if not path:
                    warnings.append(f"Group {gid} dataset {ds.get('id')} has no HDF5 path.")
                    continue
                if path not in h5_file:
                    errors.append(f"Missing HDF5 dataset declared in Setup: {path}")
                    continue
                h5_ds = h5_file[path]
                if not isinstance(h5_ds, h5py.Dataset):
                    errors.append(f"HDF5 path is not a dataset: {path}")
                    continue
                expected_shape = _expected_shape_from_dimensions(ds.get("dimensions", []))
                if expected_shape and tuple(h5_ds.shape) != tuple(expected_shape):
                    errors.append(
                        f"Shape mismatch for {path}: HDF5={tuple(h5_ds.shape)} "
                        f"vs Setup dimensions={tuple(expected_shape)}"
                    )

        # Also check allCycle encoder datasets if present
        for dm in setup.get("dataMappings", []):
            all_cycle = dm.get("allCycle")
            if not all_cycle:
                continue
            for enc_ds in all_cycle.get("datasets", []):
                path = enc_ds.get("path")
                if path and path not in h5_file:
                    errors.append(f"Missing allCycle encoder dataset: {path}")
                elif path:
                    expected = _expected_shape_from_dimensions(enc_ds.get("dimensions", []))
                    if expected and tuple(h5_file[path].shape) != tuple(expected):
                        errors.append(
                            f"Encoder shape mismatch for {path}: "
                            f"HDF5={tuple(h5_file[path].shape)} vs Setup={tuple(expected)}"
                        )

        return len(errors) == 0, errors, warnings

    @classmethod
    def validate_all(
        cls,
        properties: dict[str, Any],
        setup: dict[str, Any],
        h5_file: h5py.File | None = None,
        detected_version: str = "",
    ) -> ValidationReport:
        props_ok, props_errs = cls.validate_properties(properties)
        setup_ok, setup_errs = cls.validate_setup(setup)
        hdf5_ok = True
        hdf5_errs: list[str] = []
        warnings: list[str] = []

        if h5_file is not None:
            hdf5_ok, hdf5_errs, warnings = cls.validate_hdf5_consistency(h5_file, setup)

        version = detected_version or setup.get("version") or properties.get("file", {}).get("formatVersion", "unknown")
        if version != "4.4.0":
            warnings.append(
                f"Source file uses NDE v{version}; exporting/merging will normalize to NDE v4.4.0."
            )

        all_errors = props_errs + setup_errs + hdf5_errs
        is_valid_44 = props_ok and setup_ok and hdf5_ok and version == "4.4.0"
        return ValidationReport(
            is_valid_44=is_valid_44,
            properties_valid=props_ok,
            setup_valid=setup_ok,
            hdf5_consistent=hdf5_ok,
            detected_version=version,
            errors=all_errors,
            warnings=warnings,
        )


def _expected_shape_from_dimensions(dimensions: list[dict[str, Any]]) -> list[int]:
    shape: list[int] = []
    for dim in dimensions:
        axis = dim.get("axis")
        if axis == "Beam":
            shape.append(len(dim.get("beams", [])))
        elif "quantity" in dim:
            shape.append(int(dim["quantity"]))
    return shape
