"""Tests for NDE Reader, Evident v4.4.0 Schema Validator, and v3.x / v4.x -> v4.4.0 Upgrader."""

from __future__ import annotations

import copy
from pathlib import Path

import h5py
import numpy as np
import pytest

from opennde_studio.io import Nde44Upgrader, NdeFileReader, NdeSchemaValidator
from opennde_studio.io.sample_generator import (
    build_paut_weld_setup_44,
    generate_multipass_weld_demo,
    simulate_paut_weld_arrays,
    write_nde_file,
)


def test_generated_44_master_passes_strict_schema_and_hdf5_checks(tmp_path: Path) -> None:
    paths = generate_multipass_weld_demo(tmp_path)
    with NdeFileReader(paths["master"]) as reader:
        doc = reader.document
        assert doc.detected_version == "4.4.0"
        assert doc.validation.is_valid_44 is True
        assert doc.validation.properties_valid is True
        assert doc.validation.setup_valid is True
        assert doc.validation.hdf5_consistent is True
        assert doc.validation.errors == []
        assert doc.has_private_group is True
        assert doc.private_root_name == "/Private"
        assert len(doc.groups) == 2
        assert doc.primary_specimen is not None
        assert doc.primary_specimen.weld is not None
        assert doc.primary_specimen.weld.bevel_shape == "V"


def test_upgrade_42_missing_datamapping_id_to_valid_44(tmp_path: Path) -> None:
    paths = generate_multipass_weld_demo(tmp_path)
    with NdeFileReader(paths["pass1"]) as reader:
        doc = reader.document
        assert doc.detected_version == "4.2.0"
        assert doc.validation.is_valid_44 is False

        up_props = Nde44Upgrader.upgrade_properties(doc.raw_properties, source_version=doc.detected_version)
        up_setup, notes = Nde44Upgrader.upgrade_setup(doc.raw_setup, h5_file=reader.h5)
        assert any("dataMappingId" in n for n in notes)

        report = NdeSchemaValidator.validate_all(up_props, up_setup, h5_file=reader.h5)
        assert report.is_valid_44 is True, report.errors
        assert up_props["file"]["formatVersion"] == "4.4.0"
        assert up_props["file"]["creationFormatVersion"] == "4.2.0"
        assert up_props["file"]["modifiedByAppName"] == "OpenNDE Studio"
        assert up_props["file"]["modifiedByAppCompany"] == "VISCO"


def test_legacy_v33_file_read_and_upgrade_to_44(tmp_path: Path) -> None:
    props, setup = build_paut_weld_setup_44(
        u_quantity=40, include_tofd_group=False, format_version="3.3.0"
    )
    # Simulate v3.3 layout: /Domain/Setup + /Domain/DataGroups/0/...
    setup_v3 = copy.deepcopy(setup)
    setup_v3["groups"][0]["datasets"][0]["path"] = "/Domain/DataGroups/0/0-AScanAmplitude"
    setup_v3["groups"][0]["datasets"][1]["path"] = "/Domain/DataGroups/0/1-AScanStatus"
    for p in setup_v3["groups"][0]["processes"]:
        p.pop("dataMappingId", None)

    pa_amp, pa_st, _, _ = simulate_paut_weld_arrays(setup, seed=7)
    v3_path = write_nde_file(
        tmp_path / "legacy_v33.nde",
        props,
        setup_v3,
        {
            "/Domain/DataGroups/0/0-AScanAmplitude": pa_amp,
            "/Domain/DataGroups/0/1-AScanStatus": pa_st,
        },
        include_sample_private=True,
        legacy_v3=True,
        validate=False,
    )

    with NdeFileReader(v3_path) as reader:
        doc = reader.document
        assert doc.is_legacy_v3 is True
        assert doc.detected_version == "3.3.0"
        assert doc.has_private_group is True
        assert doc.private_root_name == "/Applications"

        up_props = Nde44Upgrader.upgrade_properties(doc.raw_properties, source_version="3.3.0")
        up_setup, notes = Nde44Upgrader.upgrade_setup(doc.raw_setup)
        assert up_setup["groups"][0]["datasets"][0]["path"] == "/Public/Groups/0/Datasets/0-AScanAmplitude"
        assert any("Migrated legacy v3 path" in n for n in notes)

        rep = NdeSchemaValidator.validate_all(up_props, up_setup)
        assert rep.is_valid_44 is True, rep.errors


def test_validator_detects_hdf5_shape_mismatch(tmp_path: Path) -> None:
    props, setup = build_paut_weld_setup_44(u_quantity=20, include_tofd_group=False)
    pa_amp, pa_st, _, _ = simulate_paut_weld_arrays(setup, seed=11)
    bad_path = tmp_path / "bad_shape.nde"
    # Intentionally write 15 scan steps while Setup declares 20
    write_nde_file(
        bad_path,
        props,
        setup,
        {
            "/Public/Groups/0/Datasets/0-AScanAmplitude": pa_amp[:15],
            "/Public/Groups/0/Datasets/1-AScanStatus": pa_st[:15],
        },
        validate=False,
    )
    with NdeFileReader(bad_path) as reader:
        assert reader.document.validation.hdf5_consistent is False
        assert any("Shape mismatch" in err for err in reader.document.validation.errors)
