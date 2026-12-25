"""Left collapsible Setup & Properties Inspector showing NDT parameters in engineering units with VI/EN i18n."""

from __future__ import annotations

import json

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

from opennde_studio.i18n import i18n, tr
from opennde_studio.models import NdeDocument


class SetupInspectorWidget(QWidget):
    """Displays structured /Properties and /Public/Setup metadata plus raw JSON view."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(285)
        self.setMaximumWidth(420)
        self._doc: NdeDocument | None = None
        self._build_ui()
        i18n.language_changed.connect(self.retranslate_ui)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 4, 6)
        lay.setSpacing(6)

        self.hdr_label = QLabel(tr("insp.header"))
        self.hdr_label.setStyleSheet("color: #7BB8F5; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        lay.addWidget(self.hdr_label)

        self.tabs = QTabWidget()

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("insp.col_param"), tr("insp.col_value")])
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(12)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 140)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.tree, tr("insp.tab_params"))

        self.json_edit = QPlainTextEdit()
        self.json_edit.setReadOnly(True)
        self.json_edit.setStyleSheet(
            "font-family: 'Consolas', 'DejaVu Sans Mono', monospace; font-size: 11px;"
        )
        self.tabs.addTab(self.json_edit, tr("insp.tab_json"))

        lay.addWidget(self.tabs)

    def retranslate_ui(self, _lang: str = "") -> None:
        self.hdr_label.setText(tr("insp.header"))
        self.tree.setHeaderLabels([tr("insp.col_param"), tr("insp.col_value")])
        self.tabs.setTabText(0, tr("insp.tab_params"))
        self.tabs.setTabText(1, tr("insp.tab_json"))
        if self._doc is not None:
            self.load_document(self._doc)

    def load_document(self, doc: NdeDocument) -> None:
        self._doc = doc
        self.tree.clear()

        p = doc.properties
        file_node = self._add_section(tr("insp.sec1"))
        self._add_kv(file_node, tr("insp.file_name"), doc.file_path.name)
        self._add_kv(file_node, tr("insp.file_size"), f"{doc.file_size_bytes / (1024 * 1024):.2f} MB")
        self._add_kv(file_node, tr("insp.nde_ver"), f"v{doc.detected_version}")
        self._add_kv(
            file_node,
            tr("insp.val_44"),
            tr("insp.val_ok") if doc.validation.is_valid_44 else tr("insp.val_upgrade", n=len(doc.validation.errors)),
        )
        self._add_kv(
            file_node,
            tr("insp.priv_grp"),
            tr("insp.priv_yes", name=doc.private_root_name) if doc.has_private_group else tr("insp.priv_no"),
        )
        self._add_kv(file_node, tr("insp.scenario"), doc.scenario)
        if p.created_by_app_name:
            self._add_kv(
                file_node,
                tr("insp.created_by"),
                f"{p.created_by_app_name} {p.created_by_app_version} ({p.created_by_app_company})".strip(),
            )
        if p.modified_by_app_name:
            self._add_kv(
                file_node,
                tr("insp.modified_by"),
                f"{p.modified_by_app_name} {p.modified_by_app_version}".strip(),
            )
        self._add_kv(file_node, tr("insp.created_date"), p.creation_date or "--")
        self._add_kv(file_node, tr("insp.methods"), ", ".join(p.methods) or "UT")

        spec_node = self._add_section(tr("insp.sec2"))
        for s in doc.specimens:
            g_label = s.geometry_type.replace("Geometry", "").capitalize()
            self._add_kv(spec_node, tr("insp.geometry"), f"{g_label} ({s.material_name})")
            self._add_kv(spec_node, tr("insp.thickness"), f"{s.thickness * 1000:.2f} mm")
            if s.outer_radius:
                self._add_kv(spec_node, tr("insp.od"), f"{s.outer_radius * 2000:.1f} mm")
            self._add_kv(spec_node, tr("insp.vl"), f"{s.longitudinal_velocity:.0f} m/s")
            self._add_kv(spec_node, tr("insp.vs"), f"{s.shear_velocity:.0f} m/s")
            if s.weld:
                w = s.weld
                self._add_kv(spec_node, tr("insp.weld_profile"), f"{w.bevel_shape}-Bevel ({w.symmetry})")
                if w.hot_pass_angle and w.hot_pass_height > 0.0:
                    ang_txt = f"{w.hot_pass_angle:.1f}° (HotPass)"
                elif w.root_angle and w.root_height > 0.0:
                    ang_txt = f"{w.root_angle:.1f}° (Root)"
                else:
                    ang_txt = f"{w.weld_angle:.1f}°"
                self._add_kv(spec_node, tr("insp.bevel_angle"), ang_txt)
                if w.land_height > 0:
                    self._add_kv(spec_node, tr("insp.land"), f"{w.land_height * 1000:.1f} mm")
                if w.haz_width > 0:
                    self._add_kv(spec_node, tr("insp.haz"), f"{w.haz_width * 1000:.1f} mm")

        pw_node = self._add_section(tr("insp.sec3"))
        for pr in doc.probes:
            self._add_kv(pw_node, tr("insp.probe", id=pr.probe_id), f"{pr.model} ({pr.central_frequency_hz / 1e6:.2f} MHz)")
            if pr.element_count > 1:
                self._add_kv(
                    pw_node,
                    tr("insp.elements_pitch"),
                    f"{pr.element_count} el / {pr.pitch_m * 1000:.2f} mm",
                )
        for wg in doc.wedges:
            self._add_kv(pw_node, tr("insp.wedge", id=wg.wedge_id), f"{wg.model} ({wg.wedge_angle:.1f}°)")
            self._add_kv(
                pw_node,
                tr("insp.v_skew"),
                f"{wg.v_offset * 1000:.1f} mm / {wg.skew_angle:.0f}°",
            )

        dm_node = self._add_section(tr("insp.sec4"))
        for dm in doc.data_mappings:
            self._add_kv(dm_node, tr("insp.strategy", id=dm.mapping_id), f"{dm.strategy} ({dm.scan_pattern or 'N/A'})")
            for dim in dm.dimensions:
                span_mm = max(0, dim.quantity - 1) * dim.resolution * 1000.0
                self._add_kv(
                    dm_node,
                    tr("insp.axis", axis=dim.axis),
                    f"{dim.quantity} pts | Δ={dim.resolution * 1000:.2f} mm | "
                    f"[{dim.offset * 1000:.1f} → {dim.offset * 1000 + span_mm:.1f} mm]",
                )

        grp_node = self._add_section(tr("insp.sec5"))
        for g in doc.groups:
            gn = QTreeWidgetItem(grp_node, [f"Group {g.group_id}: {g.name}", g.modality_label])
            proc = g.primary_acquisition_process
            if proc:
                if proc.gain_db is not None:
                    self._add_kv(gn, "Gain", f"{proc.gain_db:.1f} dB")
                if proc.digitizing_frequency_hz:
                    self._add_kv(gn, tr("insp.sampling"), f"{proc.digitizing_frequency_hz / 1e6:.1f} MHz")
                if proc.rectification:
                    self._add_kv(gn, tr("insp.rectification"), proc.rectification)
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

        compact_setup = _compact_json_preview(doc.raw_setup)
        setup_hdr = tr("insp.json_v3_hdr") if doc.is_legacy_v3 else tr("insp.json_v4_hdr")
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
