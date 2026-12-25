"""Core data models representing parsed Evident .nde files (v3.x and v4.0–4.4.0)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class DimensionInfo:
    """Single axis metadata from a dataset or discreteGrid."""

    axis: str
    quantity: int
    resolution: float = 0.0
    offset: float = 0.0
    unit: str | None = None
    name: str | None = None
    motion_device_id: int | None = None
    orientation: str | None = None
    beams: list[BeamInfo] = field(default_factory=list)


@dataclass(slots=True)
class BeamInfo:
    """Per-beam geometry and acoustic parameters."""

    beam_id: int
    velocity: float
    skew_angle: float
    refracted_angle: float
    u_offset: float = 0.0
    v_offset: float = 0.0
    ultrasound_offset: float = 0.0
    beam_delay: float = 0.0
    ascan_start: float = 0.0
    ascan_length: float = 0.0
    gain_offset: float = 0.0


@dataclass(slots=True)
class DataValueInfo:
    """Scaling or bitfield semantics for an HDF5 dataset."""

    unit: str
    min_val: float = 0.0
    max_val: float = 1.0
    unit_min: float = 0.0
    unit_max: float = 100.0
    has_data_mask: int = 1
    saturated_mask: int = 2
    no_synchro_mask: int = 4

    @property
    def is_bitfield(self) -> bool:
        return self.unit == "Bitfield"


@dataclass(slots=True)
class DatasetInfo:
    """Metadata for a single HDF5 dataset under a group."""

    dataset_id: int
    data_class: str
    path: str
    data_value: DataValueInfo
    dimensions: list[DimensionInfo]
    name: str | None = None
    storage_mode: str | None = None
    dtype_str: str = ""
    hdf5_shape: tuple[int, ...] = ()

    def axis_index(self, axis_name: str) -> int | None:
        for idx, dim in enumerate(self.dimensions):
            if dim.axis == axis_name:
                return idx
        return None

    def get_dimension(self, axis_name: str) -> DimensionInfo | None:
        for dim in self.dimensions:
            if dim.axis == axis_name:
                return dim
        return None

    @property
    def scan_axis_index(self) -> int | None:
        """Primary scan axis index (UCoordinate, or VCoordinate if U absent, or AcquisitionCycle)."""
        for candidate in ("UCoordinate", "VCoordinate", "AcquisitionCycle"):
            idx = self.axis_index(candidate)
            if idx is not None:
                return idx
        return None

    @property
    def scan_dimension(self) -> DimensionInfo | None:
        idx = self.scan_axis_index
        return self.dimensions[idx] if idx is not None else None

    @property
    def beam_dimension(self) -> DimensionInfo | None:
        return self.get_dimension("Beam")

    @property
    def ultrasound_dimension(self) -> DimensionInfo | None:
        return self.get_dimension("Ultrasound")


@dataclass(slots=True)
class GateInfo:
    """Ultrasonic gate parameters (single or multi-position per beam)."""

    gate_id: int
    name: str
    geometry: str
    threshold: float
    threshold_polarity: str
    sync_mode: str = "Pulse"
    start: float = 0.0
    length: float = 0.0
    starts: list[float] = field(default_factory=list)
    lengths: list[float] = field(default_factory=list)
    produce_cscan_data: bool = False

    def start_for_beam(self, beam_idx: int) -> float:
        if self.starts:
            return self.starts[min(beam_idx, len(self.starts) - 1)]
        return self.start

    def length_for_beam(self, beam_idx: int) -> float:
        if self.lengths:
            return self.lengths[min(beam_idx, len(self.lengths) - 1)]
        return self.length


@dataclass(slots=True)
class ProcessInfo:
    """Summary of an acquisition or software process within a group."""

    process_id: int
    process_type: str
    implementation: str
    data_mapping_id: int | None = None
    wave_mode: str | None = None
    velocity: float | None = None
    gain_db: float | None = None
    rectification: str | None = None
    digitizing_frequency_hz: float | None = None
    formation_type: str | None = None
    angle_start: float | None = None
    angle_stop: float | None = None
    angle_step: float | None = None
    probe_id: int | None = None
    gates: list[GateInfo] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class GroupInfo:
    """Inspection group containing datasets and acquisition/post processes."""

    group_id: int
    name: str
    datasets: list[DatasetInfo] = field(default_factory=list)
    processes: list[ProcessInfo] = field(default_factory=list)

    @property
    def primary_ascan_dataset(self) -> DatasetInfo | None:
        for ds in self.datasets:
            if ds.data_class == "AScanAmplitude":
                return ds
        return None

    @property
    def ascan_status_dataset(self) -> DatasetInfo | None:
        for ds in self.datasets:
            if ds.data_class == "AScanStatus":
                return ds
        return None

    @property
    def tfm_dataset(self) -> DatasetInfo | None:
        for ds in self.datasets:
            if ds.data_class == "TfmValue":
                return ds
        return None

    @property
    def cscan_peak_dataset(self) -> DatasetInfo | None:
        for ds in self.datasets:
            if ds.data_class == "CScanPeak":
                return ds
        return None

    @property
    def primary_acquisition_process(self) -> ProcessInfo | None:
        for proc in self.processes:
            if proc.process_type in (
                "ultrasonicPhasedArray",
                "ultrasonicConventional",
                "totalFocusingMethod",
                "ultrasonicMatrixCapture",
                "eddyCurrent",
            ):
                return proc
        return self.processes[0] if self.processes else None

    @property
    def gates(self) -> list[GateInfo]:
        out: list[GateInfo] = []
        for proc in self.processes:
            out.extend(proc.gates)
        return out

    @property
    def primary_gate(self) -> GateInfo | None:
        """Return primary inspection gate (Gate A / produceCscanData=True), skipping interface Gate I."""
        all_gates = self.gates
        if not all_gates:
            return None
        for g in all_gates:
            if g.name.strip().lower() in ("gate a", "a"):
                return g
        for g in all_gates:
            if g.produce_cscan_data and g.name.strip().lower() not in ("gate i", "i"):
                return g
        for g in all_gates:
            if g.name.strip().lower() not in ("gate i", "i"):
                return g
        return all_gates[0]

    @property
    def secondary_gate(self) -> GateInfo | None:
        """Return secondary inspection gate (Gate B), distinct from Gate A and interface Gate I."""
        all_gates = self.gates
        if len(all_gates) < 2:
            return None
        prim = self.primary_gate
        for g in all_gates:
            if g is not prim and g.name.strip().lower() in ("gate b", "b"):
                return g
        for g in all_gates:
            if g is not prim and g.name.strip().lower() not in ("gate i", "i"):
                return g
        return None

    @property
    def velocity(self) -> float:
        ds = self.primary_ascan_dataset
        if ds and ds.beam_dimension and ds.beam_dimension.beams:
            return ds.beam_dimension.beams[0].velocity
        proc = self.primary_acquisition_process
        if proc and proc.velocity:
            return proc.velocity
        return 3240.0

    @property
    def modality_label(self) -> str:
        proc = self.primary_acquisition_process
        if not proc:
            return "UT"
        if proc.process_type == "ultrasonicPhasedArray":
            if proc.formation_type == "sectorialFormation" and proc.angle_start is not None:
                return f"PAUT Sectorial ({proc.angle_start:.0f}°–{proc.angle_stop:.0f}°)"
            if proc.formation_type == "linearFormation":
                return "PAUT Linear"
            return "PAUT"
        if proc.process_type == "ultrasonicConventional":
            return "Conventional UT"
        if proc.process_type == "totalFocusingMethod":
            return "TFM / PCI"
        if proc.process_type == "eddyCurrent":
            return "Eddy Current"
        return proc.process_type


@dataclass(slots=True)
class WeldGeometryInfo:
    """Weld cross-section geometry for S-Scan bevel overlay."""

    weld_angle: float
    bevel_shape: str = "V"
    symmetry: str = "Symmetric"
    offset: float = 0.0
    haz_width: float = 0.0
    upper_cap_width: float = 0.0
    upper_cap_height: float = 0.0
    lower_cap_width: float = 0.0
    lower_cap_height: float = 0.0
    land_height: float = 0.0
    root_angle: float | None = None
    root_height: float = 0.0
    hot_pass_angle: float | None = None
    hot_pass_height: float = 0.0
    fills: list[tuple[float, float]] = field(default_factory=list)


@dataclass(slots=True)
class SpecimenInfo:
    """Inspected part geometry and material properties."""

    specimen_id: int
    geometry_type: str  # plateGeometry, pipeGeometry, barGeometry, unspecifiedGeometry
    thickness: float = 0.025
    width: float | None = None
    length: float | None = None
    outer_radius: float | None = None
    material_name: str = "Steel"
    longitudinal_velocity: float = 5890.0
    shear_velocity: float = 3240.0
    weld: WeldGeometryInfo | None = None


@dataclass(slots=True)
class ProbeInfo:
    """Probe metadata."""

    probe_id: int
    model: str
    serie: str = ""
    probe_type: str = ""
    central_frequency_hz: float = 5e6
    element_count: int = 1
    pitch_m: float = 0.0
    wedge_id: int | None = None


@dataclass(slots=True)
class WedgeInfo:
    """Wedge metadata and positioning."""

    wedge_id: int
    model: str
    serie: str = ""
    wedge_angle: float = 0.0
    longitudinal_velocity: float = 2330.0
    primary_offset: float = 0.0
    secondary_offset: float = 0.0
    tertiary_offset: float = 0.0
    u_offset: float = 0.0
    v_offset: float = 0.0
    skew_angle: float = 90.0


@dataclass(slots=True)
class DataMappingInfo:
    """Data mapping metadata (discreteGrid or allCycle)."""

    mapping_id: int
    specimen_id: int
    surface_id: int
    strategy: str  # discreteGrid | allCycle
    scan_pattern: str = ""
    u_orientation: str = ""
    dimensions: list[DimensionInfo] = field(default_factory=list)
    encoder_dataset_paths: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PropertiesInfo:
    """Parsed /Properties metadata."""

    schema_ref: str
    format_version: str
    creation_date: str
    created_by_app_name: str = ""
    created_by_app_version: str = ""
    created_by_app_company: str = ""
    creation_format_version: str = ""
    modified_by_app_name: str = ""
    modified_by_app_version: str = ""
    modified_by_app_company: str = ""
    modification_date: str = ""
    notice: str = ""
    description: str = ""
    methods: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ValidationReport:
    """Schema & HDF5 structural validation report."""

    is_valid_44: bool
    properties_valid: bool
    setup_valid: bool
    hdf5_consistent: bool
    detected_version: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class NdeDocument:
    """Full parsed representation of an open .nde file."""

    file_path: Path
    file_size_bytes: int
    detected_version: str
    is_legacy_v3: bool
    has_private_group: bool
    private_root_name: str | None  # "/Private" or "/Applications"
    properties: PropertiesInfo
    scenario: str
    groups: list[GroupInfo]
    specimens: list[SpecimenInfo]
    probes: list[ProbeInfo]
    wedges: list[WedgeInfo]
    data_mappings: list[DataMappingInfo]
    acquisition_units: list[dict[str, Any]]
    motion_devices: list[dict[str, Any]]
    raw_properties: dict[str, Any]
    raw_setup: dict[str, Any]
    validation: ValidationReport

    def get_group(self, group_id: int) -> GroupInfo | None:
        for g in self.groups:
            if g.group_id == group_id:
                return g
        return None

    def get_probe(self, probe_id: int | None) -> ProbeInfo | None:
        if probe_id is None:
            return self.probes[0] if self.probes else None
        for p in self.probes:
            if p.probe_id == probe_id:
                return p
        return None

    def get_wedge(self, wedge_id: int | None) -> WedgeInfo | None:
        if wedge_id is None:
            return self.wedges[0] if self.wedges else None
        for w in self.wedges:
            if w.wedge_id == wedge_id:
                return w
        return None

    @property
    def primary_specimen(self) -> SpecimenInfo | None:
        return self.specimens[0] if self.specimens else None
