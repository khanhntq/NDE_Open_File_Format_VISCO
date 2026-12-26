"""Right-side OmniPC vertical digital readout strip (Scan, A%, DA1, PA1, SA1, Angle, Status + LUT bar) with VI/EN i18n."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from opennde_studio.dsp.colormaps import DEFAULT_PALETTE_NAME, get_lut
from opennde_studio.dsp.scaling import OmniPcReadout
from opennde_studio.i18n import i18n, tr


class _ReadoutBox(QFrame):
    def __init__(self, label: str, unit: str = "", accent: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ReadoutBox")
        self.setStyleSheet(
            "QFrame#ReadoutBox { background-color: #122033; border: 1px solid #253D5E; "
            "border-radius: 4px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 4, 7, 4)
        lay.setSpacing(1)

        self._hdr = QLabel(label)
        self._hdr.setStyleSheet("color: #89A8CB; font-size: 10px; font-weight: 700; border: none;")
        lay.addWidget(self._hdr)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self._val = QLabel("--")
        color = "#4CC3FF" if accent else "#FFFFFF"
        self._val.setStyleSheet(
            f"color: {color}; font-family: 'Consolas', 'DejaVu Sans Mono', monospace; "
            "font-size: 16px; font-weight: 700; border: none;"
        )
        row.addWidget(self._val)
        if unit:
            u = QLabel(unit)
            u.setStyleSheet("color: #7D99B8; font-size: 10px; font-weight: 600; border: none;")
            u.setAlignment(Qt.AlignmentFlag.AlignBottom)
            row.addWidget(u)
        row.addStretch(1)
        lay.addLayout(row)

    def set_label(self, text: str) -> None:
        self._hdr.setText(text)

    def set_value(self, text: str, color: str | None = None) -> None:
        self._val.setText(text)
        if color:
            self._val.setStyleSheet(
                f"color: {color}; font-family: 'Consolas', 'DejaVu Sans Mono', monospace; "
                "font-size: 16px; font-weight: 700; border: none;"
            )


class OmniPcReadoutStrip(QWidget):
    """Vertical right-side digital measurement strip mimicking Evident OmniPC / OmniScan X4."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ReadoutStrip")
        self.setFixedWidth(134)
        self._last_ro: OmniPcReadout | None = None
        self._build_ui()
        i18n.language_changed.connect(self.retranslate_ui)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        self.box_scan = _ReadoutBox(tr("ro.scan"), "mm", accent=True)
        self.box_amp = _ReadoutBox(tr("ro.amp"), "%", accent=True)
        self.box_da1 = _ReadoutBox(tr("ro.da1"), "mm")
        self.box_pa1 = _ReadoutBox(tr("ro.pa1"), "mm")
        self.box_sa1 = _ReadoutBox(tr("ro.sa1"), "mm")
        self.box_ang = _ReadoutBox(tr("ro.angle"), "°")
        self.box_status = _ReadoutBox(tr("ro.status"), "")

        for box in (
            self.box_scan,
            self.box_amp,
            self.box_da1,
            self.box_pa1,
            self.box_sa1,
            self.box_ang,
            self.box_status,
        ):
            lay.addWidget(box)

        bar_frame = QFrame()
        bar_frame.setStyleSheet(
            "QFrame { background-color: #122033; border: 1px solid #253D5E; border-radius: 4px; }"
        )
        bar_lay = QHBoxLayout(bar_frame)
        bar_lay.setContentsMargins(8, 6, 8, 6)
        bar_lay.setSpacing(6)

        self._cbar_label = QLabel()
        self._cbar_label.setFixedSize(22, 130)
        bar_lay.addWidget(self._cbar_label)

        ticks_col = QVBoxLayout()
        ticks_col.setContentsMargins(0, 0, 0, 0)
        for txt in ("100%", "75%", "50%", "25%", "0%"):
            tl = QLabel(txt)
            tl.setStyleSheet("color: #9BB5D2; font-size: 10px; border: none;")
            ticks_col.addWidget(tl)
        bar_lay.addLayout(ticks_col)
        lay.addWidget(bar_frame)

        lay.addStretch(1)
        self.set_palette(DEFAULT_PALETTE_NAME)

    def retranslate_ui(self, _lang: str = "") -> None:
        self.box_scan.set_label(tr("ro.scan"))
        self.box_amp.set_label(tr("ro.amp"))
        self.box_da1.set_label(tr("ro.da1"))
        self.box_pa1.set_label(tr("ro.pa1"))
        self.box_sa1.set_label(tr("ro.sa1"))
        self.box_ang.set_label(tr("ro.angle"))
        self.box_status.set_label(tr("ro.status"))
        if self._last_ro is not None:
            self.update_readout(self._last_ro)

    def set_palette(self, palette_name: str) -> None:
        lut = get_lut(palette_name)
        rev = lut[::-1, :3].copy()
        img_arr = rev[:, None, :].repeat(22, axis=1).copy()
        qimg = QImage(img_arr.data, 22, 256, 22 * 3, QImage.Format.Format_RGB888)
        self._cbar_label.setPixmap(
            QPixmap.fromImage(qimg).scaled(
                22,
                130,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def update_readout(self, ro: OmniPcReadout) -> None:
        self._last_ro = ro
        self.box_scan.set_value(f"{ro.scan_mm:.1f}")
        self.box_ang.set_value(f"{ro.angle_deg:.1f}")

        if not ro.has_data:
            self.box_amp.set_value("--", "#99AABB")
            self.box_da1.set_value("--")
            self.box_pa1.set_value("--")
            self.box_sa1.set_value("--")
            self.box_status.set_value(tr("status.no_data"), "#F5A623")
            return

        amp_color = "#FF4D4D" if ro.amp_pct >= 80.0 else ("#FFE033" if ro.amp_pct >= 20.0 else "#4CC3FF")
        self.box_amp.set_value(f"{ro.amp_pct:.1f}", amp_color)
        self.box_da1.set_value(f"{ro.da1_mm:.2f}")
        self.box_pa1.set_value(f"{ro.pa1_mm:.2f}")
        self.box_sa1.set_value(f"{ro.sa1_mm:.2f}")

        if ro.is_saturated:
            self.box_status.set_value(tr("status.saturated"), "#FF5252")
        elif ro.no_synchro:
            self.box_status.set_value(tr("status.no_sync"), "#F5A623")
        else:
            self.box_status.set_value(tr("status.valid"), "#34D399")
