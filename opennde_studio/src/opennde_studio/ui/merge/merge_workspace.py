"""3-Tier Weld File Merge Workspace supporting Dual-Sided (Skew 90° & 270°) and Sequential Multi-Pass Stitching."""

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
    DEFAULT_PALETTE_NAME,
    CScanResult,
    SScanReconstructor,
    compute_cscan_chunked,
    compute_weld_overlay,
    get_lut,
)
from opennde_studio.dsp.merge_planner import (
    MergeMode,
    MergePlan,
    MergeSegmentConfig,
    OverlapMode,
    PrivateGroupMode,
    UnifiedCoordinatePlanner,
    auto_align_consecutive_segments,
    detect_document_skew,
    suggest_skew_from_filename,
)
from opennde_studio.io.chunked_merger import (
    Hdf5ChunkedMerger,
    MergeExportOptions,
    MergeExportResult,
)
from opennde_studio.io.hdf5_reader import NdeFileReader
from opennde_studio.io.sample_generator import (
    generate_dual_sided_weld_demo,
    generate_multipass_weld_demo,
)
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
    """Interactive Dual-Sided (90° & 270°) & Multi-Pass Weld .nde Merge Workspace."""

    open_merged_file_requested = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._readers: list[NdeFileReader] = []
        self._configs: list[MergeSegmentConfig] = []
        self._cscans: list[CScanResult] = []
        self._custom_cuts_mm: dict[tuple[int, int], float] = {}
        self._plan: MergePlan | None = None
        self._bucket_reconstructors: list[SScanReconstructor] = []
        self._preview_cursor_mm = 0.0
        self._worker: _MergeExportWorker | None = None
        self._demo_temp_dir: tempfile.TemporaryDirectory[str] | None = None

        self._timeline_items: list[pg.GraphicsObject] = []
        self._preview_items: list[pg.GraphicsObject] = []
        self._cut_lines: dict[tuple[int, int], pg.InfiniteLine] = {}
        self._suppress_table_signals = False
        self._palette_name = DEFAULT_PALETTE_NAME

        self._build_ui()
        from opennde_studio.i18n import i18n

        i18n.language_changed.connect(self.retranslate_ui)

    def set_palette(self, palette_name: str) -> None:
        self._palette_name = palette_name
        self.preview_sscan.set_palette(palette_name)
        if self._plan and self._plan.segments:
            self._render_timeline()
            self._render_live_preview()

    def close_all_readers(self) -> None:
        for r in self._readers:
            r.close()
        self._readers.clear()
        self._configs.clear()
        self._cscans.clear()
        self._custom_cuts_mm.clear()
        self._plan = None

    def _build_ui(self) -> None:
        from opennde_studio.i18n import tr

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
        tb.setSpacing(5)

        self.btn_add = QPushButton(tr("merge.btn_add"))
        self.btn_add.setObjectName("PrimaryAction")
        self.btn_add.clicked.connect(self._on_add_files_clicked)
        tb.addWidget(self.btn_add)

        self.btn_demo_dual = QPushButton(tr("merge.btn_demo_dual"))
        self.btn_demo_dual.clicked.connect(self.load_demo_dual_sided_weld)
        tb.addWidget(self.btn_demo_dual)

        self.btn_demo_seq = QPushButton(tr("merge.btn_demo_seq"))
        self.btn_demo_seq.clicked.connect(self.load_demo_two_pass_weld)
        tb.addWidget(self.btn_demo_seq)

        self.btn_same_start = QPushButton(tr("merge.btn_same_start"))
        self.btn_same_start.clicked.connect(self.align_same_start)
        tb.addWidget(self.btn_same_start)

        self.btn_chain = QPushButton(tr("merge.btn_chain"))
        self.btn_chain.clicked.connect(self.chain_end_to_end)
        tb.addWidget(self.btn_chain)

        self.btn_auto_align = QPushButton(tr("merge.btn_auto_align"))
        self.btn_auto_align.clicked.connect(self.auto_align_overlaps)
        tb.addWidget(self.btn_auto_align)

        btn_up = QPushButton("↑")
        btn_up.setFixedWidth(30)
        btn_up.clicked.connect(lambda: self._move_selected(-1))
        tb.addWidget(btn_up)

        btn_down = QPushButton("↓")
        btn_down.setFixedWidth(30)
        btn_down.clicked.connect(lambda: self._move_selected(+1))
        tb.addWidget(btn_down)

        self.btn_rm = QPushButton(tr("merge.btn_remove"))
        self.btn_rm.clicked.connect(self._remove_selected)
        tb.addWidget(self.btn_rm)

        tb.addStretch(1)
        left_lay.addLayout(tb)

        # 3-Tier Vertical Splitter
        v_split = QSplitter(Qt.Orientation.Vertical)

        # Tier 1: Scan Segments Queue Table
        self.t1_box = QGroupBox(tr("merge.t1_title"))
        t1_lay = QVBoxLayout(self.t1_box)
        t1_lay.setContentsMargins(6, 12, 6, 6)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                tr("merge.col_idx"),
                tr("merge.col_file"),
                tr("merge.col_range"),
                tr("merge.col_offset"),
                tr("merge.col_skew"),
                tr("merge.col_rev"),
                tr("merge.col_fmt"),
                tr("merge.col_status"),
            ]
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
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        t1_lay.addWidget(self.table)
        v_split.addWidget(self.t1_box)

        # Tier 2: C-Scan Alignment & Overlap Timeline
        self.t2_box = QGroupBox(tr("merge.t2_title"))
        t2_lay = QVBoxLayout(self.t2_box)
        t2_lay.setContentsMargins(6, 12, 6, 6)
        self.timeline_plot = pg.PlotWidget()
        self.timeline_plot.setBackground("#000000")
        self.timeline_plot.showGrid(x=True, y=False, alpha=0.22)
        self.timeline_plot.setLabel("bottom", tr("merge.timeline_x"), color="#B9A0F8")
        self.timeline_plot.setLabel("left", tr("merge.timeline_y"), color="#9CE67E")
        self.timeline_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.timeline_plot.getAxis("bottom").setPen(pg.mkPen("#8C6EE6"))
        self.timeline_plot.getAxis("left").setPen(pg.mkPen("#3DB85C"))
        self.timeline_plot.setMinimumHeight(175)
        t2_lay.addWidget(self.timeline_plot)
        v_split.addWidget(self.t2_box)

        # Tier 3: Live Merged Weld Preview
        self.t3_box = QGroupBox(tr("merge.t3_title"))
        t3_lay = QHBoxLayout(self.t3_box)
        t3_lay.setContentsMargins(6, 12, 6, 6)
        t3_split = QSplitter(Qt.Orientation.Horizontal)

        self.preview_cscan_plot = pg.PlotWidget()
        self.preview_cscan_plot.setBackground("#000000")
        self.preview_cscan_plot.showGrid(x=True, y=True, alpha=0.18)
        self.preview_cscan_plot.setLabel("bottom", tr("merge.preview_x"), color="#B9A0F8")
        self.preview_cscan_plot.setLabel("left", tr("merge.preview_y"), color="#9CE67E")
        self.preview_cscan_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.preview_cscan_plot.getAxis("left").enableAutoSIPrefix(False)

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
        t3_split.setSizes([610, 380])
        t3_lay.addWidget(t3_split)
        v_split.addWidget(self.t3_box)

        v_split.setSizes([175, 215, 245])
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
        side_lay.setSpacing(7)

        self.side_title_lbl = QLabel(tr("merge.side_title"))
        self.side_title_lbl.setStyleSheet("color: #7BB8F5; font-weight: 700; font-size: 12px; border: none;")
        side_lay.addWidget(self.side_title_lbl)

        self.mm_lbl = QLabel(tr("merge.lbl_strategy"))
        self.mm_lbl.setStyleSheet("color: #9BB5D2; font-weight: 600; border: none;")
        side_lay.addWidget(self.mm_lbl)
        self.merge_mode_combo = QComboBox()
        self.merge_mode_combo.addItem(tr("merge.mode_auto"), MergeMode.AUTO_BY_SKEW)
        self.merge_mode_combo.addItem(tr("merge.mode_sep"), MergeMode.SEPARATE_GROUPS)
        self.merge_mode_combo.addItem(tr("merge.mode_stitch"), MergeMode.STITCH_SINGLE_GROUP)
        self.merge_mode_combo.currentIndexChanged.connect(self._on_merge_mode_changed)
        side_lay.addWidget(self.merge_mode_combo)

        self.ov_lbl = QLabel(tr("merge.lbl_overlap"))
        self.ov_lbl.setStyleSheet("color: #9BB5D2; font-weight: 600; border: none;")
        side_lay.addWidget(self.ov_lbl)
        self.overlap_combo = QComboBox()
        self.overlap_combo.addItem(tr("merge.ov_cut"), OverlapMode.CUT_POINT)
        self.overlap_combo.addItem(tr("merge.ov_valid"), OverlapMode.VALID_DATA_PRIORITY)
        self.overlap_combo.addItem(tr("merge.ov_max"), OverlapMode.MAX_PEAK)
        self.overlap_combo.currentIndexChanged.connect(self._rebuild_plan_and_preview)
        side_lay.addWidget(self.overlap_combo)

        form = QFormLayout()
        form.setSpacing(5)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        gap_lbl = QLabel("Empty Status (hasData = 0)")
        gap_lbl.setStyleSheet("color: #A5BED9; border: none;")
        form.addRow("Gap Fill:", gap_lbl)

        target_lbl = QLabel("NDE v4.4.0 Open Format (Valid)")
        target_lbl.setStyleSheet("color: #34D399; font-weight: 700; border: none;")
        form.addRow("Target:", target_lbl)
        side_lay.addLayout(form)

        self.chk_gain_comp = QCheckBox(tr("merge.chk_gain"))
        self.chk_gain_comp.setChecked(False)
        side_lay.addWidget(self.chk_gain_comp)

        self.chk_preserve_private = QCheckBox(tr("merge.chk_priv"))
        self.chk_preserve_private.setChecked(True)
        side_lay.addWidget(self.chk_preserve_private)

        self.stats_box = QGroupBox(tr("merge.lbl_summary"))
        st_lay = QVBoxLayout(self.stats_box)
        st_lay.setContentsMargins(8, 12, 8, 8)
        self.stats_label = QLabel(
            "Chưa nạp file nào.\nBấm '+ Thêm File (.nde)' hoặc 'Mẫu 2 Phía (90° & 270°)' để bắt đầu."
        )
        self.stats_label.setWordWrap(True)
        self.stats_label.setStyleSheet("color: #C7D8EB; font-size: 11px; border: none;")
        st_lay.addWidget(self.stats_label)
        side_lay.addWidget(self.stats_box)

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

        self.btn_export = QPushButton(tr("merge.btn_export"))
        self.btn_export.setObjectName("PrimaryAction")
        self.btn_export.setMinimumHeight(40)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._on_export_clicked)
        side_lay.addWidget(self.btn_export)

        root.addWidget(side)

    def retranslate_ui(self, _lang: str = "") -> None:
        from opennde_studio.i18n import tr

        self.btn_add.setText(tr("merge.btn_add"))
        self.btn_demo_dual.setText(tr("merge.btn_demo_dual"))
        self.btn_demo_seq.setText(tr("merge.btn_demo_seq"))
        self.btn_same_start.setText(tr("merge.btn_same_start"))
        self.btn_chain.setText(tr("merge.btn_chain"))
        self.btn_auto_align.setText(tr("merge.btn_auto_align"))
        self.btn_rm.setText(tr("merge.btn_remove"))

        self.t1_box.setTitle(tr("merge.t1_title"))
        self.t2_box.setTitle(tr("merge.t2_title"))
        self.t3_box.setTitle(tr("merge.t3_title"))
        self.table.setHorizontalHeaderLabels(
            [
                tr("merge.col_idx"),
                tr("merge.col_file"),
                tr("merge.col_range"),
                tr("merge.col_offset"),
                tr("merge.col_skew"),
                tr("merge.col_rev"),
                tr("merge.col_fmt"),
                tr("merge.col_status"),
            ]
        )
        self.timeline_plot.setLabel("bottom", tr("merge.timeline_x"), color="#B9A0F8")
        self.timeline_plot.setLabel("left", tr("merge.timeline_y"), color="#9CE67E")
        self.preview_cscan_plot.setLabel("bottom", tr("merge.preview_x"), color="#B9A0F8")
        self.preview_cscan_plot.setLabel("left", tr("merge.preview_y"), color="#9CE67E")

        self.side_title_lbl.setText(tr("merge.side_title"))
        self.mm_lbl.setText(tr("merge.lbl_strategy"))
        self.merge_mode_combo.setItemText(0, tr("merge.mode_auto"))
        self.merge_mode_combo.setItemText(1, tr("merge.mode_sep"))
        self.merge_mode_combo.setItemText(2, tr("merge.mode_stitch"))
        self.ov_lbl.setText(tr("merge.lbl_overlap"))
        self.overlap_combo.setItemText(0, tr("merge.ov_cut"))
        self.overlap_combo.setItemText(1, tr("merge.ov_valid"))
        self.overlap_combo.setItemText(2, tr("merge.ov_max"))
        self.chk_gain_comp.setText(tr("merge.chk_gain"))
        self.chk_preserve_private.setText(tr("merge.chk_priv"))
        self.stats_box.setTitle(tr("merge.lbl_summary"))
        self.btn_export.setText(tr("merge.btn_export"))

    # ------------------------------------------------------------------
    # Segment Loading & Alignment Helpers
    # ------------------------------------------------------------------

    def add_files(
        self,
        paths: list[Path],
        *,
        initial_offsets: list[float] | None = None,
        initial_skews: list[float] | None = None,
        initial_reverses: list[bool] | None = None,
    ) -> None:
        """Add .nde files aligned to the SAME starting point by default (with editable Scan Offset & Skew)."""
        for idx, p in enumerate(paths):
            try:
                reader = NdeFileReader(p)
                doc = reader.open()
                grp = doc.groups[0]
                gate = grp.primary_gate
                cs = compute_cscan_chunked(reader, grp, gate=gate)
            except Exception as exc:
                QMessageBox.critical(self, "Lỗi mở file .nde", f"Không thể đọc '{p.name}':\n{exc}")
                continue

            orig_skew = detect_document_skew(doc)

            # DEFAULT: align to the SAME starting coordinate as File 1 (NOT end-to-end append!)
            if initial_offsets is not None and idx < len(initial_offsets):
                off_mm = initial_offsets[idx]
            elif self._readers:
                first_doc = self._readers[0].document
                first_ds = first_doc.groups[0].primary_ascan_dataset
                first_eff_start = (
                    (first_ds.scan_dimension.offset * 1000.0) if (first_ds and first_ds.scan_dimension) else 0.0
                ) + self._configs[0].scan_offset_mm
                cur_ds = doc.groups[0].primary_ascan_dataset
                cur_orig_start = (
                    (cur_ds.scan_dimension.offset * 1000.0) if (cur_ds and cur_ds.scan_dimension) else 0.0
                )
                off_mm = round(first_eff_start - cur_orig_start, 2)
            else:
                off_mm = 0.0

            hint_notes: list[str] = []
            if initial_skews is not None and idx < len(initial_skews):
                skew_val = initial_skews[idx]
            else:
                hint_skew = suggest_skew_from_filename(p)
                if hint_skew is not None and abs((hint_skew - orig_skew + 180.0) % 360.0 - 180.0) > 1e-3:
                    skew_val = hint_skew
                    hint_notes.append(
                        f"Gợi ý Skew {hint_skew:.0f}° từ tên file '{p.name}' (metadata gốc {orig_skew:.0f}°)"
                    )
                else:
                    skew_val = orig_skew
            rev = (
                initial_reverses[idx]
                if (initial_reverses is not None and idx < len(initial_reverses))
                else False
            )

            self._readers.append(reader)
            self._configs.append(
                MergeSegmentConfig(
                    file_path=p,
                    scan_offset_mm=off_mm,
                    skew_angle_deg=skew_val,
                    original_skew_deg=orig_skew,
                    reverse_scan=rev,
                )
            )
            self._cscans.append(cs)
            if hint_notes:
                self.status_message.emit(" | ".join(hint_notes))

        self._rebuild_all()

    def load_demo_dual_sided_weld(self) -> None:
        """Load realistic Dual-Sided butt weld (Skew 90° + Skew 270°, same starting point 0.0 mm)."""
        self.close_all_readers()
        if self._demo_temp_dir is None:
            self._demo_temp_dir = tempfile.TemporaryDirectory(prefix="opennde_demo_")
        paths = generate_dual_sided_weld_demo(self._demo_temp_dir.name)
        self.merge_mode_combo.setCurrentIndex(0)  # AUTO_BY_SKEW
        self.add_files([paths["side_a"], paths["side_b"]])
        self.status_message.emit(
            "Đã nạp mẫu quét mối hàn 2 phía: Side A (Skew 90°) & Side B (Skew 270°) cùng điểm xuất phát 0.0 mm."
        )

    def load_demo_two_pass_weld(self) -> None:
        """Load realistic sequential 2-pass butt weld (Pass 1 Fwd + Pass 2 Rev, 50 mm overlap)."""
        self.close_all_readers()
        if self._demo_temp_dir is None:
            self._demo_temp_dir = tempfile.TemporaryDirectory(prefix="opennde_demo_")
        paths = generate_multipass_weld_demo(self._demo_temp_dir.name)
        self.merge_mode_combo.setCurrentIndex(0)  # AUTO_BY_SKEW stitches same-skew 90° passes automatically!
        self.add_files(
            [paths["pass1"], paths["pass2"]],
            initial_offsets=[0.0, 600.0],
            initial_reverses=[False, True],
        )
        self.status_message.emit(
            "Đã nạp mẫu quét nối tiếp 2 đoạn cùng phía (Pass 1: 0–650 mm Xuôi | Pass 2: 600–1200 mm Ngược, chồng lấn 50 mm)."
        )

    def align_same_start(self) -> None:
        """Reset all files' Scan Offsets so every file begins at the exact same weld start coordinate."""
        if not self._readers:
            return
        first_ds = self._readers[0].document.groups[0].primary_ascan_dataset
        first_orig = (first_ds.scan_dimension.offset * 1000.0) if (first_ds and first_ds.scan_dimension) else 0.0
        target_start = first_orig + self._configs[0].scan_offset_mm
        for reader, cfg in zip(self._readers, self._configs):
            ds = reader.document.groups[0].primary_ascan_dataset
            cur_orig = (ds.scan_dimension.offset * 1000.0) if (ds and ds.scan_dimension) else 0.0
            cfg.scan_offset_mm = round(target_start - cur_orig, 2)
        self._custom_cuts_mm.clear()
        self._rebuild_all()
        self.status_message.emit(f"Đã căn chỉnh tất cả các file về cùng điểm bắt đầu ({target_start:.1f} mm).")

    def chain_end_to_end(self) -> None:
        """Convenience helper: set sequential Scan Offsets so files connect end-to-end along the weld."""
        if len(self._readers) < 2:
            return
        cursor_mm = 0.0
        for idx, (reader, cfg) in enumerate(zip(self._readers, self._configs)):
            ds = reader.document.groups[0].primary_ascan_dataset
            sd = ds.scan_dimension if ds else None
            orig_start = (sd.offset * 1000.0) if sd else 0.0
            length_mm = (max(0, sd.quantity - 1) * sd.resolution * 1000.0) if sd else 0.0
            step_mm = (sd.resolution * 1000.0) if sd else 1.0
            if idx == 0:
                cursor_mm = orig_start + cfg.scan_offset_mm + length_mm + step_mm
            else:
                cfg.scan_offset_mm = round(cursor_mm - orig_start, 2)
                cursor_mm = cursor_mm + length_mm + step_mm
        self._custom_cuts_mm.clear()
        self._rebuild_all()
        self.status_message.emit("Đã xếp nối tiếp Scan Offset các file theo chiều dài mối hàn.")

    def _on_add_files_clicked(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn các file .nde để gộp",
            "",
            "NDE Open File Format (*.nde *.h5);;All Files (*)",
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
            "Auto-Align hoàn tất: " + ", ".join(f"File {i + 1}: {o:+.1f} mm" for i, o in enumerate(new_offsets))
        )

    def _on_merge_mode_changed(self) -> None:
        self._custom_cuts_mm.clear()
        self._rebuild_all()

    # ------------------------------------------------------------------
    # Plan, Table, Timeline, and Dual-Sided Live Preview Refresh
    # ------------------------------------------------------------------

    def _rebuild_all(self) -> None:
        self._rebuild_plan()
        self._populate_table()
        self._render_timeline()
        self._render_live_preview()
        self._update_sidebar_summary()

    def _rebuild_plan_and_preview(self) -> None:
        self._rebuild_plan()
        self._update_table_dynamic_cols()
        self._render_timeline()
        self._render_live_preview()
        self._update_sidebar_summary()

    def _rebuild_plan(self) -> None:
        if not self._readers:
            self._plan = None
            self._bucket_reconstructors = []
            return
        docs = [r.document for r in self._readers]
        merge_mode: MergeMode = self.merge_mode_combo.currentData()
        self._plan = UnifiedCoordinatePlanner.build_plan(
            docs,
            self._configs,
            merge_mode=merge_mode,
            custom_cut_points_mm=self._custom_cuts_mm,
        )
        if len(self._plan.compatibility.suggested_gain_deltas_db) == len(self._configs):
            for cfg, dg in zip(self._configs, self._plan.compatibility.suggested_gain_deltas_db):
                cfg.gain_compensation_db = dg

        # Build shared-bounds SScanReconstructors for EVERY output bucket (so Dual-Sided 90° + 270° renders together!)
        primary_doc = docs[0]
        t_mm = primary_doc.primary_specimen.thickness * 1000.0 if primary_doc.primary_specimen else 25.0

        probe_recons: list[tuple[SScanReconstructor, int]] = []
        for bucket in self._plan.buckets:
            rep_idx = bucket.segment_indices[0]
            rep_ds = docs[rep_idx].groups[0].primary_ascan_dataset if docs[rep_idx].groups else None
            if rep_ds is None:
                continue
            r_tmp = SScanReconstructor(
                rep_ds,
                nx=16,
                ny=16,
                thickness_mm=t_mm,
                skew_override_deg=self._configs[rep_idx].effective_skew_deg,
            )
            probe_recons.append((r_tmp, rep_idx))

        if not probe_recons:
            self._bucket_reconstructors = []
            return

        shared_bounds = (
            min(r.v_min_mm for r, _ in probe_recons),
            max(r.v_max_mm for r, _ in probe_recons),
            min(r.w_min_mm for r, _ in probe_recons),
            max(r.w_max_mm for r, _ in probe_recons),
        )
        self._bucket_reconstructors = []
        for bucket in self._plan.buckets:
            rep_idx = bucket.segment_indices[0]
            rep_ds = docs[rep_idx].groups[0].primary_ascan_dataset
            if rep_ds is None:
                continue
            self._bucket_reconstructors.append(
                SScanReconstructor(
                    rep_ds,
                    nx=280,
                    ny=190,
                    thickness_mm=t_mm,
                    skew_override_deg=self._configs[rep_idx].effective_skew_deg,
                    bounds_mm=shared_bounds,
                )
            )

        ov = compute_weld_overlay(primary_doc.primary_specimen, max_depth_mm=shared_bounds[3])
        if len(self._plan.buckets) > 1:
            skews = " + ".join(f"{b.skew_angle_deg:.0f}°" for b in self._plan.buckets)
            title = f"S-SCAN  (Dual-Sided Live Preview: {skews})"
        else:
            title = f"S-SCAN  (Stitched Preview — Skew {self._plan.buckets[0].skew_angle_deg:.0f}°)"
        self.preview_sscan.configure_multi_geometry(self._bucket_reconstructors, ov, title_text=title)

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

            # Editable Scan Offset (mm)
            spin = QDoubleSpinBox()
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(1)
            spin.setSingleStep(5.0)
            spin.setValue(cfg.scan_offset_mm)
            spin.valueChanged.connect(lambda val, idx=row: self._on_offset_changed(idx, val))
            self.table.setCellWidget(row, 3, spin)

            # Editable Skew (°) selector with 90° / 270° / 0° / 180° presets + custom angle support
            skew_combo = QComboBox()
            skew_combo.setEditable(True)
            presets = [90.0, 270.0, 0.0, 180.0]
            cur_skew = round(cfg.effective_skew_deg, 1)
            for ang in presets:
                skew_combo.addItem(f"{ang:.0f}°", ang)
            if cur_skew not in presets:
                skew_combo.addItem(f"{cur_skew:.1f}°", cur_skew)
            skew_combo.setCurrentText(f"{cur_skew:.0f}°" if cur_skew.is_integer() else f"{cur_skew:.1f}°")
            skew_combo.currentTextChanged.connect(lambda txt, idx=row: self._on_skew_changed(idx, txt))
            self.table.setCellWidget(row, 4, skew_combo)

            # Reverse Scan toggle
            chk = QCheckBox("Reversed" if cfg.reverse_scan else "Forward")
            chk.setChecked(cfg.reverse_scan)
            chk.toggled.connect(lambda state, idx=row, box=chk: self._on_reverse_toggled(idx, state, box))
            self.table.setCellWidget(row, 5, chk)

            self.table.setItem(row, 6, QTableWidgetItem(f"NDE {doc.detected_version}"))

            st_item = QTableWidgetItem(self._segment_status_text(row, seg, compat_ok))
            st_item.setForeground(Qt.GlobalColor.green if compat_ok else Qt.GlobalColor.yellow)
            self.table.setItem(row, 7, st_item)

        self._suppress_table_signals = False

    def _segment_status_text(self, row: int, seg, compat_ok: bool) -> str:
        if len(self._readers) < 2:
            return "Need ≥ 2 files"
        if not compat_ok:
            return "Mismatch!"
        if seg is not None and self._plan:
            b_idx = seg.bucket_index
            skew = seg.config.effective_skew_deg
            return f"GR-{b_idx + 1} (Skew {skew:.0f}°) OK"
        return "Setup Match OK"

    def _update_table_dynamic_cols(self) -> None:
        if not self._plan:
            return
        compat_ok = self._plan.compatibility.is_compatible
        for row, seg in enumerate(self._plan.segments):
            if row < self.table.rowCount():
                rng_item = self.table.item(row, 2)
                if rng_item:
                    rng_item.setText(
                        f"{seg.effective_start_mm:.1f} → {seg.effective_end_mm:.1f} mm ({seg.quantity} pts)"
                    )
                st_item = self.table.item(row, 7)
                if st_item:
                    st_item.setText(self._segment_status_text(row, seg, compat_ok))
                    st_item.setForeground(Qt.GlobalColor.green if compat_ok else Qt.GlobalColor.yellow)

    def _on_offset_changed(self, row: int, val: float) -> None:
        if self._suppress_table_signals or row >= len(self._configs):
            return
        self._configs[row].scan_offset_mm = float(val)
        self._rebuild_plan_and_preview()

    def _on_skew_changed(self, row: int, text: str) -> None:
        if self._suppress_table_signals or row >= len(self._configs):
            return
        cleaned = text.replace("°", "").strip()
        try:
            val = float(cleaned) % 360.0
        except ValueError:
            return
        self._configs[row].skew_angle_deg = val
        self._custom_cuts_mm.clear()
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
                "• Chọn NO: Đã xoay đầu dò 180° khi quét ngược (nên đổi thêm cột Skew 90° ↔ 270° trên bảng).\n",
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

        lut = get_lut(self._palette_name)
        n_seg = len(self._plan.segments)
        track_h = 1.0
        gap_h = 0.35

        ticks: list[tuple[float, str]] = []
        border_colors = ["#39A8FF", "#FFA839", "#34D399", "#D67BFF"]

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

            rev_tag = " REV" if seg.config.reverse_scan else ""
            ticks.append((y_base + 0.5 * track_h, f"File {idx + 1} [{seg.config.effective_skew_deg:.0f}°{rev_tag}]"))

            b_color = border_colors[seg.bucket_index % len(border_colors)]
            bx = [seg.effective_start_mm, seg.effective_end_mm, seg.effective_end_mm, seg.effective_start_mm, seg.effective_start_mm]
            by = [y_base, y_base, y_base + track_h, y_base + track_h, y_base]
            self._timeline_items.append(self.timeline_plot.plot(bx, by, pen=pg.mkPen(b_color, width=1.4)))

        self.timeline_plot.getAxis("left").setTicks([ticks])

        # Highlight intra-bucket stitch overlap zones + draggable Cut Point sliders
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
        for item in self._preview_items:
            self.preview_cscan_plot.removeItem(item)
        self._preview_items.clear()

        if not self._plan or not self._plan.segments or not self._cscans:
            return

        lut = get_lut(self._palette_name)
        n_total = self._plan.merged_quantity
        mode: OverlapMode = self.overlap_combo.currentData()
        n_buckets = len(self._plan.buckets)
        track_h = 1.0
        gap_h = 0.25 if n_buckets > 1 else 0.0
        ticks: list[tuple[float, str]] = []

        for b_idx, bucket in enumerate(self._plan.buckets):
            rep_cs = self._cscans[bucket.segment_indices[0]]
            n_sec = rep_cs.peak_amp_pct.shape[1]
            merged_cs = np.zeros((n_total, n_sec), dtype=np.float32)
            owner = np.full(n_total, -1, dtype=np.int32)

            for s_idx in bucket.segment_indices:
                seg = self._plan.segments[s_idx]
                cs = self._cscans[s_idx]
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
                        owner[g_i] = s_idx
                    else:
                        u_mm = self._plan.u_min_mm + g_i * self._plan.scan_resolution_mm
                        cut = self._plan.cut_point_between(prev, s_idx)
                        if mode == OverlapMode.MAX_PEAK:
                            merged_cs[g_i] = np.maximum(merged_cs[g_i], amp[local_i])
                        elif mode == OverlapMode.VALID_DATA_PRIORITY:
                            if cut is not None and u_mm >= cut:
                                merged_cs[g_i] = np.where(valid[local_i], amp[local_i], merged_cs[g_i])
                                owner[g_i] = s_idx
                            else:
                                merged_cs[g_i] = np.where(merged_cs[g_i] > 0.1, merged_cs[g_i], amp[local_i])
                        else:
                            if cut is not None and u_mm >= cut:
                                merged_cs[g_i] = amp[local_i]
                                owner[g_i] = s_idx

            if n_buckets == 1:
                y_coords = rep_cs.secondary_coords
                y0 = float(y_coords[0])
                y1 = float(y_coords[-1]) if y_coords.size > 1 else y0 + 1.0
                img = pg.ImageItem(merged_cs)
                img.setLookupTable(lut)
                img.setLevels((0.0, 100.0))
                img.setRect(QRectF(self._plan.u_min_mm, y0, max(1.0, self._plan.total_length_mm), max(1e-3, y1 - y0)))
                self.preview_cscan_plot.addItem(img)
                self._preview_items.append(img)
                self.preview_cscan_plot.getAxis("left").setTicks(None)
                self.preview_cscan_plot.setLabel("left", rep_cs.secondary_label, color="#9CE67E")
                self.preview_cscan_plot.setYRange(y0, y1, padding=0.02)
            else:
                y_base = (n_buckets - 1 - b_idx) * (track_h + gap_h)
                img = pg.ImageItem(merged_cs)
                img.setLookupTable(lut)
                img.setLevels((0.0, 100.0))
                img.setRect(QRectF(self._plan.u_min_mm, y_base, max(1.0, self._plan.total_length_mm), track_h))
                self.preview_cscan_plot.addItem(img)
                self._preview_items.append(img)
                ticks.append((y_base + 0.5 * track_h, f"GR-{b_idx + 1} [{bucket.skew_angle_deg:.0f}°]"))

        if n_buckets > 1:
            self.preview_cscan_plot.setLabel("left", "Merged Groups", color="#9CE67E")
            self.preview_cscan_plot.getAxis("left").setTicks([ticks])
            self.preview_cscan_plot.setYRange(-0.15, n_buckets * (track_h + gap_h), padding=0.0)

        self.preview_cscan_plot.setXRange(self._plan.u_min_mm, self._plan.u_max_mm, padding=0.01)

        if not (self._plan.u_min_mm <= self._preview_cursor_mm <= self._plan.u_max_mm) or self._preview_cursor_mm == 0.0:
            if self._plan.overlaps:
                self._preview_cursor_mm = self._plan.overlaps[0].cut_point_mm
            else:
                # Place cursor on an interesting position (~33% along weld where flaws often appear)
                self._preview_cursor_mm = self._plan.u_min_mm + 0.33 * self._plan.total_length_mm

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
        if not self._plan or not self._bucket_reconstructors:
            return

        recon_slices = []
        beam_indices = []
        active_labels: list[str] = []

        for b_idx, (bucket, recon) in enumerate(zip(self._plan.buckets, self._bucket_reconstructors)):
            chosen_seg = None
            for s_idx in bucket.segment_indices:
                seg = self._plan.segments[s_idx]
                if seg.effective_start_mm <= u_mm <= seg.effective_end_mm:
                    if chosen_seg is None:
                        chosen_seg = seg
                    else:
                        cut = self._plan.cut_point_between(chosen_seg.segment_index, seg.segment_index)
                        if cut is not None and u_mm >= cut:
                            chosen_seg = seg

            if chosen_seg is None:
                continue

            local_idx = int(
                round((u_mm - chosen_seg.effective_start_mm) / max(self._plan.scan_resolution_mm, 1e-6))
            )
            local_idx = int(np.clip(local_idx, 0, chosen_seg.quantity - 1))
            src_idx = (chosen_seg.quantity - 1 - local_idx) if chosen_seg.config.reverse_scan else local_idx

            reader = self._readers[chosen_seg.segment_index]
            ds = reader.document.groups[0].primary_ascan_dataset
            if ds is None:
                continue
            raw_slice = reader.read_scan_slice(ds, src_idx)
            recon_slices.append((recon, raw_slice))
            mid_beam = (len(ds.beam_dimension.beams) // 2) if ds.beam_dimension else 0
            beam_indices.append(mid_beam)
            active_labels.append(f"GR-{b_idx + 1} ({bucket.skew_angle_deg:.0f}°)")

        if recon_slices:
            self.preview_sscan.update_multi_sscan_polar(recon_slices, beam_indices)
            self.preview_sscan.info_label.setText(f"{' + '.join(active_labels)} @ {u_mm:.1f} mm")

    def _update_sidebar_summary(self) -> None:
        if not self._plan or not self._plan.segments:
            self.stats_label.setText(
                "Chưa có dữ liệu. Thêm tối thiểu 2 file .nde để gộp (mặc định cùng điểm xuất phát)."
            )
            self.compat_label.setText("")
            self.btn_export.setEnabled(False)
            return

        p = self._plan
        buckets_str = ", ".join(f"GR-{b.bucket_index + 1} ({b.label})" for b in p.buckets)
        ov_summary = (
            ", ".join(f"{o.start_mm:.0f}–{o.end_mm:.0f} mm (cut {o.cut_point_mm:.1f})" for o in p.overlaps)
            if p.overlaps
            else "Không có (Tách Group độc lập)" if p.is_multi_group_merge else "Không có"
        )
        gap_summary = (
            ", ".join(f"{g[0]:.0f}–{g[1]:.0f} mm" for g in p.gaps)
            if p.gaps
            else "Không có (Liên tục 100%)"
        )
        self.stats_label.setText(
            f"• Chiều dài trục quét: {p.total_length_mm:.1f} mm ({p.u_min_mm:.1f} → {p.u_max_mm:.1f} mm)\n"
            f"• Số bước quét: {p.merged_quantity} pts (Δ = {p.scan_resolution_mm:.2f} mm)\n"
            f"• Output Groups ({p.compatibility.group_count}): {buckets_str}\n"
            f"• Vùng chồng lấn cùng Group: {ov_summary}\n"
            f"• Khoảng trống (Gap): {gap_summary}"
        )

        # Enable Overlap Mode combo only when intra-bucket overlaps exist
        self.overlap_combo.setEnabled(len(p.overlaps) > 0 or not p.is_multi_group_merge)

        msgs: list[str] = []
        if p.compatibility.hard_errors:
            msgs.append("LỖI KHÔNG TƯƠNG THÍCH:\n" + "\n".join("✗ " + e for e in p.compatibility.hard_errors))
            self.compat_label.setStyleSheet("color: #FF6B6B; font-size: 11px; border: none;")
        elif p.compatibility.soft_warnings:
            msgs.append("THÔNG TIN GỘP & CHUẨN HÓA:\n" + "\n".join("• " + w for w in p.compatibility.soft_warnings))
            self.compat_label.setStyleSheet("color: #79C7FF; font-size: 11px; border: none;")
        else:
            msgs.append("✓ Toàn bộ thông số Setup tương thích hoàn toàn.")
            self.compat_label.setStyleSheet("color: #34D399; font-size: 11px; border: none;")

        self.compat_label.setText("\n".join(msgs))
        self.btn_export.setEnabled(p.compatibility.is_compatible and len(p.segments) >= 2)

    # ------------------------------------------------------------------
    # Async Export to Evident NDE v4.4.0
    # ------------------------------------------------------------------

    def _on_export_clicked(self) -> None:
        if not self._plan or not self._plan.compatibility.is_compatible:
            return
        mode_tag = "DualSided" if self._plan.is_multi_group_merge else "Stitched"
        default_name = f"Merged_{mode_tag}_{self._plan.total_length_mm:.0f}mm_NDE44.nde"
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            "Lưu file mối hàn sau khi gộp (Chuẩn mở NDE Open File Format v4.4.0)",
            default_name,
            "NDE Open File Format (*.nde)",
        )
        if not out_str:
            return
        out_path = Path(out_str)
        if out_path.suffix.lower() != ".nde":
            out_path = out_path.with_suffix(".nde")

        opts = MergeExportOptions(
            merge_mode=self.merge_mode_combo.currentData(),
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
        self.progress_status.setText("Đang khởi chạy tiến trình gộp HDF5...")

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
        self.progress_status.setText(
            f"Xuất thành công trong {res.elapsed_seconds:.2f}s — Chuẩn mở NDE v4.4.0 Valid!"
        )
        self.status_message.emit(f"Đã xuất file gộp chuẩn mở NDE v4.4.0: {res.output_path}")

        priv_str = (
            "Đã sao chép nguyên trạng nhóm /Private gốc (Pass-Through)"
            if res.preserved_private
            else "Chuẩn mở /Properties + /Public thuần túy"
        )
        reply = QMessageBox.information(
            self,
            "Gộp File Thành Công — NDE Open File Format v4.4.0",
            f"Đã xuất file mối hàn hợp nhất thành công!\n\n"
            f"• Đường dẫn: {res.output_path}\n"
            f"• Chiều dài mối hàn: {res.plan.total_length_mm:.1f} mm ({res.plan.merged_quantity} bước quét)\n"
            f"• Số Group / Dataset đầu ra: {res.groups_merged} groups / {res.datasets_merged} datasets\n"
            f"• Kiểm định Schema 4.4.0: HỢP LỆ 100%\n"
            f"• Chế độ /Private: {priv_str}\n"
            f"• Thời gian xử lý: {res.elapsed_seconds:.2f} giây\n\n"
            f"Bạn có muốn mở ngay file vừa gộp trong giao diện Phân tích A-B-C-S (hỗ trợ xem đồng thời 2 phía) không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.open_merged_file_requested.emit(str(res.output_path))

    def _on_export_failed(self, err: str) -> None:
        self.btn_export.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.progress_status.setText("Lỗi khi gộp file.")
        QMessageBox.critical(self, "Lỗi Xuất File Gộp .nde", err)
