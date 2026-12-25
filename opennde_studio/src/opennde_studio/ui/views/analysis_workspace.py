"""4-Pane Linked Analysis Workspace combining A-Scan, S-Scan (Single or Dual-Sided 90°+270°), B-Scan, and C-Scan."""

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
        self._dual_groups: list[GroupInfo] = []  # Non-empty when Dual-Sided Combined mode is active
        self._reconstructors: list[SScanReconstructor] = []
        self._cscan: CScanResult | None = None
        self._cscan_source_group_idx: np.ndarray | None = None

        self._scan_idx = 0
        self._beam_idx = 0
        self._v_idx = 0
        self._merged_bscan = True
        self._palette_name = "OmniScan Classic (White BG)"
        self._gate_a_start_s = 8.0e-6
        self._gate_a_len_s = 20.0e-6
        self._gate_a_thresh = 20.0
        self._native_gate_a: GateInfo | None = None
        self._gate_a_custom = False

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

        self.cscan_view.cursor_selected.connect(self._on_cscan_cursor)
        self.bscan_view.scan_index_selected.connect(self._on_scan_selected)
        self.sscan_view.beam_clicked.connect(self._on_beam_selected)

    @staticmethod
    def find_dual_sided_paut_groups(doc: NdeDocument) -> list[GroupInfo]:
        """Return PAUT groups with distinct skew angles if this file contains dual-sided scans."""
        paut_groups: list[tuple[float, GroupInfo]] = []
        for g in doc.groups:
            ds = g.primary_ascan_dataset
            if ds and ds.beam_dimension and ds.beam_dimension.beams:
                skew = ds.beam_dimension.beams[0].skew_angle % 360.0
                paut_groups.append((skew, g))
        if len(paut_groups) < 2:
            return []
        distinct_skews = {round(sk, 1) for sk, _ in paut_groups}
        if len(distinct_skews) < 2:
            return []
        return [g for _, g in paut_groups]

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
        self._gate_a_custom = True
        self._gate_a_start_s = start_us * 1e-6
        self._gate_a_len_s = length_us * 1e-6
        self._gate_a_thresh = threshold_pct
        self._refresh_cscan()
        self._refresh_slice_views()

    def load_reader(
        self,
        reader: NdeFileReader,
        group_index: int = 0,
        *,
        dual_sided_combined: bool = False,
    ) -> tuple[float, float, float]:
        self._reader = reader
        self._doc = reader.document
        if dual_sided_combined:
            return self.select_dual_sided_combined()
        return self.select_group(group_index)

    def select_dual_sided_combined(self) -> tuple[float, float, float]:
        """Display opposite-skew PAUT groups (e.g. 90° + 270°) simultaneously on one S-Scan weld view."""
        if self._reader is None or self._doc is None:
            return (8.0, 20.0, 20.0)
        dual = self.find_dual_sided_paut_groups(self._doc)
        if len(dual) < 2:
            return self.select_group(0)

        self._dual_groups = dual
        self._group = dual[0]
        ds0 = self._group.primary_ascan_dataset
        if ds0 is None:
            return (8.0, 20.0, 20.0)

        self._init_gate_from_group(self._group)
        thickness_mm = (
            self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
        )

        # First compute individual natural bounds, then rebuild all reconstructors on a shared grid!
        probes_recons = [
            SScanReconstructor(g.primary_ascan_dataset, nx=16, ny=16, thickness_mm=thickness_mm)
            for g in dual
            if g.primary_ascan_dataset is not None
        ]
        shared_bounds = (
            min(r.v_min_mm for r in probes_recons),
            max(r.v_max_mm for r in probes_recons),
            min(r.w_min_mm for r in probes_recons),
            max(r.w_max_mm for r in probes_recons),
        )
        self._reconstructors = [
            SScanReconstructor(
                g.primary_ascan_dataset,
                nx=360,
                ny=240,
                thickness_mm=thickness_mm,
                bounds_mm=shared_bounds,
            )
            for g in dual
            if g.primary_ascan_dataset is not None
        ]
        overlay = compute_weld_overlay(self._doc.primary_specimen, max_depth_mm=shared_bounds[3])
        skews_str = " + ".join(
            f"{g.primary_ascan_dataset.beam_dimension.beams[0].skew_angle:.0f}°"
            for g in dual
            if g.primary_ascan_dataset and g.primary_ascan_dataset.beam_dimension
        )
        self.sscan_view.configure_multi_geometry(
            self._reconstructors,
            overlay,
            title_text=f"S-SCAN  (Dual-Sided Combined: {skews_str})",
        )

        self._refresh_cscan()
        self._pick_initial_cursor()
        self._refresh_bscan()
        self._refresh_slice_views()
        return (self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh)

    def select_group(self, group_index: int) -> tuple[float, float, float]:
        if self._reader is None or self._doc is None or not self._doc.groups:
            return (8.0, 20.0, 20.0)

        self._dual_groups = []
        idx = int(np.clip(group_index, 0, len(self._doc.groups) - 1))
        self._group = self._doc.groups[idx]
        ds = self._group.primary_ascan_dataset
        if ds is None:
            self.status_message.emit(f"Group {self._group.name} không có dataset AScanAmplitude.")
            return (8.0, 20.0, 20.0)

        self._init_gate_from_group(self._group)
        thickness_mm = (
            self._doc.primary_specimen.thickness * 1000.0 if self._doc.primary_specimen else 25.0
        )
        recon = SScanReconstructor(ds, nx=320, ny=240, thickness_mm=thickness_mm)
        self._reconstructors = [recon]
        overlay = compute_weld_overlay(self._doc.primary_specimen, max_depth_mm=recon.w_max_mm)
        self.sscan_view.configure_geometry(
            recon,
            overlay,
            group_name=self._group.name,
            modality_label=self._group.modality_label,
        )

        self._refresh_cscan()
        self._pick_initial_cursor()
        self._refresh_bscan()
        self._refresh_slice_views()
        return (self._gate_a_start_s * 1e6, self._gate_a_len_s * 1e6, self._gate_a_thresh)

    def _init_gate_from_group(self, group: GroupInfo) -> None:
        ds = group.primary_ascan_dataset
        us_dim = ds.ultrasound_dimension if ds else None
        beams = ds.beam_dimension.beams if (ds and ds.beam_dimension) else []
        mid_beam = len(beams) // 2 if beams else 0
        beam_t0 = beams[mid_beam].ultrasound_offset if beams else 0.0
        t0_mid = (us_dim.offset if us_dim is not None else 0.0) + beam_t0
        full_len = (us_dim.quantity * us_dim.resolution) if us_dim is not None else 20.0e-6

        self._gate_a_custom = False
        if group.gates:
            g0 = group.gates[0]
            self._native_gate_a = g0
            g_start = g0.start_for_beam(mid_beam)
            g_len = g0.length_for_beam(mid_beam)
            if g_len <= 0.0:
                g_start = t0_mid
                g_len = full_len
            self._gate_a_start_s = g_start
            self._gate_a_len_s = g_len
            self._gate_a_thresh = g0.threshold
        else:
            self._native_gate_a = None
            self._gate_a_start_s = t0_mid
            self._gate_a_len_s = full_len
            self._gate_a_thresh = 20.0

    def _pick_initial_cursor(self) -> None:
        ds = self._group.primary_ascan_dataset if self._group else None
        if self._cscan is not None and np.any(np.isfinite(self._cscan.peak_amp_pct)):
            flat_best = int(np.nanargmax(self._cscan.peak_amp_pct))
            best_s, best_sec = np.unravel_index(flat_best, self._cscan.peak_amp_pct.shape)
            self._scan_idx = int(best_s)
            if ds and ds.beam_dimension:
                self._beam_idx = int(best_sec)
            else:
                self._beam_idx = 0
                self._v_idx = int(best_sec)
        elif ds:
            self._scan_idx = (ds.scan_dimension.quantity // 2) if ds.scan_dimension else 0
            self._beam_idx = (len(ds.beam_dimension.beams) // 2) if ds.beam_dimension else 0

    def _active_gate_a(self) -> GateInfo:
        if not self._gate_a_custom and self._native_gate_a is not None:
            return self._native_gate_a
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
        custom_start = self._gate_a_start_s if self._gate_a_custom else None
        custom_len = self._gate_a_len_s if self._gate_a_custom else None
        if len(self._dual_groups) >= 2:
            # Composite dual-sided C-Scan (max peak across both opposite-skew sides so ALL flaws show!)
            results = [
                compute_cscan_chunked(
                    self._reader,
                    g,
                    gate=gate_a,
                    gate_start_s=custom_start,
                    gate_length_s=custom_len,
                    v_index=self._v_idx,
                )
                for g in self._dual_groups
            ]
            base = results[0]
            comp_amp = base.peak_amp_pct.copy()
            comp_tof = base.peak_tof_us.copy()
            comp_mask = base.has_data_mask.copy()
            src_idx = np.zeros(comp_amp.shape, dtype=np.int32)
            for g_i, r_other in enumerate(results[1:], start=1):
                if r_other.peak_amp_pct.shape == comp_amp.shape:
                    take = np.nan_to_num(r_other.peak_amp_pct, nan=-1.0) > np.nan_to_num(comp_amp, nan=-1.0)
                    comp_amp = np.where(take, r_other.peak_amp_pct, comp_amp)
                    comp_tof = np.where(take, r_other.peak_tof_us, comp_tof)
                    src_idx = np.where(take, g_i, src_idx)
                    comp_mask |= r_other.has_data_mask
            self._cscan_source_group_idx = src_idx
            self._cscan = CScanResult(
                peak_amp_pct=comp_amp,
                peak_tof_us=comp_tof,
                has_data_mask=comp_mask,
                scan_coords_mm=base.scan_coords_mm,
                secondary_coords=base.secondary_coords,
                secondary_label=base.secondary_label,
            )
            title_grp = "Dual-Sided Combined (90° + 270°)"
        else:
            self._cscan_source_group_idx = None
            self._cscan = compute_cscan_chunked(
                self._reader,
                self._group,
                gate=gate_a,
                gate_start_s=custom_start,
                gate_length_s=custom_len,
                v_index=self._v_idx,
            )
            title_grp = self._group.name

        if not self._gate_a_custom and gate_a.starts:
            gate_desc = f"Gate A ({gate_a.geometry}, per-beam)"
        else:
            gate_desc = f"Gate A [{self._gate_a_start_s * 1e6:.1f}–{(self._gate_a_start_s + self._gate_a_len_s) * 1e6:.1f} µs]"
        self.cscan_view.set_cscan(self._cscan, group_name=title_grp, gate_desc=gate_desc)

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
        if len(self._dual_groups) >= 2 and self._merged_bscan:
            for other_g in self._dual_groups[1:]:
                if other_g.primary_ascan_dataset is not None:
                    b2, _, _ = compute_bscan_scaled(
                        self._reader, other_g, beam_index=self._beam_idx, v_index=self._v_idx, merged=True
                    )
                    if b2.shape == bscan.shape:
                        bscan = np.maximum(bscan, b2)

        ang = (
            ds.beam_dimension.beams[self._beam_idx].refracted_angle
            if ds.beam_dimension and ds.beam_dimension.beams
            else 0.0
        )
        grp_lbl = "Dual-Sided Combined" if len(self._dual_groups) >= 2 else self._group.name
        self.bscan_view.set_bscan_data(
            bscan,
            s_mm,
            d_mm,
            group_name=grp_lbl,
            merged=self._merged_bscan,
            angle_deg=ang,
            is_bipolar=ds.data_value.unit_min < 0.0,
            palette_name=self._palette_name,
        )

    def _refresh_slice_views(self) -> None:
        if self._reader is None or self._doc is None or self._group is None:
            return
        ds0 = self._group.primary_ascan_dataset
        if ds0 is None or ds0.scan_dimension is None or ds0.ultrasound_dimension is None:
            return

        scan_dim = ds0.scan_dimension
        self._scan_idx = int(np.clip(self._scan_idx, 0, max(0, scan_dim.quantity - 1)))
        scan_mm = (scan_dim.offset + self._scan_idx * scan_dim.resolution) * 1000.0

        # S-Scan update (single or Dual-Sided Combined!)
        if len(self._dual_groups) >= 2 and len(self._reconstructors) == len(self._dual_groups):
            imgs = []
            b_indices = []
            for grp_i, recon in zip(self._dual_groups, self._reconstructors):
                g_ds = grp_i.primary_ascan_dataset
                if g_ds is None:
                    continue
                r_slice = self._reader.read_scan_slice(g_ds, self._scan_idx, self._v_idx)
                imgs.append(recon.reconstruct(r_slice))
                n_b = len(g_ds.beam_dimension.beams) if g_ds.beam_dimension else 1
                b_indices.append(int(np.clip(self._beam_idx, 0, max(0, n_b - 1))))
            self.sscan_view.update_multi_sscan(imgs, b_indices)
        elif self._reconstructors:
            raw_slice = self._reader.read_scan_slice(ds0, self._scan_idx, self._v_idx)
            self.sscan_view.update_sscan(self._reconstructors[0].reconstruct(raw_slice), self._beam_idx)

        # In Dual-Sided Combined mode, display A-Scan & Readout from whichever side produced the C-Scan peak!
        active_group = self._group
        if (
            len(self._dual_groups) >= 2
            and self._cscan_source_group_idx is not None
            and self._scan_idx < self._cscan_source_group_idx.shape[0]
        ):
            sec_i = int(np.clip(self._beam_idx, 0, self._cscan_source_group_idx.shape[1] - 1))
            dom_idx = int(self._cscan_source_group_idx[self._scan_idx, sec_i])
            if 0 <= dom_idx < len(self._dual_groups):
                active_group = self._dual_groups[dom_idx]

        ds = active_group.primary_ascan_dataset or ds0
        us_dim = ds.ultrasound_dimension
        if us_dim is None:
            return

        raw_slice = self._reader.read_scan_slice(ds, self._scan_idx, self._v_idx)
        beam = None
        if ds.beam_dimension and ds.beam_dimension.beams and raw_slice.ndim >= 2:
            self._beam_idx = int(np.clip(self._beam_idx, 0, len(ds.beam_dimension.beams) - 1))
            beam = ds.beam_dimension.beams[self._beam_idx]
            raw_1d = raw_slice[self._beam_idx]
        else:
            raw_1d = raw_slice.ravel()

        ascan_scaled = scale_values(raw_1d, ds.data_value)
        t0_s = us_dim.offset + (beam.ultrasound_offset if beam else 0.0)
        time_us = (t0_s + np.arange(us_dim.quantity, dtype=np.float64) * us_dim.resolution) * 1e6

        status_val: int | None = None
        status_dv = None
        st_ds = active_group.ascan_status_dataset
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
        custom_start = self._gate_a_start_s if self._gate_a_custom else None
        custom_len = self._gate_a_len_s if self._gate_a_custom else None
        ro: OmniPcReadout = compute_gate_readout(
            ascan_scaled,
            us_dim.offset,
            us_dim.resolution,
            beam.velocity if beam else active_group.velocity,
            scan_mm=scan_mm,
            index_mm=0.0,
            thickness_mm=thickness_mm,
            beam=beam,
            gate=gate_a,
            gate_start_s=custom_start,
            gate_length_s=custom_len,
            beam_idx=self._beam_idx,
            status_val=status_val,
            status_dv=status_dv,
        )

        ga_start_s = self._gate_a_start_s if self._gate_a_custom else gate_a.start_for_beam(self._beam_idx)
        ga_len_s = self._gate_a_len_s if self._gate_a_custom else gate_a.length_for_beam(self._beam_idx)
        if ga_len_s <= 0.0:
            ga_start_s = t0_s
            ga_len_s = us_dim.quantity * us_dim.resolution
        gate_a_tuple = (ga_start_s * 1e6, ga_len_s * 1e6, gate_a.threshold)

        gate_b_tuple = None
        if len(active_group.gates) >= 2:
            gb = active_group.gates[1]
            gb_start = gb.start_for_beam(self._beam_idx)
            gb_len = gb.length_for_beam(self._beam_idx)
            if gb_len > 0.0:
                gate_b_tuple = (gb_start * 1e6, gb_len * 1e6, gb.threshold)

        peak_pt = (
            (float(time_us[ro.peak_sample_idx]), float(ascan_scaled[ro.peak_sample_idx]))
            if ro.has_data and time_us.size > ro.peak_sample_idx
            else None
        )
        self.ascan_view.update_waveform(
            time_us,
            ascan_scaled,
            group_name=active_group.name,
            angle_deg=ro.angle_deg,
            scan_mm=scan_mm,
            gate_a=gate_a_tuple,
            gate_b=gate_b_tuple,
            peak_pt=peak_pt,
            is_bipolar=ds.data_value.unit_min < 0.0,
            has_data=ro.has_data,
        )

        sec_val = (
            float(self._cscan.secondary_coords[min(self._beam_idx, len(self._cscan.secondary_coords) - 1)])
            if self._cscan is not None and self._cscan.secondary_coords.size
            else 0.0
        )
        self.cscan_view.set_cursor(scan_mm, sec_val)
        self.bscan_view.set_scan_position_mm(scan_mm)

        proc = active_group.primary_acquisition_process
        self.readout_updated.emit(ro, proc.gain_db if proc else None)
        mode_tag = f"Dual-Sided ({active_group.name})" if len(self._dual_groups) >= 2 else active_group.name
        self.status_message.emit(
            f"Frame {self._scan_idx + 1}/{scan_dim.quantity}  |  Scan: {scan_mm:.1f} mm  |  "
            f"Gate A: {ro.amp_pct:.1f}% @ DA1={ro.da1_mm:.2f} mm  |  Active: {mode_tag}"
        )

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
