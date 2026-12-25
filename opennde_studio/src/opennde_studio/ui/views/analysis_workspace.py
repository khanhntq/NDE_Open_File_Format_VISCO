"""4-Pane Linked Analysis Workspace combining A-Scan, S-Scan, B-Scan, and C-Scan views."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from opennde_studio.dsp import (
    CScanResult,
    OmniPcReadout,
    SScanReconstructor,
    compute_bscan_scaled,
    compute_cscan_chunked,
    compute_gate_readout,
    compute_weld_overlay,
    scale_values,
)
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.models import GateInfo, GroupInfo, NdeDocument
from opennde_studio.ui.views.ascan_view import AScanView
from opennde_studio.ui.views.bscan_view import BScanView
from opennde_studio.ui.views.cscan_view import CScanView
from opennde_studio.ui.views.sscan_view import SScanView


class AnalysisWorkspace(QWidget):
    """Synchronized Evident OmniPC-style A-B-C-S ultrasonic inspection workspace."""

    readout_updated = Signal(object, object)  # (OmniPcReadout, gain_db: float | None)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reader: NdeFileReader | None = None
        self._doc: NdeDocument | None = None
        self._group: GroupInfo | None = None
        self._reconstructor: SScanReconstructor | None = None
        self._cscan: CScanResult | None = None

        self._scan_idx = 0
        self._beam_idx = 0
        self._v_idx = 0
        self._merged_bscan = True
        self._palette_name = "OmniScan Classic (White BG)"
        self._gate_a_start_s = 8.0e-6
        self._gate_a_len_s = 20.0e-6
        self._gate_a_thresh = 20.0

        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(0)

        self.ascan_view = AScanView()
        self.sscan_view = SScanView()
        self.bscan_view = BScanView()
        self.cscan_view = CScanView()

        self.top_split = QSplitter(Qt.Orientation.Horizontal)
        self.top_split.addWidget(self.ascan_view)
        self.top_split.addWidget(self.sscan_view)
        self.top_split.setSizes([520, 520])

        self.bot_split = QSplitter(Qt.Orientation.Horizontal)
        self.bot_split.addWidget(self.bscan_view)
        self.bot_split.addWidget(self.cscan_view)
        self.bot_split.setSizes([520, 520])

        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.addWidget(self.top_split)
        self.main_split.addWidget(self.bot_split)
        self.main_split.setSizes([380, 340])

        lay.addWidget(self.main_split)

        # Wire linked cursor events
        self.cscan_view.cursor_selected.connect(self._on_cscan_cursor)
        self.bscan_view.scan_index_selected.connect(self._on_scan_selected)
        self.sscan_view.beam_clicked.connect(self._on_beam_selected)

    def set_layout_preset(self, preset: str) -> None:
        if preset == "A-B-C-S":
            self.ascan_view.setVisible(True)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(True)
            self.cscan_view.setVisible(True)
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
        elif preset == "A-C-S":
            self.ascan_view.setVisible(True)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(False)
            self.cscan_view.setVisible(True)
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
        elif preset == "B-S-A":
            self.ascan_view.setVisible(True)
            self.sscan_view.setVisible(True)
            self.bscan_view.setVisible(True)
            self.cscan_view.setVisible(False)
            self.top_split.setVisible(True)
            self.bot_split.setVisible(True)
        elif preset == "C-Scan":
            self.top_split.setVisible(False)
            self.bot_split.setVisible(True)
            self.bscan_view.setVisible(False)
            self.cscan_view.setVisible(True)

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self.cscan_view.set_palette(palette_name)
        self.sscan_view.set_palette(palette_name)
        if self._group and self._group.primary_ascan_dataset:
            is_bip = self._group.primary_ascan_dataset.data_value.unit_min < 0.0
            self.bscan_view.set_palette(palette_name, is_bipolar=is_bip)

    def set_merged_bscan(self, merged: bool) -> None:
        self._merged_bscan = merged
        self._refresh_bscan()

    def set_weld_overlay_visible(self, visible: bool) -> None:
        self.sscan_view.set_weld_overlay_visible(visible)

    def set_cscan_mode(self, mode: str) -> None:
        self.cscan_view.set_display_mode(mode)

    def set_gate_a(self, start_us: float, length_us: float, threshold_pct: float) -> None:
        self._gate_a_start_s = start_us * 1e-6
        self._gate_a_len_s = length_us * 1e-6
        self._gate_a_thresh = threshold_pct
        self._refresh_cscan()
        self._refresh_slice_views()

    def load_reader(self, reader: NdeFileReader, group_index: int = 0) -> tuple[float, float, float]:
        """Bind an open NdeFileReader to the 4 views. Returns initial Gate A (start_us, len_us, thr)."""
        self._reader = reader
        self._doc = reader.document
        return self.select_group(group_index)

    def select_group(self, group_index: int) -> tuple[float, float, float]:
        if self._reader is None or self._doc is None or not self._doc.groups:
            return (8.0, 20.0, 20.0)

        idx = int(np.clip(group_index, 0, len(self._doc.groups) - 1))
        self._group = self._doc.groups[idx]
        ds = self._group.primary_ascan_dataset
        if ds is None:
            self.status_message.emit(f"Group {self._group.name} không có dataset AScanAmplitude.")
            return (8.0, 20.0, 20.0)

        # Initialize Gate A from group metadata or full ultrasound window
        us_dim = ds.ultrasound_dimension
        if self._group.gates:
            g0 = self._group.gates[0]
            self._gate_a_start_s = g0.start
            self._gate_a_len_s = g0.length
            self._gate_a_thresh = g0.threshold
        elif us_dim is not None:
            self._gate_a_start_s = us_dim.offset
            self._gate_a_len_s = us_dim.quantity * us_dim.resolution
            self._gate_a_thresh = 20.0

        # Build fast S-Scan LUT & Weld Overlay
        thickness_mm = (
            self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
        )
        self._reconstructor = SScanReconstructor(ds, nx=320, ny=240, thickness_mm=thickness_mm)
        overlay = compute_weld_overlay(
            self._doc.primary_specimen, max_depth_mm=self._reconstructor.w_max_mm
        )
        self.sscan_view.configure_geometry(
            self._reconstructor,
            overlay,
            group_name=self._group.name,
            modality_label=self._group.modality_label,
        )

        # Compute C-Scan & B-Scan
        self._refresh_cscan()

        # Position initial cursor cleanly on the strongest indication (or center of weld)
        if self._cscan is not None and np.any(np.isfinite(self._cscan.peak_amp_pct)):
            flat_best = int(np.nanargmax(self._cscan.peak_amp_pct))
            best_s, best_sec = np.unravel_index(flat_best, self._cscan.peak_amp_pct.shape)
            self._scan_idx = int(best_s)
            if ds.beam_dimension:
                self._beam_idx = int(best_sec)
            else:
                self._beam_idx = 0
                self._v_idx = int(best_sec)
        else:
            self._scan_idx = (ds.scan_dimension.quantity // 2) if ds.scan_dimension else 0
            self._beam_idx = (len(ds.beam_dimension.beams) // 2) if ds.beam_dimension else 0

        self._refresh_bscan()
        self._refresh_slice_views()
        return (self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh)

    def _active_gate_a(self) -> GateInfo:
        is_bipolar = (
            self._group is not None
            and self._group.primary_ascan_dataset is not None
            and self._group.primary_ascan_dataset.data_value.unit_min < 0.0
        )
        return GateInfo(
            gate_id=0,
            name="Gate A",
            geometry="SoundPath",
            threshold=self._gate_a_thresh,
            threshold_polarity="Absolute" if is_bipolar else "Positive",
            start=self._gate_a_start_s,
            length=self._gate_a_len_s,
        )

    def _refresh_cscan(self) -> None:
        if self._reader is None or self._group is None:
            return
        gate_a = self._active_gate_a()
        self._cscan = compute_cscan_chunked(
            self._reader,
            self._group,
            gate=gate_a,
            gate_start_s=self._gate_a_start_s,
            gate_length_s=self._gate_a_len_s,
            v_index=self._v_idx,
        )
        gate_desc = f"Gate A [{self._gate_a_start_s * 1e6:.1f}–{(self._gate_a_start_s + self._gate_a_len_s) * 1e6:.1f} µs]"
        self.cscan_view.set_cscan(self._cscan, group_name=self._group.name, gate_desc=gate_desc)

    def _refresh_bscan(self) -> None:
        if self._reader is None or self._group is None or self._group.primary_ascan_dataset is None:
            return
        ds = self._group.primary_ascan_dataset
        bscan, s_mm, d_mm = compute_bscan_scaled(
            self._reader,
            self._group,
            beam_index=self._beam_idx,
            v_index=self._v_idx,
            merged=self._merged_bscan,
        )
        ang = (
            ds.beam_dimension.beams[self._beam_idx].refracted_angle
            if ds.beam_dimension and ds.beam_dimension.beams
            else 0.0
        )
        self.bscan_view.set_bscan_data(
            bscan,
            s_mm,
            d_mm,
            group_name=self._group.name,
            merged=self._merged_bscan,
            angle_deg=ang,
            is_bipolar=ds.data_value.unit_min < 0.0,
            palette_name=self._palette_name,
        )

    def _refresh_slice_views(self) -> None:
        if self._reader is None or self._doc is None or self._group is None:
            return
        ds = self._group.primary_ascan_dataset
        if ds is None or ds.scan_dimension is None or ds.ultrasound_dimension is None:
            return

        scan_dim = ds.scan_dimension
        us_dim = ds.ultrasound_dimension
        self._scan_idx = int(np.clip(self._scan_idx, 0, max(0, scan_dim.quantity - 1)))
        scan_mm = (scan_dim.offset + self._scan_idx * scan_dim.resolution) * 1000.0

        raw_slice = self._reader.read_scan_slice(ds, self._scan_idx, self._v_idx)

        # S-Scan update (if PAUT beams exist)
        if self._reconstructor is not None and self._reconstructor.enabled and raw_slice.ndim == 2:
            sscan_img = self._reconstructor.reconstruct(raw_slice)
            self.sscan_view.update_sscan(sscan_img, self._beam_idx)
        elif self._reconstructor is not None:
            self.sscan_view.update_sscan(self._reconstructor.reconstruct(raw_slice), 0)

        # Extract 1D A-Scan for active beam
        beam = None
        if ds.beam_dimension and ds.beam_dimension.beams and raw_slice.ndim >= 2:
            self._beam_idx = int(np.clip(self._beam_idx, 0, len(ds.beam_dimension.beams) - 1))
            beam = ds.beam_dimension.beams[self._beam_idx]
            raw_1d = raw_slice[self._beam_idx]
        else:
            raw_1d = raw_slice.ravel()

        ascan_scaled = scale_values(raw_1d, ds.data_value)
        time_us = (us_dim.offset + np.arange(us_dim.quantity, dtype=np.float64) * us_dim.resolution) * 1e6

        # Read status bitfield at active (scan, beam)
        status_val: int | None = None
        status_dv = None
        st_ds = self._group.ascan_status_dataset
        if st_ds is not None and st_ds.path in self._reader.h5:
            st_slice = self._reader.read_status_slice(st_ds, self._scan_idx, self._v_idx)
            status_dv = st_ds.data_value
            if st_slice.ndim >= 1 and st_slice.size > self._beam_idx:
                status_val = int(st_slice.ravel()[self._beam_idx])
            elif st_slice.size > 0:
                status_val = int(st_slice.ravel()[0])

        thickness_mm = (
            self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
        )
        gate_a = self._active_gate_a()
        ro: OmniPcReadout = compute_gate_readout(
            ascan_scaled,
            us_dim.offset,
            us_dim.resolution,
            beam.velocity if beam else self._group.velocity,
            scan_mm=scan_mm,
            index_mm=0.0,
            thickness_mm=thickness_mm,
            beam=beam,
            gate=gate_a,
            gate_start_s=self._gate_a_start_s,
            gate_length_s=self._gate_a_len_s,
            beam_idx=self._beam_idx,
            status_val=status_val,
            status_dv=status_dv,
        )

        # Gate B overlay if present in group
        gate_b_tuple = None
        if len(self._group.gates) >= 2:
            gb = self._group.gates[1]
            gate_b_tuple = (gb.start * 1e6, gb.length * 1e6, gb.threshold)

        peak_pt = (
            (float(time_us[ro.peak_sample_idx]), float(ascan_scaled[ro.peak_sample_idx]))
            if ro.has_data and time_us.size > ro.peak_sample_idx
            else None
        )
        self.ascan_view.update_waveform(
            time_us,
            ascan_scaled,
            group_name=self._group.name,
            angle_deg=ro.angle_deg,
            scan_mm=scan_mm,
            gate_a=(self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh),
            gate_b=gate_b_tuple,
            peak_pt=peak_pt,
            is_bipolar=ds.data_value.unit_min < 0.0,
            has_data=ro.has_data,
        )

        # Sync crosshairs on C-Scan and B-Scan
        sec_val = (
            float(self._cscan.secondary_coords[min(self._beam_idx, len(self._cscan.secondary_coords) - 1)])
            if self._cscan is not None and self._cscan.secondary_coords.size
            else 0.0
        )
        self.cscan_view.set_cursor(scan_mm, sec_val)
        self.bscan_view.set_scan_position_mm(scan_mm)

        proc = self._group.primary_acquisition_process
        self.readout_updated.emit(ro, proc.gain_db if proc else None)
        self.status_message.emit(
            f"Frame {self._scan_idx + 1}/{scan_dim.quantity}  |  Scan: {scan_mm:.1f} mm  |  "
            f"Gate A: {ro.amp_pct:.1f}% @ DA1={ro.da1_mm:.2f} mm  |  Active: {self._group.name}"
        )

    # ------------------------------------------------------------------
    # Interactive Cursor Slots
    # ------------------------------------------------------------------

    def _on_cscan_cursor(self, scan_idx: int, sec_idx: int) -> None:
        beam_changed = sec_idx != self._beam_idx
        self._scan_idx = scan_idx
        if self._group and self._group.primary_ascan_dataset and self._group.primary_ascan_dataset.beam_dimension:
            self._beam_idx = sec_idx
        else:
            self._v_idx = sec_idx
        if beam_changed and not self._merged_bscan:
            self._refresh_bscan()
        self._refresh_slice_views()

    def _on_scan_selected(self, scan_idx: int) -> None:
        self._scan_idx = scan_idx
        self._refresh_slice_views()

    def _on_beam_selected(self, beam_idx: int) -> None:
        if beam_idx != self._beam_idx:
            self._beam_idx = beam_idx
            if not self._merged_bscan:
                self._refresh_bscan()
            self._refresh_slice_views()
