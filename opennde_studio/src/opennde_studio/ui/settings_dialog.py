"""OmniPC-styled Display & Video Smooth Interpolation Settings Dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from opennde_studio.dsp.interpolation import (
    SMOOTH_MODEL_BSPLINE,
    SMOOTH_MODEL_CATMULL_ROM,
    normalize_smooth_model,
)
from opennde_studio.i18n import tr


class SettingsDialog(QDialog):
    """Display settings dialog for choosing the Video Smooth bicubic interpolation model."""

    def __init__(
        self,
        *,
        video_smooth_enabled: bool = True,
        smooth_model: str = SMOOTH_MODEL_CATMULL_ROM,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.setMinimumWidth(560)
        self._video_smooth_enabled = bool(video_smooth_enabled)
        self._smooth_model = normalize_smooth_model(smooth_model)
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            "QDialog { background-color: #0E1826; color: #E2EEF9; }"
            "QCheckBox { color: #E8F1FA; font-weight: 600; font-size: 12px; spacing: 8px; }"
            "QPushButton { background-color: #1D324D; color: #E8F1FA; border: 1px solid #35547A; "
            "border-radius: 5px; padding: 6px 16px; font-weight: 600; }"
            "QPushButton:hover { background-color: #274368; }"
            "QPushButton#PrimaryAction { background-color: #1A73E8; border-color: #4A9BFF; color: #FFFFFF; }"
            "QPushButton#PrimaryAction:hover { background-color: #2880F5; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hdr = QLabel(tr("settings.section_smooth"))
        hdr.setStyleSheet("color: #67B8FF; font-size: 13px; font-weight: 700;")
        root.addWidget(hdr)

        self.enable_chk = QCheckBox(tr("settings.chk_enable").replace("&", "&&"))
        self.enable_chk.setChecked(self._video_smooth_enabled)
        root.addWidget(self.enable_chk)

        # Radio cards container
        self.model_group = QButtonGroup(self)

        cr_card, self.radio_cr = self._make_model_card(
            title=tr("settings.model_cr_title"),
            desc=tr("settings.model_cr_desc"),
            checked=(self._smooth_model == SMOOTH_MODEL_CATMULL_ROM),
        )
        bs_card, self.radio_bs = self._make_model_card(
            title=tr("settings.model_bs_title"),
            desc=tr("settings.model_bs_desc"),
            checked=(self._smooth_model == SMOOTH_MODEL_BSPLINE),
        )
        self.model_group.addButton(self.radio_cr)
        self.model_group.addButton(self.radio_bs)

        root.addWidget(cr_card)
        root.addWidget(bs_card)

        note = QLabel(tr("settings.note_ascan"))
        note.setWordWrap(True)
        note.setStyleSheet(
            "background-color: #102A22; color: #A7F3D0; border: 1px solid #1E6B52; "
            "border-radius: 5px; padding: 8px 10px; font-size: 11px;"
        )
        root.addWidget(note)

        # Footer buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton(tr("settings.btn_cancel"))
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_apply = QPushButton(tr("settings.btn_apply"))
        self.btn_apply.setObjectName("PrimaryAction")
        self.btn_apply.setDefault(True)
        self.btn_apply.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_apply)

        root.addLayout(btn_row)

    @staticmethod
    def _make_model_card(
        *, title: str, desc: str, checked: bool
    ) -> tuple[QFrame, QRadioButton]:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #142236; border: 1px solid #2A4365; "
            "border-radius: 6px; padding: 8px 10px; }"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        radio = QRadioButton(title.replace("&", "&&"))
        radio.setChecked(checked)
        radio.setCursor(Qt.CursorShape.PointingHandCursor)
        radio.setStyleSheet("color: #F0F6FC; font-weight: 700; font-size: 12px; border: none;")
        lay.addWidget(radio)

        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #B4C7DC; font-size: 11px; padding-left: 22px; border: none;")
        lay.addWidget(desc_lbl)
        return card, radio

    def selected_video_smooth(self) -> bool:
        return bool(self.enable_chk.isChecked())

    def selected_smooth_model(self) -> str:
        if self.radio_bs.isChecked():
            return SMOOTH_MODEL_BSPLINE
        return SMOOTH_MODEL_CATMULL_ROM
