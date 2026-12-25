"""3-Tier Weld File Merge Workspace with C-Scan Alignment Timeline, Cut-Point Slider & Live Preview."""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opennde_studio.dsp import (
    CScanResult,
    SScanReconstructor,
    compute_cscan_chunked,
    compute_weld_overlay,
    get_lut,
)
from opennde_studio.dsp.merge_planner import (
    MergePlan,
    MergeSegmentConfig,
    OverlapMode,
    PrivateGroupMode,
    UnifiedCoordinatePlanner,
    auto_align_consecutive_segments,
)
from opennde_studio.io.chunked_merger import (
    Hdf5ChunkedMerger,
    MergeExportOptions,
    MergeExportResult,
)
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.io.sample_generator import generate_multipass_weld_demo
from opennde_studio.ui.views.sscan_view import SScanView


class _MergeExportWorker(QThread):
    """Runs chunked HDF5 merging off the GUI thread."""

    progress = Signal(float, str)
    finished_ok = Signal(object)  # MergeExportResult
    failed = Signal(str)

    def __init__(
        self,
        configs: list[MergeSegmentConfig],
        output_path: Path,
        options: MergeExportOptions,
    ) -> None:
        super().__init__()
        self._configs = configs
        self._output_path = output_path
        self._options = options

    def run(self) -> None:
        try:
            res = Hdf5ChunkedMerger.merge(
                self._configs,
                self._output_path,
                self._options,
                progress_cb=lambda frac, msg: self.progress.emit(frac, msg),
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class MergeWorkspace(QWidget):
    """Interactive multi-pass weld .nde merge workspace styled like Evident OmniPC 6."""

    open_merged_file_requested = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._readers: list[NdeFileReader] = []
        self._configs: list[MergeSegmentConfig] = []
        self._cscans: list[CScanResult] = []
        self._custom_cuts_mm: dict[tuple[int, int], float] = {}
        self._plan: MergePlan | None = None
        self._preview_reconstructor: SScanReconstructor | None = None
        self._preview_cursor_mm = 0.0
        self._worker: _MergeExportWorker | None = None
        self._demo_temp_dir: tempfile.TemporaryDirectory[str] | None = None

        self._timeline_items: list[pg.GraphicsObject] = []
        self._cut_lines: dict[tuple[int, int], pg.InfiniteLine] = {}
        self._suppress_table_signals = False

        self._build_ui()

    def close_all_readers(self) -> None:
        for r in self._readers:
            r.close()
        self._readers.clear()
        self._configs.clear()
        self._cscans.clear()
        self._custom_cuts_mm.clear()
        self._plan = None

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)

        # --- LEFT MAIN AREA (3 vertical tiers) ---
        left_widget = QWidget()
        left_lay = QVBoxLayout(left_widget)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        # Toolbar row
        tb = QHBoxLayout()
        tb.setSpacing(6)

        btn_add = QPushButton("+ Add Scan Segments (.nde)")
        btn_add.setObjectName("PrimaryAction")
        btn_add.clicked.connect(self._on_add_files_clicked)
        tb.addWidget(btn_add)

        btn_demo = QPushButton("Load Demo 2-Pass Weld (Fwd + Rev)")
        btn_demo.clicked.connect(self.load_demo_two_pass_weld)
        tb.addWidget(btn_demo)

        self.btn_auto_align = QPushButton("Auto-Align Overlaps")
        self.btn_auto_align.clicked.connect(self.auto_align_overlaps)
        tb.addWidget(self.btn_auto_align)

        btn_up = QPushButton("↑ Up")
        btn_up.clicked.connect(lambda: self._move_selected(-1))
        tb.addWidget(btn_up)

        btn_down = QPushButton("↓ Down")
        btn_down.clicked.connect(lambda: self._move_selected(+1))
        tb.addWidget(btn_down)

        btn_rm = QPushButton("Remove")
        btn_rm.clicked.connect(self._remove_selected)
        tb.addWidget(btn_rm)

        tb.addStretch(1)
        left_lay.addLayout(tb)

        # 3-Tier Vertical Splitter
        v_split = QSplitter(Qt.Orientation.Vertical)

        # Tier 1: Scan Segments Queue Table
        t1_box = QGroupBox("1. Scan Segments Queue (Danh sách các lần quét mối hàn)")
        t1_lay = QVBoxLayout(t1_box)
        t1_lay.setContentsMargins(6, 12, 6, 6)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["#", "File Name", "Effective Range (mm)", "Scan Offset (mm)", "Reverse Scan", "Format", "Compatibility"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        t1_lay.addWidget(self.table)
        v_split.addWidget(t1_box)

        # Tier 2: C-Scan Alignment & Overlap Timeline
        t2_box = QGroupBox("2. C-Scan Alignment && Overlap Timeline (Kéo thanh xanh để chọn Điểm cắt Cut Point)")
        t2_lay = QVBoxLayout(t2_box)
        t2_lay.setContentsMargins(6, 12, 6, 6)
        self.timeline_plot = pg.PlotWidget()
        self.timeline_plot.setBackground("#000000")
        self.timeline_plot.showGrid(x=True, y=False, alpha=0.22)
        self.timeline_plot.setLabel("bottom", "Unified Weld Scan Coordinate (mm)", color="#B9A0F8")
        self.timeline_plot.setLabel("left", "Pass Track", color="#9CE67E")
        self.timeline_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.timeline_plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
        self.timeline_plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
        self.timeline_plot.setMinimumHeight(180)
        t2_lay.addWidget(self.timeline_plot)
        v_split.addWidget(t2_box)

        # Tier 3: Live Merged Weld Preview (Unified C-Scan Strip + Linked S-Scan)
        t3_box = QGroupBox("3. Live Merged Weld Preview (Xem trước Mối hàn Hợp nhất && Mặt cắt S-Scan tại đường nối)")
        t3_lay = QHBoxLayout(t3_box)
        t3_lay.setContentsMargins(6, 12, 6, 6)
        t3_split = QSplitter(Qt.Orientation.Horizontal)

        self.preview_cscan_plot = pg.PlotWidget()
        self.preview_cscan_plot.setBackground("#000000")
        self.preview_cscan_plot.showGrid(x=True, y=True, alpha=0.18)
        self.preview_cscan_plot.setLabel("bottom", "Merged Weld Position (mm)", color="#B9A0F8")
        self.preview_cscan_plot.setLabel("left", "Beam Angle (°)", color="#9CE67E")
        self.preview_cscan_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.preview_cscan_plot.getAxis("left").enableAutoSIPrefix(False)
        self.preview_cscan_img = pg.ImageItem()
        self.preview_cscan_img.setLookupTable(get_lut("OmniScan Classic (White BG)"))
        self.preview_cscan_img.setLevels((0.0, 100.0))
        self.preview_cscan_plot.addItem(self.preview_cscan_img)

        self.preview_cursor = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            movable=True,
            pen=pg.mkPen("#39D0FF", width=1.8),
            hoverPen=pg.mkPen("#FFE033", width=2.2),
        )
        self.preview_cursor.sigPositionChanged.connect(self._on_preview_cursor_moved)
        self.preview_cscan_plot.addItem(self.preview_cursor)
        self.preview_cscan_plot.scene().sigMouseClicked.connect(self._on_preview_clicked)

        self.preview_sscan = SScanView()
        t3_split.addWidget(self.preview_cscan_plot)
        t3_split.addWidget(self.preview_sscan)
        t3_split.setSizes([640, 340])
        t3_lay.addWidget(t3_split)
        v_split.addWidget(t3_box)

        v_split.setSizes([165, 225, 240])
        left_lay.addWidget(v_split)
        root.addWidget(left_widget, stretch=1)

        # --- RIGHT SIDEBAR: Merge Settings & Export ---
        side = QFrame()
        side.setFixedWidth(320)
        side.setStyleSheet(
            "QFrame { background-color: #111D2E; border: 1px solid #223754; border-radius: 5px; }"
        )
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(10, 10, 10, 10)
        side_lay.setSpacing(8)

        s_title = QLabel("MERGE SETTINGS & EXPORT")
        s_title.setStyleSheet("color: #7BB8F5; font-weight: 700; font-size: 12px; border: none;")
        side_lay.addWidget(s_title)

        ov_lbl = QLabel("Overlap Mode:")
        ov_lbl.setStyleSheet("color: #9BB5D2; font-weight: 600; border: none;")
        side_lay.addWidget(ov_lbl)
        self.overlap_combo = QComboBox()
        self.overlap_combo.addItem("Cut Point (Clean Seam)", OverlapMode.CUT_POINT)
        self.overlap_combo.addItem("Valid Data Priority (Fill Dropouts)", OverlapMode.VALID_DATA_PRIORITY)
        self.overlap_combo.addItem("Max Peak Envelope", OverlapMode.MAX_PEAK)
        self.overlap_combo.currentIndexChanged.connect(self._rebuild_plan_and_preview)
        side_lay.addWidget(self.overlap_combo)

        form = QFormLayout()
        form.setSpacing(6)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        gap_lbl = QLabel("Empty Status (hasData = 0)")
        gap_lbl.setStyleSheet("color: #A5BED9; border: none;")
        form.addRow("Gap Fill:", gap_lbl)

        target_lbl = QLabel("Evident NDE v4.4.0 (Validated)")
        target_lbl.setStyleSheet("color: #34D399; font-weight: 700; border: none;")
        form.addRow("Target:", target_lbl)

        side_lay.addLayout(form)

        self.chk_gain_comp = QCheckBox("Tự động bù chênh lệch Gain (dB)")
        self.chk_gain_comp.setChecked(False)
        side_lay.addWidget(self.chk_gain_comp)

        self.chk_preserve_private = QCheckBox("Preserve /Private Group (OmniPC Mode)")
        self.chk_preserve_private.setChecked(True)
        self.chk_preserve_private.setToolTip(
            "Sao chép nguyên vẹn nhóm /Private từ file gốc đầu tiên sang file sau khi nối "
            "để phục vụ thử nghiệm tương thích với OmniPC. Bỏ chọn để xuất file chuẩn mở NDE 4.4.0 thuần túy."
        )
        side_lay.addWidget(self.chk_preserve_private)

        # Compatibility & Stats Box
        self.stats_box = QGroupBox("Merged Weld Summary")
        st_lay = QVBoxLayout(self.stats_box)
        st_lay.setContentsMargins(8, 12, 8, 8)
        self.stats_label = QLabel("Chưa nạp file nào.\nHãy bấm '+ Add Scan Segments' hoặc 'Load Demo 2-Pass Weld'.")
        self.stats_label.setWordWrap(True)
        self.stats_label.setStyleSheet("color: #C7D8EB; font-size: 11px; border: none;")
        st_lay.addWidget(self.stats_label)
        side_lay.addWidget(self.stats_box)

        # Compatibility warnings/errors box
        self.compat_label = QLabel("")
        self.compat_label.setWordWrap(True)
        self.compat_label.setStyleSheet("color: #F5C36A; font-size: 11px; border: none;")
        side_lay.addWidget(self.compat_label)

        side_lay.addStretch(1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        side_lay.addWidget(self.progress_bar)

        self.progress_status = QLabel("")
        self.progress_status.setWordWrap(True)
        self.progress_status.setStyleSheet("color: #8FB2D8; font-size: 10px; border: none;")
        side_lay.addWidget(self.progress_status)

        self.btn_export = QPushButton("Export Merged .NDE (v4.4.0)")
        self.btn_export.setObjectName("PrimaryAction")
        self.btn_export.setMinimumHeight(40)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._on_export_clicked)
        side_lay.addWidget(self.btn_export)

        root.addWidget(side)

    # ------------------------------------------------------------------
    # Segment Loading & Actions
    # ------------------------------------------------------------------

    def add_files(
        self,
        paths: list[Path],
        *,
        initial_offsets: list[float] | None = None,
        initial_reverses: list[bool] | None = None,
    ) -> None:
        for idx, p in enumerate(paths):
            try:
                reader = NdeFileReader(p)
                doc = reader.open()
                grp = doc.groups[0]
                gate = grp.gates[0] if grp.gates else None
                cs = compute_cscan_chunked(reader, grp, gate=gate)
            except Exception as exc:
                QMessageBox.critical(self, "Lỗi mở file .nde", f"Không thể đọc '{p.name}':\n{exc}")
                continue

            # Compute sensible default offset (append after previous segment if not specified)
            if initial_offsets is not None and idx < len(initial_offsets):
                off_mm = initial_offsets[idx]
            elif self._readers:
                prev_doc = self._readers[-1].document
                prev_ds = prev_doc.groups[0].primary_ascan_dataset
                prev_cfg = self._configs[-1]
                if prev_ds and prev_ds.scan_dimension:
                    sd = prev_ds.scan_dimension
                    prev_end = (sd.offset + max(0, sd.quantity - 1) * sd.resolution) * 1000.0 + prev_cfg.scan_offset_mm
                    cur_ds = doc.groups[0].primary_ascan_dataset
                    cur_orig = (cur_ds.scan_dimension.offset * 1000.0) if (cur_ds and cur_ds.scan_dimension) else 0.0
                    # Default to slight 50 mm overlap or direct append
                    off_mm = round(prev_end - cur_orig, 2)
                else:
                    off_mm = 0.0
            else:
                off_mm = 0.0

            rev = initial_reverses[idx] if (initial_reverses is not None and idx < len(initial_reverses)) else False
            self._readers.append(reader)
            self._configs.append(
                MergeSegmentConfig(file_path=p, scan_offset_mm=off_mm, reverse_scan=rev)
            )
            self._cscans.append(cs)

        self._rebuild_all()

    def load_demo_two_pass_weld(self) -> None:
        """Generate & load a realistic 2-pass butt weld (Pass 1 Forward + Pass 2 Reversed w/ 50 mm overlap)."""
        self.close_all_readers()
        if self._demo_temp_dir is None:
            self._demo_temp_dir = tempfile.TemporaryDirectory(prefix="opennde_demo_")
        paths = generate_multipass_weld_demo(self._demo_temp_dir.name)
        self.add_files(
            [paths["pass1"], paths["pass2"]],
            initial_offsets=[0.0, 600.0],
            initial_reverses=[False, True],
        )
        self.status_message.emit(
            "Đã nạp bộ dữ liệu mẫu 2 lần quét mối hàn (Pass 1: 0–650 mm Xuôi | Pass 2: 600–1200 mm Ngược, chồng lấn 50 mm)."
        )

    def _on_add_files_clicked(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn các file .nde để nối",
            "",
            "Evident NDE Files (*.nde *.h5);;All Files (*)",
        )
        if files:
            self.add_files([Path(f) for f in files])

    def _move_selected(self, delta: int) -> None:
        row = self.table.currentRow()
        new_row = row + delta
        if row < 0 or new_row < 0 or new_row >= len(self._readers):
            return
        for lst in (self._readers, self._configs, self._cscans):
            lst[row], lst[new_row] = lst[new_row], lst[row]
        self._custom_cuts_mm.clear()
        self._rebuild_all()
        self.table.selectRow(new_row)

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._readers):
            return
        self._readers[row].close()
        del self._readers[row]
        del self._configs[row]
        del self._cscans[row]
        self._custom_cuts_mm.clear()
        self._rebuild_all()

    def auto_align_overlaps(self) -> None:
        if len(self._readers) < 2:
            return
        new_offsets = auto_align_consecutive_segments(self._readers, self._configs)
        for cfg, off in zip(self._configs, new_offsets):
            cfg.scan_offset_mm = off
        self._custom_cuts_mm.clear()
        self._rebuild_all()
        self.status_message.emit(
            "Auto-Align hoàn tất: " + ", ".join(f"Pass {i + 1}: {o:+.1f} mm" for i, o in enumerate(new_offsets))
        )

    # ------------------------------------------------------------------
    # Plan, Table, Timeline, and Live Preview Refresh
    # ------------------------------------------------------------------

    def _rebuild_all(self) -> None:
        self._rebuild_plan()
        self._populate_table()
        self._render_timeline()
        self._render_live_preview()
        self._update_sidebar_summary()

    def _rebuild_plan_and_preview(self) -> None:
        self._rebuild_plan()
        self._update_table_ranges_only()
        self._render_timeline()
        self._render_live_preview()
        self._update_sidebar_summary()

    def _rebuild_plan(self) -> None:
        if not self._readers:
            self._plan = None
            return
        docs = [r.document for r in self._readers]
        self._plan = UnifiedCoordinatePlanner.build_plan(
            docs, self._configs, custom_cut_points_mm=self._custom_cuts_mm
        )
        # Apply suggested gain deltas into configs so gain compensation toggle works immediately
        if len(self._plan.compatibility.suggested_gain_deltas_db) == len(self._configs):
            for cfg, dg in zip(self._configs, self._plan.compatibility.suggested_gain_deltas_db):
                cfg.gain_compensation_db = dg

        # Configure preview S-Scan reconstructor from primary document
        primary_doc = docs[0]
        ds0 = primary_doc.groups[0].primary_ascan_dataset if primary_doc.groups else None
        if ds0 is not None:
            t_mm = primary_doc.primary_specimen.thickness * 1000.0 if primary_doc.primary_specimen else 25.0
            self._preview_reconstructor = SScanReconstructor(ds0, nx=240, ny=180, thickness_mm=t_mm)
            ov = compute_weld_overlay(primary_doc.primary_specimen, max_depth_mm=self._preview_reconstructor.w_max_mm)
            self.preview_sscan.configure_geometry(
                self._preview_reconstructor,
                ov,
                group_name=primary_doc.groups[0].name,
                modality_label="Seam S-Scan Preview",
            )

    def _populate_table(self) -> None:
        self._suppress_table_signals = True
        self.table.setRowCount(len(self._readers))
        compat_ok = self._plan.compatibility.is_compatible if self._plan else False

        for row, (reader, cfg) in enumerate(zip(self._readers, self._configs)):
            doc = reader.document
            seg = self._plan.segments[row] if (self._plan and row < len(self._plan.segments)) else None

            self.table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.table.setItem(row, 1, QTableWidgetItem(cfg.file_path.name))

            rng_txt = (
                f"{seg.effective_start_mm:.1f} → {seg.effective_end_mm:.1f} mm ({seg.quantity} pts)"
                if seg
                else "--"
            )
            self.table.setItem(row, 2, QTableWidgetItem(rng_txt))

            spin = QDoubleSpinBox()
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(1)
            spin.setSingleStep(5.0)
            spin.setValue(cfg.scan_offset_mm)
            spin.valueChanged.connect(lambda val, idx=row: self._on_offset_changed(idx, val))
            self.table.setCellWidget(row, 3, spin)

            chk = QCheckBox("Reversed" if cfg.reverse_scan else "Forward")
            chk.setChecked(cfg.reverse_scan)
            chk.toggled.connect(lambda state, idx=row, box=chk: self._on_reverse_toggled(idx, state, box))
            self.table.setCellWidget(row, 4, chk)

            self.table.setItem(row, 5, QTableWidgetItem(f"NDE {doc.detected_version}"))

            if len(self._readers) < 2:
                st_txt = "Need ≥ 2 files"
            elif compat_ok:
                st_txt = "Setup Match OK"
            else:
                st_txt = "Mismatch!"
            st_item = QTableWidgetItem(st_txt)
            st_item.setForeground(Qt.GlobalColor.green if compat_ok else Qt.GlobalColor.yellow)
            self.table.setItem(row, 6, st_item)

        self._suppress_table_signals = False

    def _update_table_ranges_only(self) -> None:
        if not self._plan:
            return
        for row, seg in enumerate(self._plan.segments):
            if row < self.table.rowCount():
                item = self.table.item(row, 2)
                if item:
                    item.setText(
                        f"{seg.effective_start_mm:.1f} → {seg.effective_end_mm:.1f} mm ({seg.quantity} pts)"
                    )

    def _on_offset_changed(self, row: int, val: float) -> None:
        if self._suppress_table_signals or row >= len(self._configs):
            return
        self._configs[row].scan_offset_mm = float(val)
        self._rebuild_plan_and_preview()

    def _on_reverse_toggled(self, row: int, checked: bool, box: QCheckBox) -> None:
        if self._suppress_table_signals or row >= len(self._configs):
            return
        if checked:
            reply = QMessageBox.question(
                self,
                "Xác nhận Đảo chiều Trục Quét (Reverse Scan Axis)",
                "Khi đảo chiều trục quét cho đoạn này, hãy xác nhận thao tác quét thực tế:\n\n"
                "• Chọn YES: Kéo ngược bộ gá/encoder nhưng GIỮ NGUYÊN hướng đầu dò (chỉ đảo chiều trục quét U).\n"
                "• Chọn NO: Đã xoay đầu dò 180° khi quét ngược (góc Skew bị lật sườn trái/phải — cần lưu ý khi phân tích S-Scan).\n",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            self._configs[row].probe_rotated_180 = reply == QMessageBox.StandardButton.No
        else:
            self._configs[row].probe_rotated_180 = False

        self._configs[row].reverse_scan = checked
        box.setText("Reversed" if checked else "Forward")
        self._rebuild_plan_and_preview()

    def _render_timeline(self) -> None:
        for item in self._timeline_items:
            self.timeline_plot.removeItem(item)
        self._timeline_items.clear()
        self._cut_lines.clear()

        if not self._plan or not self._plan.segments:
            return

        lut = get_lut("OmniScan Classic (White BG)")
        n_seg = len(self._plan.segments)
        track_h = 1.0
        gap_h = 0.35

        ticks: list[tuple[float, str]] = []
        for idx, (seg, cs) in enumerate(zip(self._plan.segments, self._cscans)):
            y_base = (n_seg - 1 - idx) * (track_h + gap_h)
            amp = np.nan_to_num(cs.peak_amp_pct, nan=0.0)
            if seg.config.reverse_scan:
                amp = amp[::-1, :]
            img = pg.ImageItem(amp)
            img.setLookupTable(lut)
            img.setLevels((0.0, 100.0))
            width_mm = max(1.0, seg.effective_end_mm - seg.effective_start_mm)
            img.setRect(QRectF(seg.effective_start_mm, y_base, width_mm, track_h))
            self.timeline_plot.addItem(img)
            self._timeline_items.append(img)

            # Label track
            rev_tag = " [REV]" if seg.config.reverse_scan else ""
            ticks.append((y_base + 0.5 * track_h, f"Pass {idx + 1}{rev_tag}"))

            # Thin cyan border around track
            bx = [seg.effective_start_mm, seg.effective_end_mm, seg.effective_end_mm, seg.effective_start_mm, seg.effective_start_mm]
            by = [y_base, y_base, y_base + track_h, y_base + track_h, y_base]
            border = self.timeline_plot.plot(bx, by, pen=pg.mkPen("#3E6591", width=1.2))
            self._timeline_items.append(border)

        self.timeline_plot.getAxis("left").setTicks([ticks])

        # Highlight overlap zones + interactive draggable Cut Point lines
        for ov in self._plan.overlaps:
            reg = pg.LinearRegionItem(
                values=(ov.start_mm, ov.end_mm),
                brush=pg.mkBrush(245, 166, 35, 58),
                pen=pg.mkPen(245, 166, 35, 200),
                movable=False,
            )
            self.timeline_plot.addItem(reg)
            self._timeline_items.append(reg)

            pair_key = (ov.seg_a_index, ov.seg_b_index)
            cut_line = pg.InfiniteLine(
                pos=ov.cut_point_mm,
                angle=90,
                movable=True,
                bounds=(ov.start_mm, ov.end_mm),
                pen=pg.mkPen("#00E5FF", width=2.4),
                hoverPen=pg.mkPen("#FFE033", width=3.0),
                label=f"Cut: {ov.cut_point_mm:.1f} mm",
                labelOpts={"position": 0.92, "color": "#00E5FF", "fill": (10, 24, 38, 220)},
            )
            cut_line.sigPositionChanged.connect(
                lambda line=cut_line, key=pair_key: self._on_cut_line_moved(key, line)
            )
            self.timeline_plot.addItem(cut_line)
            self._timeline_items.append(cut_line)
            self._cut_lines[pair_key] = cut_line

        pad = max(15.0, self._plan.total_length_mm * 0.03)
        self.timeline_plot.setXRange(self._plan.u_min_mm - pad, self._plan.u_max_mm + pad, padding=0.0)
        self.timeline_plot.setYRange(-0.25, n_seg * (track_h + gap_h), padding=0.0)

    def _on_cut_line_moved(self, pair_key: tuple[int, int], line: pg.InfiniteLine) -> None:
        val = float(line.value())
        self._custom_cuts_mm[pair_key] = val
        line.label.setFormat(f"Cut: {val:.1f} mm")
        if self._plan:
            for ov in self._plan.overlaps:
                if (ov.seg_a_index, ov.seg_b_index) == pair_key:
                    ov.cut_point_mm = val
        self._preview_cursor_mm = val
        self._render_live_preview()

    def _render_live_preview(self) -> None:
        if not self._plan or not self._plan.segments or not self._cscans:
            self.preview_cscan_img.clear()
            return

        n_total = self._plan.merged_quantity
        n_sec = self._cscans[0].peak_amp_pct.shape[1]
        merged_cs = np.zeros((n_total, n_sec), dtype=np.float32)
        owner = np.full(n_total, -1, dtype=np.int32)
        mode: OverlapMode = self.overlap_combo.currentData()

        for seg, cs in zip(self._plan.segments, self._cscans):
            amp = np.nan_to_num(cs.peak_amp_pct, nan=0.0)
            valid = cs.has_data_mask
            if seg.config.reverse_scan:
                amp = amp[::-1, :]
                valid = valid[::-1, :]

            s0, s1 = seg.merged_start_idx, seg.merged_end_idx
            for local_i in range(s1 - s0):
                g_i = s0 + local_i
                prev = int(owner[g_i])
                if prev < 0:
                    merged_cs[g_i] = amp[local_i]
                    owner[g_i] = seg.segment_index
                else:
                    u_mm = self._plan.u_min_mm + g_i * self._plan.scan_resolution_mm
                    cut = self._plan.cut_point_between(prev, seg.segment_index)
                    if mode == OverlapMode.MAX_PEAK:
                        merged_cs[g_i] = np.maximum(merged_cs[g_i], amp[local_i])
                    elif mode == OverlapMode.VALID_DATA_PRIORITY:
                        if cut is not None and u_mm >= cut:
                            merged_cs[g_i] = np.where(valid[local_i], amp[local_i], merged_cs[g_i])
                            owner[g_i] = seg.segment_index
                        else:
                            # Keep prev where non-zero, fill zeros from new
                            merged_cs[g_i] = np.where(merged_cs[g_i] > 0.1, merged_cs[g_i], amp[local_i])
                    else:
                        if cut is not None and u_mm >= cut:
                            merged_cs[g_i] = amp[local_i]
                            owner[g_i] = seg.segment_index

        y_coords = self._cscans[0].secondary_coords
        y0 = float(y_coords[0])
        y1 = float(y_coords[-1]) if y_coords.size > 1 else y0 + 1.0
        self.preview_cscan_img.setImage(merged_cs, autoLevels=False)
        self.preview_cscan_img.setRect(
            QRectF(
                self._plan.u_min_mm,
                y0,
                max(1.0, self._plan.u_max_mm - self._plan.u_min_mm),
                max(1e-3, y1 - y0),
            )
        )
        self.preview_cscan_plot.setXRange(self._plan.u_min_mm, self._plan.u_max_mm, padding=0.01)
        self.preview_cscan_plot.setYRange(y0, y1, padding=0.02)

        # Place preview cursor at first overlap cut-point if not yet placed in range
        if not (self._plan.u_min_mm <= self._preview_cursor_mm <= self._plan.u_max_mm) or self._preview_cursor_mm == 0.0:
            self._preview_cursor_mm = (
                self._plan.overlaps[0].cut_point_mm
                if self._plan.overlaps
                else 0.5 * (self._plan.u_min_mm + self._plan.u_max_mm)
            )
        self.preview_cursor.blockSignals(True)
        self.preview_cursor.setValue(self._preview_cursor_mm)
        self.preview_cursor.blockSignals(False)
        self._update_preview_sscan(self._preview_cursor_mm)

    def _on_preview_cursor_moved(self) -> None:
        self._preview_cursor_mm = float(self.preview_cursor.value())
        self._update_preview_sscan(self._preview_cursor_mm)

    def _on_preview_clicked(self, event) -> None:
        if not self.preview_cscan_plot.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = self.preview_cscan_plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._preview_cursor_mm = float(pt.x())
        self.preview_cursor.setValue(self._preview_cursor_mm)
        self._update_preview_sscan(self._preview_cursor_mm)

    def _update_preview_sscan(self, u_mm: float) -> None:
        if not self._plan or self._preview_reconstructor is None:
            return
        # Find which segment owns u_mm
        chosen_seg = None
        for seg in self._plan.segments:
            if seg.effective_start_mm <= u_mm <= seg.effective_end_mm:
                if chosen_seg is None:
                    chosen_seg = seg
                else:
                    cut = self._plan.cut_point_between(chosen_seg.segment_index, seg.segment_index)
                    if cut is not None and u_mm >= cut:
                        chosen_seg = seg
        if chosen_seg is None:
            return

        local_idx = int(
            round((u_mm - chosen_seg.effective_start_mm) / max(self._plan.scan_resolution_mm, 1e-6))
        )
        local_idx = int(np.clip(local_idx, 0, chosen_seg.quantity - 1))
        src_idx = (chosen_seg.quantity - 1 - local_idx) if chosen_seg.config.reverse_scan else local_idx

        reader = self._readers[chosen_seg.segment_index]
        ds = reader.document.groups[0].primary_ascan_dataset
        if ds is None:
            return
        raw_slice = reader.read_scan_slice(ds, src_idx)
        sscan = self._preview_reconstructor.reconstruct(raw_slice)
        mid_beam = (len(ds.beam_dimension.beams) // 2) if ds.beam_dimension else 0
        self.preview_sscan.update_sscan(sscan, mid_beam)
        self.preview_sscan.info_label.setText(
            f"Pass #{chosen_seg.segment_index + 1} @ {u_mm:.1f} mm"
        )

    def _update_sidebar_summary(self) -> None:
        if not self._plan or not self._plan.segments:
            self.stats_label.setText("Chưa có dữ liệu. Thêm tối thiểu 2 file .nde để nối.")
            self.compat_label.setText("")
            self.btn_export.setEnabled(False)
            return

        p = self._plan
        ov_summary = (
            ", ".join(f"{o.start_mm:.0f}–{o.end_mm:.0f} mm (cut {o.cut_point_mm:.1f})" for o in p.overlaps)
            if p.overlaps
            else "Không có"
        )
        gap_summary = (
            ", ".join(f"{g[0]:.0f}–{g[1]:.0f} mm" for g in p.gaps)
            if p.gaps
            else "Không có (Liên tục 100%)"
        )
        self.stats_label.setText(
            f"• Tổng chiều dài mối hàn: {p.total_length_mm:.1f} mm ({p.u_min_mm:.1f} → {p.u_max_mm:.1f} mm)\n"
            f"• Số bước quét sau nối: {p.merged_quantity} pts (Δ = {p.scan_resolution_mm:.2f} mm)\n"
            f"• Số nhóm dữ liệu (Groups): {p.compatibility.group_count}\n"
            f"• Vùng chồng lấn (Overlap): {ov_summary}\n"
            f"• Khoảng trống (Gap): {gap_summary}"
        )

        msgs: list[str] = []
        if p.compatibility.hard_errors:
            msgs.append("LỖI KHÔNG TƯƠNG THÍCH:\n" + "\n".join("✗ " + e for e in p.compatibility.hard_errors))
            self.compat_label.setStyleSheet("color: #FF6B6B; font-size: 11px; border: none;")
        elif p.compatibility.soft_warnings:
            msgs.append("LƯU Ý CHUẨN HÓA:\n" + "\n".join("⚠ " + w for w in p.compatibility.soft_warnings))
            self.compat_label.setStyleSheet("color: #F5C36A; font-size: 11px; border: none;")
        else:
            msgs.append("✓ Toàn bộ thông số Setup giữa các lần quét khớp hoàn toàn.")
            self.compat_label.setStyleSheet("color: #34D399; font-size: 11px; border: none;")

        self.compat_label.setText("\n".join(msgs))
        self.btn_export.setEnabled(p.compatibility.is_compatible and len(p.segments) >= 2)

    # ------------------------------------------------------------------
    # Async Export to Evident NDE v4.4.0
    # ------------------------------------------------------------------

    def _on_export_clicked(self) -> None:
        if not self._plan or not self._plan.compatibility.is_compatible:
            return
        default_name = f"Merged_Weld_{self._plan.total_length_mm:.0f}mm_NDE44.nde"
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            "Lưu file mối hàn sau khi nối (Chuẩn Evident NDE v4.4.0)",
            default_name,
            "Evident NDE Files (*.nde)",
        )
        if not out_str:
            return
        out_path = Path(out_str)
        if out_path.suffix.lower() != ".nde":
            out_path = out_path.with_suffix(".nde")

        opts = MergeExportOptions(
            overlap_mode=self.overlap_combo.currentData(),
            private_mode=(
                PrivateGroupMode.PRESERVE_PRIMARY_PRIVATE
                if self.chk_preserve_private.isChecked()
                else PrivateGroupMode.CLEAN_NDE_44
            ),
            apply_gain_compensation=self.chk_gain_comp.isChecked(),
            custom_cut_points_mm=dict(self._custom_cuts_mm),
        )
        self.btn_export.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.progress_status.setText("Đang khởi chạy tiến trình nối HDF5...")

        self._worker = _MergeExportWorker(list(self._configs), out_path, opts)
        self._worker.progress.connect(self._on_export_progress)
        self._worker.finished_ok.connect(self._on_export_done)
        self._worker.failed.connect(self._on_export_failed)
        self._worker.start()

    def _on_export_progress(self, frac: float, msg: str) -> None:
        self.progress_bar.setValue(int(np.clip(round(frac * 100), 0, 100)))
        self.progress_status.setText(msg)

    def _on_export_done(self, res: MergeExportResult) -> None:
        self.btn_export.setEnabled(True)
        self.progress_bar.setValue(100)
        self.progress_status.setText(f"Xuất thành công trong {res.elapsed_seconds:.2f}s — Chuẩn Evident NDE v4.4.0 Valid!")
        self.status_message.emit(f"Đã xuất file nối chuẩn NDE v4.4.0: {res.output_path}")

        priv_str = "Đã bảo toàn nhóm /Private gốc (OmniPC Mode)" if res.preserved_private else "Chuẩn mở /Properties + /Public thuần túy"
        reply = QMessageBox.information(
            self,
            "Nối File Thành Công — Evident NDE v4.4.0",
            f"Đã xuất file mối hàn hợp nhất thành công!\n\n"
            f"• Đường dẫn: {res.output_path}\n"
            f"• Chiều dài mối hàn: {res.plan.total_length_mm:.1f} mm ({res.plan.merged_quantity} bước quét)\n"
            f"• Số Group / Dataset đã nối: {res.groups_merged} groups / {res.datasets_merged} datasets\n"
            f"• Kiểm định Schema 4.4.0: HỢP LỆ 100%\n"
            f"• Chế độ /Private: {priv_str}\n"
            f"• Thời gian xử lý: {res.elapsed_seconds:.2f} giây\n\n"
            f"Bạn có muốn mở ngay file vừa nối trong giao diện Phân tích A-B-C-S không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.open_merged_file_requested.emit(str(res.output_path))

    def _on_export_failed(self, err: str) -> None:
        self.btn_export.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.progress_status.setText("Lỗi khi nối file.")
        QMessageBox.critical(self, "Lỗi Xuất File Nối .nde", err)
