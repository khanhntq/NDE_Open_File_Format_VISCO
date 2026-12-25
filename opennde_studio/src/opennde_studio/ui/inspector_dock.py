"""Left collapsible Setup & Properties Inspector showing NDT parameters in engineering units."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opennde_studio.models import NdeDocument


class SetupInspectorWidget(QWidget):
    """Displays structured /Properties and /Public/Setup metadata plus raw JSON view."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(285)
        self.setMaximumWidth(420)
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 4, 6)
        lay.setSpacing(6)

        hdr = QLabel("SETUP & PROPERTIES INSPECTOR")
        hdr.setStyleSheet("color: #7BB8F5; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        lay.addWidget(hdr)

        self.tabs = QTabWidget()

        # Tab 1: Structured NDT Parameter Tree
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Thông số", "Giá trị"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(12)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 140)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.tree, "Thông số NDT")

        # Tab 2: Raw JSON Inspector
        self.json_edit = QPlainTextEdit()
        self.json_edit.setReadOnly(True)
        self.json_edit.setStyleSheet(
            "font-family: 'Consolas', 'DejaVu Sans Mono', monospace; font-size: 11px;"
        )
        self.tabs.addTab(self.json_edit, "JSON gốc")

        lay.addWidget(self.tabs)

    def load_document(self, doc: NdeDocument) -> None:
        self.tree.clear()

        # 1. File & Properties
        p = doc.properties
        file_node = self._add_section("1. File & Chuẩn NDE")
        self._add_kv(file_node, "Tên file", doc.file_path.name)
        self._add_kv(file_node, "Dung lượng", f"{doc.file_size_bytes / (1024 * 1024):.2f} MB")
        self._add_kv(file_node, "Phiên bản NDE", f"v{doc.detected_version}")
        self._add_kv(
            file_node,
            "Kiểm định 4.4.0",
            "Hợp lệ (NDE 4.4.0)" if doc.validation.is_valid_44 else f"Cần nâng cấp ({len(doc.validation.errors)} mục)",
        )
        self._add_kv(
            file_node,
            "Nhóm /Private",
            f"Có ({doc.private_root_name})" if doc.has_private_group else "Không (Open Public Only)",
        )
        self._add_kv(file_node, "Kịch bản (Scenario)", doc.scenario)
        if p.created_by_app_name:
            self._add_kv(
                file_node,
                "Phần mềm tạo",
                f"{p.created_by_app_name} {p.created_by_app_version} ({p.created_by_app_company})".strip(),
            )
        if p.modified_by_app_name:
            self._add_kv(
                file_node,
                "Chỉnh sửa bởi",
                f"{p.modified_by_app_name} {p.modified_by_app_version}".strip(),
            )
        self._add_kv(file_node, "Ngày tạo", p.creation_date or "--")
        self._add_kv(file_node, "Phương pháp", ", ".join(p.methods) or "UT")

        # 2. Specimen & Weld Geometry
        spec_node = self._add_section("2. Vật kiểm & Mối hàn")
        for s in doc.specimens:
            g_label = s.geometry_type.replace("Geometry", "").capitalize()
            self._add_kv(spec_node, "Hình học", f"{g_label} ({s.material_name})")
            self._add_kv(spec_node, "Bề dày (T)", f"{s.thickness * 1000:.2f} mm")
            if s.outer_radius:
                self._add_kv(spec_node, "Đường kính ngoài (OD)", f"{s.outer_radius * 2000:.1f} mm")
            self._add_kv(spec_node, "Vận tốc dọc (VL)", f"{s.longitudinal_velocity:.0f} m/s")
            self._add_kv(spec_node, "Vận tốc ngang (VS)", f"{s.shear_velocity:.0f} m/s")
            if s.weld:
                w = s.weld
                self._add_kv(spec_node, "Biên dạng mối hàn", f"{w.bevel_shape}-Bevel ({w.symmetry})")
                if w.hot_pass_angle and w.hot_pass_height > 0.0:
                    ang_txt = f"{w.hot_pass_angle:.1f}° (HotPass)"
                elif w.root_angle and w.root_height > 0.0:
                    ang_txt = f"{w.root_angle:.1f}° (Root)"
                elif w.weld_angle > 0.0:
                    ang_txt = f"{w.weld_angle:.1f}°"
                else:
                    ang_txt = f"{w.weld_angle:.1f}°"
                self._add_kv(spec_node, "Góc vát", ang_txt)
                if w.land_height > 0:
                    self._add_kv(spec_node, "Chân vát (Land)", f"{w.land_height * 1000:.1f} mm")
                if w.haz_width > 0:
                    self._add_kv(spec_node, "Vùng ảnh hưởng nhiệt", f"{w.haz_width * 1000:.1f} mm")

        # 3. Probes & Wedges
        pw_node = self._add_section("3. Đầu dò & Nêm")
        for pr in doc.probes:
            self._add_kv(pw_node, f"Đầu dò #{pr.probe_id}", f"{pr.model} ({pr.central_frequency_hz / 1e6:.2f} MHz)")
            if pr.element_count > 1:
                self._add_kv(
                    pw_node,
                    "Số biến tử / Bước",
                    f"{pr.element_count} el / {pr.pitch_m * 1000:.2f} mm",
                )
        for wg in doc.wedges:
            self._add_kv(pw_node, f"Nêm #{wg.wedge_id}", f"{wg.model} ({wg.wedge_angle:.1f}°)")
            self._add_kv(
                pw_node,
                "Vị trí (V / Skew)",
                f"{wg.v_offset * 1000:.1f} mm / {wg.skew_angle:.0f}°",
            )

        # 4. Data Mappings & Scan Grid
        dm_node = self._add_section("4. Lưới Quét (Scan Grid)")
        for dm in doc.data_mappings:
            self._add_kv(dm_node, f"Chiến lược #{dm.mapping_id}", f"{dm.strategy} ({dm.scan_pattern or 'N/A'})")
            for dim in dm.dimensions:
                span_mm = max(0, dim.quantity - 1) * dim.resolution * 1000.0
                self._add_kv(
                    dm_node,
                    f"Trục {dim.axis}",
                    f"{dim.quantity} pts | Δ={dim.resolution * 1000:.2f} mm | "
                    f"[{dim.offset * 1000:.1f} → {dim.offset * 1000 + span_mm:.1f} mm]",
                )

        # 5. Groups, Processes & Datasets
        grp_node = self._add_section("5. Nhóm Dữ liệu (Groups)")
        for g in doc.groups:
            gn = QTreeWidgetItem(grp_node, [f"Group {g.group_id}: {g.name}", g.modality_label])
            proc = g.primary_acquisition_process
            if proc:
                if proc.gain_db is not None:
                    self._add_kv(gn, "Gain", f"{proc.gain_db:.1f} dB")
                if proc.digitizing_frequency_hz:
                    self._add_kv(gn, "Tần số lấy mẫu", f"{proc.digitizing_frequency_hz / 1e6:.1f} MHz")
                if proc.rectification:
                    self._add_kv(gn, "Chỉnh lưu", proc.rectification)
            for ds in g.datasets:
                self._add_kv(gn, ds.data_class, f"shape={ds.hdf5_shape} ({ds.dtype_str})")
            for gate in g.gates:
                if gate.starts and gate.lengths:
                    s_min, s_max = min(gate.starts) * 1e6, max(gate.starts) * 1e6
                    l_min, l_max = min(gate.lengths) * 1e6, max(gate.lengths) * 1e6
                    gate_txt = (
                        f"{gate.geometry}: {s_min:.2f}–{s_max:.2f}µs, "
                        f"Len={l_min:.1f}–{l_max:.1f}µs, Thr={gate.threshold:.0f}%"
                    )
                else:
                    gate_txt = f"Start={gate.start * 1e6:.1f}µs, Len={gate.length * 1e6:.1f}µs, Thr={gate.threshold:.0f}%"
                self._add_kv(gn, gate.name, gate_txt)

        self.tree.expandAll()

        # Raw JSON summary (trim huge beam arrays for crisp editor speed)
        compact_setup = _compact_json_preview(doc.raw_setup)
        setup_hdr = (
            "=== /Domain/Setup (NDE v3.x — Tóm tắt) ==="
            if doc.is_legacy_v3
            else "=== /Public/Setup (Tóm tắt) ==="
        )
        raw_text = (
            "=== /Properties ===\n"
            + json.dumps(doc.raw_properties, indent=2, ensure_ascii=False)
            + f"\n\n{setup_hdr}\n"
            + json.dumps(compact_setup, indent=2, ensure_ascii=False)
        )
        self.json_edit.setPlainText(raw_text)

    def _add_section(self, title: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.tree, [title, ""])
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        return item

    @staticmethod
    def _add_kv(parent: QTreeWidgetItem, key: str, value: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [key, value])
        item.setToolTip(0, key)
        item.setToolTip(1, value)
        return item


def _compact_json_preview(obj: object, max_list: int = 8) -> object:
    if isinstance(obj, dict):
        return {k: _compact_json_preview(v, max_list) for k, v in obj.items()}
    if isinstance(obj, list):
        if len(obj) > max_list:
            head = [_compact_json_preview(x, max_list) for x in obj[:3]]
            head.append(f"... ({len(obj) - 3} more items) ...")
            return head
        return [_compact_json_preview(x, max_list) for x in obj]
    return obj
