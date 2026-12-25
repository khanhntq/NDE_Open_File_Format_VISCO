"""Realistic synthetic Evident NDE v4.4.0 (and legacy v4.2/v3.3) weld inspection .nde generator.

Used for:
- Instant in-app demo data (single weld + 2-pass overlapping/reversed weld segments).
- Bit-exact round-trip split/merge verification tests against official Evident 4.4.0 JSON Schemas.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import h5py
import numpy as np

from opennde_studio.io.validator import NdeSchemaValidator


@dataclass(slots=True)
class FlawSpec:
    """Synthetic ultrasonic flaw placed inside the weld volume (in meters)."""

    u_start: float
    u_end: float
    v_center: float  # lateral distance from weld centerline (m), weld centerline at v = 0
    w_depth: float  # depth from top surface (m), may also appear on 2nd leg if reflected
    amplitude_pct: float = 95.0
    sigma_u: float = 0.008
    sigma_v: float = 0.0022
    sigma_w: float = 0.0014
    label: str = "Flaw"


def default_weld_flaws() -> list[FlawSpec]:
    """Representative weld indications spanning a 1200 mm butt weld (25 mm thick steel plate)."""
    return [
        # Lack of sidewall fusion on the bevel (1st leg)
        FlawSpec(0.180, 0.265, v_center=0.004, w_depth=0.0155, amplitude_pct=96.0, label="LOF-1"),
        # Root crack near bottom of V-bevel
        FlawSpec(0.420, 0.490, v_center=0.000, w_depth=0.0235, amplitude_pct=112.0, label="Root-Crack"),
        # Flaw right inside the 600-650 mm overlap zone to make visual merge alignment obvious!
        FlawSpec(0.610, 0.642, v_center=-0.003, w_depth=0.0125, amplitude_pct=105.0, label="Overlap-Marker"),
        # Mid-wall slag inclusion in Pass 2
        FlawSpec(0.810, 0.895, v_center=0.0035, w_depth=0.0165, amplitude_pct=88.0, label="Slag-2"),
        # Upper bevel LOF near end of weld
        FlawSpec(1.015, 1.075, v_center=0.007, w_depth=0.0085, amplitude_pct=92.0, label="LOF-3"),
    ]


def build_paut_weld_setup_44(
    *,
    u_quantity: int,
    u_resolution: float = 0.002,
    u_offset: float = 0.0,
    num_angles: int = 31,
    angle_start: float = 40.0,
    angle_stop: float = 70.0,
    num_samples: int = 360,
    us_resolution: float = 8e-8,
    us_offset: float = 2.0e-6,
    velocity: float = 3240.0,
    thickness: float = 0.025,
    probe_v_offset: float = -0.038,
    skew_angle: float = 90.0,
    gain_db: float = 28.5,
    include_tofd_group: bool = True,
    format_version: str = "4.4.0",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build valid Evident Properties + Setup dicts for a PAUT (+ optional TOFD) weld scan."""
    angles = np.linspace(angle_start, angle_stop, num_angles)
    angle_step = float(angles[1] - angles[0]) if num_angles > 1 else 1.0
    skew_sign = -1.0 if (180.0 < (skew_angle % 360.0) < 360.0) else 1.0

    # Dataset beam descriptors (for /Public/Groups/0/Datasets/0-AScanAmplitude)
    ds_beams: list[dict[str, Any]] = []
    proc_beams: list[dict[str, Any]] = []
    for idx, ang in enumerate(angles):
        ang_f = round(float(ang), 4)
        # Realistic exit point shift along wedge face as refracted angle increases
        v_exit = float(probe_v_offset + skew_sign * 0.00018 * (ang_f - 55.0))
        ds_beams.append(
            {
                "id": idx,
                "velocity": velocity,
                "skewAngle": skew_angle,
                "refractedAngle": ang_f,
                "uCoordinateOffset": 0.0,
                "vCoordinateOffset": v_exit,
                "ultrasoundOffset": 0.0,
            }
        )
        proc_beams.append(
            {
                "id": idx,
                "skewAngle": skew_angle,
                "refractedAngle": ang_f,
                "beamDelay": 1.45e-5,
                "ascanStart": us_offset,
                "ascanLength": float(num_samples * us_resolution),
                "gainOffset": 0.0,
                "sumGainMode": "Automatic",
                "sumGain": 6.0,
            }
        )

    probe_elements = [
        {
            "id": e,
            "pinId": e,
            "acquisitionUnitId": 0,
            "connectorName": "PA",
            "primaryIndex": e,
            "secondaryIndex": 0,
            "enabled": True,
        }
        for e in range(64)
    ]

    pa_group: dict[str, Any] = {
        "id": 0,
        "name": "PA1 (40°-70°)",
        "datasets": [
            {
                "id": 0,
                "name": "PA1 AScanAmplitude",
                "dataTransformations": [{"processId": 0}],
                "dataClass": "AScanAmplitude",
                "storageMode": "Independent",
                "dataValue": {
                    "min": 0,
                    "max": 32767,
                    "unitMin": 0.0,
                    "unitMax": 200.0,
                    "unit": "Percent",
                },
                "path": "/Public/Groups/0/Datasets/0-AScanAmplitude",
                "dimensions": [
                    {
                        "axis": "UCoordinate",
                        "offset": u_offset,
                        "quantity": u_quantity,
                        "resolution": u_resolution,
                    },
                    {"axis": "Beam", "beams": ds_beams},
                    {
                        "axis": "Ultrasound",
                        "offset": us_offset,
                        "quantity": num_samples,
                        "resolution": us_resolution,
                    },
                ],
            },
            {
                "id": 1,
                "name": "PA1 AScanStatus",
                "dataTransformations": [{"processId": 0}],
                "dataClass": "AScanStatus",
                "storageMode": "Independent",
                "dataValue": {
                    "unit": "Bitfield",
                    "hasData": 1,
                    "saturated": 2,
                    "noSynchro": 4,
                },
                "path": "/Public/Groups/0/Datasets/1-AScanStatus",
                "dimensions": [
                    {
                        "axis": "UCoordinate",
                        "offset": u_offset,
                        "quantity": u_quantity,
                        "resolution": u_resolution,
                    },
                    {"axis": "Beam", "beams": copy.deepcopy(ds_beams)},
                ],
            },
        ],
        "processes": [
            {
                "id": 0,
                "inputs": [],
                "outputs": [
                    {"id": 0, "datasetId": 0, "dataClass": "AScanAmplitude"},
                    {"id": 1, "datasetId": 1, "dataClass": "AScanStatus"},
                ],
                "dataMappingId": 0,
                "implementation": "Hardware",
                "ultrasonicPhasedArray": {
                    "pulseEcho": {
                        "probeId": 0,
                        "sectorialFormation": {
                            "probeFirstElementId": 0,
                            "elementAperture": 16,
                            "beamRefractedAngles": {
                                "start": angle_start,
                                "stop": angle_stop,
                                "step": angle_step,
                            },
                        },
                    },
                    "waveMode": "TransversalVertical",
                    "velocity": velocity,
                    "wedgeDelay": 1.45e-5,
                    "rectification": "Full",
                    "digitizingFrequency": float(1.0 / us_resolution),
                    "ascanSynchroMode": "Pulse",
                    "ascanCompressionFactor": 1,
                    "gain": gain_db,
                    "ultrasoundMode": "TrueDepth",
                    "referenceAmplitude": 80.0,
                    "referenceGain": gain_db,
                    "focusing": {"mode": "TrueDepth", "distance": thickness},
                    "beams": proc_beams,
                    "pulse": {"width": 1.0e-7, "voltage": 115.0, "polarity": "UnipolarNegative"},
                    "digitalBandPassFilter": {
                        "filterType": "BandPass",
                        "lowCutOffFrequency": 2.5e6,
                        "highCutOffFrequency": 7.5e6,
                        "characteristic": "None",
                    },
                },
            },
            {
                "id": 1,
                "inputs": [{"id": 0, "processId": 0}],
                "outputs": [],
                "dataMappingId": 0,
                "implementation": "Software",
                "ultrasonicGates": [
                    {
                        "id": 0,
                        "name": "Gate A",
                        "geometry": "SoundPath",
                        "start": 8.0e-6,
                        "length": 20.0e-6,
                        "threshold": 20.0,
                        "thresholdPolarity": "Positive",
                        "synchronization": {"mode": "Pulse"},
                    },
                    {
                        "id": 1,
                        "name": "Gate B",
                        "geometry": "SoundPath",
                        "start": 16.0e-6,
                        "length": 12.0e-6,
                        "threshold": 15.0,
                        "thresholdPolarity": "Positive",
                        "synchronization": {"mode": "Pulse"},
                    },
                ],
            },
        ],
    }

    groups: list[dict[str, Any]] = [pa_group]
    probes: list[dict[str, Any]] = [
        {
            "id": 0,
            "model": "5L64-A32",
            "serie": "A32",
            "phasedArrayLinear": {
                "centralFrequency": 5_000_000.0,
                "elements": probe_elements,
                "primaryAxis": {
                    "elementGap": 0.0001,
                    "elementQuantity": 64,
                    "elementLength": 0.0005,
                    "referencePoint": -0.0366,
                    "casingLength": 0.04,
                },
                "secondaryAxis": {
                    "elementGap": 0.0,
                    "elementQuantity": 1,
                    "elementLength": 0.01,
                    "referencePoint": 0.0,
                    "casingLength": 0.014,
                },
            },
            "wedgeAssociation": {
                "wedgeId": 0,
                "mountingLocationId": 0,
                "orientation": "Normal",
            },
        }
    ]
    wedges: list[dict[str, Any]] = [
        {
            "id": 0,
            "model": "SA32-N55S",
            "serie": "SA32",
            "angleBeamWedge": {
                "width": 0.03,
                "height": 0.03315,
                "length": 0.0615,
                "longitudinalVelocity": 2330.0,
                "mountingLocations": [
                    {
                        "id": 0,
                        "wedgeAngle": 36.1,
                        "primaryOffset": -0.05552,
                        "secondaryOffset": 0.0,
                        "tertiaryOffset": 0.011,
                    }
                ],
            },
            "positioning": {
                "specimenId": 0,
                "surfaceId": 0,
                "uCoordinateOffset": 0.0,
                "vCoordinateOffset": probe_v_offset,
                "skewAngle": skew_angle,
            },
        }
    ]

    if include_tofd_group:
        tofd_samples = 240
        tofd_dt = 8e-8
        groups.append(
            {
                "id": 1,
                "name": "TOFD-1 (60° L)",
                "datasets": [
                    {
                        "id": 0,
                        "name": "TOFD AScanAmplitude",
                        "dataTransformations": [{"processId": 0}],
                        "dataClass": "AScanAmplitude",
                        "storageMode": "Paintbrush",
                        "dataValue": {
                            "min": -32768,
                            "max": 32767,
                            "unitMin": -100.0,
                            "unitMax": 100.0,
                            "unit": "Percent",
                        },
                        "path": "/Public/Groups/1/Datasets/0-AScanAmplitude",
                        "dimensions": [
                            {
                                "axis": "UCoordinate",
                                "offset": u_offset,
                                "quantity": u_quantity,
                                "resolution": u_resolution,
                            },
                            {
                                "axis": "VCoordinate",
                                "offset": 0.0,
                                "quantity": 1,
                                "resolution": 0.001,
                            },
                            {
                                "axis": "Ultrasound",
                                "offset": 4.0e-6,
                                "quantity": tofd_samples,
                                "resolution": tofd_dt,
                            },
                        ],
                    },
                    {
                        "id": 1,
                        "name": "TOFD AScanStatus",
                        "dataTransformations": [{"processId": 0}],
                        "dataClass": "AScanStatus",
                        "storageMode": "Paintbrush",
                        "dataValue": {
                            "unit": "Bitfield",
                            "hasData": 1,
                            "saturated": 2,
                            "noSynchro": 4,
                        },
                        "path": "/Public/Groups/1/Datasets/1-AScanStatus",
                        "dimensions": [
                            {
                                "axis": "UCoordinate",
                                "offset": u_offset,
                                "quantity": u_quantity,
                                "resolution": u_resolution,
                            },
                            {
                                "axis": "VCoordinate",
                                "offset": 0.0,
                                "quantity": 1,
                                "resolution": 0.001,
                            },
                        ],
                    },
                ],
                "processes": [
                    {
                        "id": 0,
                        "inputs": [],
                        "outputs": [
                            {"id": 0, "datasetId": 0, "dataClass": "AScanAmplitude"},
                            {"id": 1, "datasetId": 1, "dataClass": "AScanStatus"},
                        ],
                        "dataMappingId": 0,
                        "implementation": "Hardware",
                        "ultrasonicConventional": {
                            "pitchCatch": {"pulserProbeId": 1, "receiverProbeId": 2},
                            "waveMode": "Longitudinal",
                            "velocity": 5890.0,
                            "wedgeDelay": 6.5e-6,
                            "digitizingFrequency": float(1.0 / tofd_dt),
                            "rectification": "None",
                            "gain": 46.0,
                            "beams": [
                                {
                                    "id": 0,
                                    "refractedAngle": 60.0,
                                    "ascanStart": 4.0e-6,
                                    "ascanLength": float(tofd_samples * tofd_dt),
                                }
                            ],
                        },
                    }
                ],
            }
        )
        for pid_ut, wid_ut, conn, v_off, skew in (
            (1, 1, "P1", -0.028, 90.0),
            (2, 2, "R1", 0.028, 270.0),
        ):
            probes.append(
                {
                    "id": pid_ut,
                    "model": "5L6-TOFD",
                    "serie": "TOFD",
                    "conventionalRound": {
                        "centralFrequency": 5_000_000.0,
                        "diameter": 0.006,
                        "elements": [
                            {"id": 0, "acquisitionUnitId": 0, "connectorName": conn}
                        ],
                    },
                    "wedgeAssociation": {
                        "wedgeId": wid_ut,
                        "mountingLocationId": 0,
                    },
                }
            )
            wedges.append(
                {
                    "id": wid_ut,
                    "model": "ST1-60L-IHC",
                    "serie": "ST1",
                    "angleBeamWedge": {
                        "width": 0.022,
                        "height": 0.024,
                        "length": 0.036,
                        "longitudinalVelocity": 2330.0,
                        "mountingLocations": [
                            {
                                "id": 0,
                                "wedgeAngle": 20.1,
                                "primaryOffset": -0.018,
                                "secondaryOffset": 0.0,
                                "tertiaryOffset": 0.009,
                            }
                        ],
                    },
                    "positioning": {
                        "specimenId": 0,
                        "surfaceId": 0,
                        "uCoordinateOffset": 0.0,
                        "vCoordinateOffset": v_off,
                        "skewAngle": skew,
                    },
                }
            )

    setup: dict[str, Any] = {
        "$schema": f"./Setup-Schema-{format_version}.json",
        "version": format_version,
        "scenario": "General Weld",
        "groups": groups,
        "acquisitionUnits": [
            {
                "id": 0,
                "platform": "X4",
                "name": "MXU",
                "model": "OmniScan_X4_64x128",
                "serialNumber": "X4-DEMO-0044",
                "acquisitionRate": 120.0,
            }
        ],
        "motionDevices": [
            {
                "id": 0,
                "name": "Scan Encoder",
                "encoder": {
                    "mode": "Quadrature",
                    "stepResolution": 12000.0,
                    "unit": "StepPerMeter",
                    "inverted": False,
                },
            }
        ],
        "dataMappings": [
            {
                "id": 0,
                "specimenId": 0,
                "surfaceId": 0,
                "discreteGrid": {
                    "scanPattern": "OneLineScan",
                    "uCoordinateOrientation": "Length",
                    "dimensions": [
                        {
                            "axis": "UCoordinate",
                            "motionDeviceId": 0,
                            "name": "Scan",
                            "offset": u_offset,
                            "quantity": u_quantity,
                            "resolution": u_resolution,
                        }
                    ],
                },
            }
        ],
        "specimens": [
            {
                "id": 0,
                "plateGeometry": {
                    "width": 0.30,
                    "length": max(0.30, float(u_quantity * u_resolution)),
                    "thickness": thickness,
                    "surfaces": [{"id": 0, "name": "Top"}],
                    "material": {
                        "name": "CarbonSteel_A36",
                        "longitudinalWave": {
                            "nominalVelocity": 5890.0,
                            "attenuationCoefficient": 0.087,
                        },
                        "transversalVerticalWave": {
                            "nominalVelocity": velocity,
                            "attenuationCoefficient": 0.174,
                        },
                        "density": 7850.0,
                    },
                },
                "weldGeometry": {
                    "weldAngle": 30.0,
                    "bevelShape": "V",
                    "symmetry": "Symmetric",
                    "heatAffectedZoneWidth": 0.005,
                    "offset": 0.0,
                    "upperCap": {"width": 0.032, "height": 0.0025},
                    "lowerCap": {"width": 0.008, "height": 0.0015},
                    "land": {"height": 0.002},
                    "root": {"angle": 30.0, "height": 0.003},
                    "fills": [{"angle": 30.0, "height": 0.020}],
                },
            }
        ],
        "probes": probes,
        "wedges": wedges,
    }

    properties: dict[str, Any] = {
        "$schema": f"./Properties-Schema-{format_version}.json",
        "file": {
            "createdByAppName": "MXU",
            "createdByAppVersion": "6.5.0",
            "createdByAppCompany": "Evident",
            "creationDate": "2026-12-20T09:15:00Z",
            "creationFormatVersion": format_version,
            "formatVersion": format_version,
            "description": "Synthetic PAUT + TOFD butt-weld inspection (25 mm Carbon Steel V-groove)",
        },
        "methods": ["UT"],
    }
    return properties, setup


def simulate_paut_weld_arrays(
    setup: dict[str, Any],
    flaws: list[FlawSpec] | None = None,
    *,
    dropout_indices: list[int] | None = None,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Synthesize physically plausible PAUT AScanAmplitude/Status (+ TOFD) arrays."""
    rng = np.random.default_rng(seed)
    flaws = default_weld_flaws() if flaws is None else flaws

    pa_ds = setup["groups"][0]["datasets"][0]
    u_dim, b_dim, us_dim = pa_ds["dimensions"]
    n_u = int(u_dim["quantity"])
    u_res = float(u_dim["resolution"])
    u_off = float(u_dim.get("offset", 0.0))
    beams = b_dim["beams"]
    n_b = len(beams)
    n_s = int(us_dim["quantity"])
    us_res = float(us_dim["resolution"])
    us_off = float(us_dim.get("offset", 0.0))

    thickness = float(setup["specimens"][0]["plateGeometry"]["thickness"])
    u_coords = u_off + np.arange(n_u, dtype=np.float64) * u_res
    t_coords = us_off + np.arange(n_s, dtype=np.float64) * us_res  # seconds

    # Base speckle/grain noise (~4–9% FSH)
    amp_pct = rng.rayleigh(scale=3.0, size=(n_u, n_b, n_s)).astype(np.float32)

    # Precompute physical (v, w) per beam & sample along 1st leg and 2nd leg
    angles_rad = np.deg2rad([b["refractedAngle"] for b in beams])[:, None]  # (B, 1)
    skew_signs = np.array(
        [-1.0 if (180.0 < (float(b.get("skewAngle", 90.0)) % 360.0) < 360.0) else 1.0 for b in beams],
        dtype=np.float64,
    )[:, None]
    v_exits = np.array([b["vCoordinateOffset"] for b in beams], dtype=np.float64)[:, None]
    velocities = np.array([b["velocity"] for b in beams], dtype=np.float64)[:, None]
    sound_path = 0.5 * velocities * t_coords[None, :]  # (B, S) in meters
    v_pos = v_exits + skew_signs * sound_path * np.sin(angles_rad)
    w_raw = sound_path * np.cos(angles_rad)  # unfolded depth (0..2T+)
    # Folded depth for reflections at backwall T
    w_folded = np.where(w_raw <= thickness, w_raw, np.abs(2.0 * thickness - w_raw))

    # Subtle geometric root-bead & cap reflection lines across the entire weld
    root_geom = (
        18.0
        * np.exp(-0.5 * ((v_pos - 0.0) / 0.0022) ** 2)
        * np.exp(-0.5 * ((w_raw - thickness) / 0.0012) ** 2)
    ).astype(np.float32)
    cap_geom = (
        14.0
        * np.exp(-0.5 * ((v_pos - skew_signs * 0.008) / 0.0030) ** 2)
        * np.exp(-0.5 * ((w_raw - 2.0 * thickness) / 0.0015) ** 2)
    ).astype(np.float32)
    amp_pct += (root_geom + cap_geom)[None, :, :]

    # Add each volumetric flaw (with subtle sinusoidal amplitude modulation along weld length)
    for flaw in flaws:
        u_mask_env = np.where(
            (u_coords >= flaw.u_start) & (u_coords <= flaw.u_end),
            1.0,
            np.exp(
                -0.5
                * (
                    np.minimum(np.abs(u_coords - flaw.u_start), np.abs(u_coords - flaw.u_end))
                    / flaw.sigma_u
                )
                ** 2
            ),
        )
        # Smooth bell taper inside flaw length
        u_mid = 0.5 * (flaw.u_start + flaw.u_end)
        half_len = max(0.005, 0.5 * (flaw.u_end - flaw.u_start))
        taper = 0.78 + 0.22 * np.cos(np.clip((u_coords - u_mid) / half_len, -1, 1) * np.pi * 0.5)
        u_profile = (u_mask_env * taper).astype(np.float32)
        active_u = np.where(u_profile > 0.02)[0]
        if active_u.size == 0:
            continue

        # 1st leg + subtle 2nd leg response
        spatial_1st = (
            flaw.amplitude_pct
            * np.exp(-0.5 * ((v_pos - flaw.v_center) / flaw.sigma_v) ** 2)
            * np.exp(-0.5 * ((w_raw - flaw.w_depth) / flaw.sigma_w) ** 2)
        ).astype(np.float32)
        w_2nd = 2.0 * thickness - flaw.w_depth
        spatial_2nd = (
            0.42
            * flaw.amplitude_pct
            * np.exp(-0.5 * ((v_pos - flaw.v_center) / (flaw.sigma_v * 1.3)) ** 2)
            * np.exp(-0.5 * ((w_raw - w_2nd) / (flaw.sigma_w * 1.2)) ** 2)
        ).astype(np.float32)
        spatial_tot = spatial_1st + spatial_2nd
        amp_pct[active_u, :, :] += u_profile[active_u, None, None] * spatial_tot[None, :, :]

    # Quantize to int16 matching [0, 32767] -> [0.0, 200.0] %
    amp_clipped = np.clip(amp_pct, 0.0, 200.0)
    pa_amp = np.round((amp_clipped / 200.0) * 32767.0).astype(np.int16)
    pa_status = np.ones((n_u, n_b), dtype=np.uint8)  # bit 0 = hasData
    # Mark saturated pixels (> 198%)
    sat_mask = np.max(amp_pct, axis=2) >= 198.0
    pa_status[sat_mask] |= 2

    if dropout_indices:
        for idx in dropout_indices:
            if 0 <= idx < n_u:
                pa_amp[idx, :, :] = 0
                pa_status[idx, :] = 0

    # Optional Group 1 TOFD bipolar RF A-scans
    tofd_amp = None
    tofd_status = None
    if len(setup["groups"]) > 1:
        tofd_ds = setup["groups"][1]["datasets"][0]
        n_ts = int(tofd_ds["dimensions"][2]["quantity"])
        t_tofd = float(tofd_ds["dimensions"][2]["offset"]) + np.arange(n_ts) * float(
            tofd_ds["dimensions"][2]["resolution"]
        )
        # Lateral wave at ~6.5 us, backwall echo at ~15.5 us
        lat_wave = 55.0 * np.exp(-0.5 * ((t_tofd - 6.5e-6) / 2.2e-7) ** 2) * np.sin(
            2 * np.pi * 5e6 * (t_tofd - 6.5e-6)
        )
        bw_wave = -72.0 * np.exp(-0.5 * ((t_tofd - 15.8e-6) / 2.6e-7) ** 2) * np.sin(
            2 * np.pi * 5e6 * (t_tofd - 15.8e-6)
        )
        tofd_pct = (
            rng.normal(0.0, 2.0, size=(n_u, 1, n_ts)) + (lat_wave + bw_wave)[None, None, :]
        ).astype(np.float32)

        for flaw in flaws:
            u_env = np.where((u_coords >= flaw.u_start) & (u_coords <= flaw.u_end), 1.0, 0.0)
            active = np.where(u_env > 0)[0]
            if active.size == 0:
                continue
            t_flaw = 6.5e-6 + (flaw.w_depth / thickness) * (15.8e-6 - 6.5e-6)
            diffracted = (
                42.0
                * np.exp(-0.5 * ((t_tofd - t_flaw) / 2.4e-7) ** 2)
                * np.sin(2 * np.pi * 5e6 * (t_tofd - t_flaw))
            ).astype(np.float32)
            tofd_pct[active, 0, :] += diffracted[None, :]

        tofd_amp = np.round(np.clip(tofd_pct / 100.0, -1.0, 1.0) * 32767.0).astype(np.int16)
        tofd_status = np.ones((n_u, 1), dtype=np.uint8)
        if dropout_indices:
            for idx in dropout_indices:
                if 0 <= idx < n_u:
                    tofd_amp[idx, :, :] = 0
                    tofd_status[idx, :] = 0

    return pa_amp, pa_status, tofd_amp, tofd_status


def write_nde_file(
    out_path: str | Path,
    properties: dict[str, Any],
    setup: dict[str, Any],
    datasets_map: dict[str, np.ndarray],
    *,
    include_sample_private: bool = False,
    legacy_v3: bool = False,
    validate: bool = True,
) -> Path:
    """Write a complete .nde HDF5 file with gzip compression."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with h5py.File(out, "w") as h5:
        props_str = json.dumps(properties, indent=2)
        setup_str = json.dumps(setup, indent=2)

        if legacy_v3:
            h5.attrs["formatVersion"] = properties.get("file", {}).get("formatVersion", "3.3.0")
            h5.attrs["creationDate"] = properties.get("file", {}).get("creationDate", "2024-01-01T00:00:00Z")
            h5.attrs["createdByAppName"] = "MXU"
            dom = h5.create_group("Domain")
            dom.create_dataset(
                "Setup",
                data=setup_str.encode("utf-8"),
                dtype=h5py.string_dtype("utf-8", len(setup_str.encode("utf-8"))),
            )
        else:
            h5.create_dataset(
                "Properties",
                data=props_str.encode("utf-8"),
                dtype=h5py.string_dtype("utf-8", len(props_str.encode("utf-8"))),
            )
            pub = h5.create_group("Public")
            pub.create_dataset(
                "Setup",
                data=setup_str.encode("utf-8"),
                dtype=h5py.string_dtype("utf-8", len(setup_str.encode("utf-8"))),
            )

        for ds_path, array in datasets_map.items():
            parent_path, ds_name = ds_path.rsplit("/", 1)
            grp = h5.require_group(parent_path)
            chunks = (min(64, array.shape[0]),) + array.shape[1:] if array.ndim >= 2 and array.shape[0] > 0 else None
            grp.create_dataset(
                ds_name,
                data=array,
                chunks=chunks,
                compression="gzip",
                compression_opts=2,
            )

        if include_sample_private:
            priv = h5.create_group("Applications" if legacy_v3 else "Private")
            ev = priv.create_group("Evident")
            ev.attrs["Instrument"] = "OmniScan X4"
            ev.attrs["MXUVersion"] = "6.5.0"
            ev.create_dataset("OmniScanLayoutState", data=b'{"layout":"A-B-C-S","palette":"OmniScan"}')

        if validate and not legacy_v3:
            report = NdeSchemaValidator.validate_all(properties, setup, h5_file=h5)
            if not report.is_valid_44 and setup.get("version") == "4.4.0":
                raise ValueError(f"Generated .nde failed 4.4.0 validation: {report.errors}")

    return out


def generate_multipass_weld_demo(output_dir: str | Path) -> dict[str, Path]:
    """Generate a realistic 1200 mm butt weld AND split it into 2 overlapping/reversed scan passes.

    Returns dict with keys: 'master', 'pass1', 'pass2'.
    - master: full 0..1200 mm weld (601 steps @ 2 mm resolution), NDE 4.4.0
    - pass1: 0..650 mm Forward (326 steps @ 2 mm), NDE 4.2.0 + /Private (simulates OmniScan X4 pass 1)
    - pass2: 600..1200 mm Reversed & offset reset to 0 mm (301 steps @ 2 mm, 50 mm overlap with pass1),
             NDE 4.2.0 + /Private (simulates OmniScan X4 reverse pass 2)
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    u_res = 0.002  # 2 mm per scan step -> 601 steps = 1200 mm weld
    n_total = 601
    props_master, setup_master = build_paut_weld_setup_44(
        u_quantity=n_total,
        u_resolution=u_res,
        u_offset=0.0,
        include_tofd_group=True,
        format_version="4.4.0",
    )
    pa_amp, pa_status, tofd_amp, tofd_status = simulate_paut_weld_arrays(
        setup_master,
        dropout_indices=[120, 121, 455],  # Realistic brief encoder drop-outs
        seed=2026,
    )

    master_map = {
        "/Public/Groups/0/Datasets/0-AScanAmplitude": pa_amp,
        "/Public/Groups/0/Datasets/1-AScanStatus": pa_status,
        "/Public/Groups/1/Datasets/0-AScanAmplitude": tofd_amp,
        "/Public/Groups/1/Datasets/1-AScanStatus": tofd_status,
    }
    master_path = write_nde_file(
        out / "ButtWeld_25mm_Full_1200mm.nde",
        props_master,
        setup_master,
        master_map,
        include_sample_private=True,
        validate=True,
    )

    # Pass 1: index 0..325 (0 mm .. 650 mm), Forward, saved as NDE 4.2.0 (simulating MXU 6.4/6.5)
    p1_end = 326  # indices 0..325 => 0..650 mm
    props_p1, setup_p1 = build_paut_weld_setup_44(
        u_quantity=p1_end,
        u_resolution=u_res,
        u_offset=0.0,
        include_tofd_group=True,
        format_version="4.2.0",
    )
    # Simulate a realistic pre-4.4 file where processes may omit dataMappingId
    for g in setup_p1["groups"]:
        for p in g["processes"]:
            p.pop("dataMappingId", None)

    p1_map = {
        "/Public/Groups/0/Datasets/0-AScanAmplitude": pa_amp[:p1_end],
        "/Public/Groups/0/Datasets/1-AScanStatus": pa_status[:p1_end],
        "/Public/Groups/1/Datasets/0-AScanAmplitude": tofd_amp[:p1_end],
        "/Public/Groups/1/Datasets/1-AScanStatus": tofd_status[:p1_end],
    }
    pass1_path = write_nde_file(
        out / "Weld_Pass1_0_to_650mm_Fwd.nde",
        props_p1,
        setup_p1,
        p1_map,
        include_sample_private=True,
        validate=False,
    )

    # Pass 2: index 300..600 (600 mm .. 1200 mm -> 50 mm overlap!), REVERSED, offset reset to 0.0
    p2_start = 300  # 600 mm
    p2_len = n_total - p2_start  # 301 steps
    props_p2, setup_p2 = build_paut_weld_setup_44(
        u_quantity=p2_len,
        u_resolution=u_res,
        u_offset=0.0,
        include_tofd_group=True,
        format_version="4.2.0",
    )
    for g in setup_p2["groups"]:
        for p in g["processes"]:
            p.pop("dataMappingId", None)

    p2_map = {
        "/Public/Groups/0/Datasets/0-AScanAmplitude": pa_amp[p2_start:][::-1].copy(),
        "/Public/Groups/0/Datasets/1-AScanStatus": pa_status[p2_start:][::-1].copy(),
        "/Public/Groups/1/Datasets/0-AScanAmplitude": tofd_amp[p2_start:][::-1].copy(),
        "/Public/Groups/1/Datasets/1-AScanStatus": tofd_status[p2_start:][::-1].copy(),
    }
    pass2_path = write_nde_file(
        out / "Weld_Pass2_600_to_1200mm_Rev.nde",
        props_p2,
        setup_p2,
        p2_map,
        include_sample_private=True,
        validate=False,
    )

    return {"master": master_path, "pass1": pass1_path, "pass2": pass2_path}


def generate_dual_sided_weld_demo(output_dir: str | Path) -> dict[str, Path]:
    """Generate a realistic Dual-Sided (Skew 90° & Skew 270°) butt-weld inspection pair.

    Both files start at the exact same weld origin (0.0 mm -> 600.0 mm, 301 steps @ 2 mm):
    - side_a: Left-side scan (Skew 90°, vOffset = -38 mm) revealing right-bevel LOF + root crack.
    - side_b: Right-side scan (Skew 270°, vOffset = +38 mm) revealing left-bevel LOF + root crack.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    u_res = 0.002
    n_u = 301  # 0 .. 600 mm

    flaws_side_a = [
        # Lack of fusion on right bevel (+V), strongly reflective from Skew 90° probe
        FlawSpec(0.140, 0.230, v_center=0.006, w_depth=0.0145, amplitude_pct=102.0, label="LOF-RightBevel"),
        # Root crack at bottom center, visible from BOTH sides
        FlawSpec(0.285, 0.345, v_center=0.000, w_depth=0.0235, amplitude_pct=110.0, label="Root-Crack"),
        # Mid-wall inclusion seen clearly from Side A
        FlawSpec(0.450, 0.515, v_center=0.005, w_depth=0.0160, amplitude_pct=88.0, label="Slag-A"),
    ]
    flaws_side_b = [
        # Lack of fusion on left bevel (-V), strongly reflective from Skew 270° probe
        FlawSpec(0.160, 0.245, v_center=-0.006, w_depth=0.0135, amplitude_pct=98.0, label="LOF-LeftBevel"),
        # Same root crack seen from opposite 270° side
        FlawSpec(0.285, 0.345, v_center=0.000, w_depth=0.0235, amplitude_pct=106.0, label="Root-Crack"),
        # Upper-bevel planar flaw near end of weld seen from Side B
        FlawSpec(0.410, 0.475, v_center=-0.008, w_depth=0.0095, amplitude_pct=95.0, label="LOF-UpperLeft"),
    ]

    props_a, setup_a = build_paut_weld_setup_44(
        u_quantity=n_u,
        u_resolution=u_res,
        u_offset=0.0,
        probe_v_offset=-0.038,
        skew_angle=90.0,
        include_tofd_group=False,
        format_version="4.2.0",
    )
    setup_a["groups"][0]["name"] = "PA1-Left"
    for p in setup_a["groups"][0]["processes"]:
        p.pop("dataMappingId", None)
    amp_a, st_a, _, _ = simulate_paut_weld_arrays(setup_a, flaws=flaws_side_a, seed=90)
    side_a_path = write_nde_file(
        out / "Weld_SideA_Skew90.nde",
        props_a,
        setup_a,
        {
            "/Public/Groups/0/Datasets/0-AScanAmplitude": amp_a,
            "/Public/Groups/0/Datasets/1-AScanStatus": st_a,
        },
        include_sample_private=True,
        validate=False,
    )

    props_b, setup_b = build_paut_weld_setup_44(
        u_quantity=n_u,
        u_resolution=u_res,
        u_offset=0.0,
        probe_v_offset=+0.038,
        skew_angle=270.0,
        include_tofd_group=False,
        format_version="4.2.0",
    )
    setup_b["groups"][0]["name"] = "PA1-Right"
    for p in setup_b["groups"][0]["processes"]:
        p.pop("dataMappingId", None)
    amp_b, st_b, _, _ = simulate_paut_weld_arrays(setup_b, flaws=flaws_side_b, seed=270)
    side_b_path = write_nde_file(
        out / "Weld_SideB_Skew270.nde",
        props_b,
        setup_b,
        {
            "/Public/Groups/0/Datasets/0-AScanAmplitude": amp_b,
            "/Public/Groups/0/Datasets/1-AScanStatus": st_b,
        },
        include_sample_private=True,
        validate=False,
    )

    return {"side_a": side_a_path, "side_b": side_b_path}

