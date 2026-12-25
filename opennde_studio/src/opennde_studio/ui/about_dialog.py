"""About, VISCO Company Profile, Upstream Fork Attribution & OSS License Dialog."""

from __future__ import annotations

import importlib.metadata
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opennde_studio import (
    __app_name__,
    __company__,
    __company_full__,
    __email__,
    __fork_repo__,
    __nde_target_version__,
    __upstream_repo__,
    __version__,
    __website__,
)
from opennde_studio.i18n import get_language, tr


def _find_legal_file(filename: str) -> Path | None:
    """Locate LICENSE / NOTICE / THIRD_PARTY_LICENSES.md across PyInstaller, wheel, and dev checkouts."""
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        candidates.append(meipass / filename)
        candidates.append(meipass / "opennde_studio" / "resources" / "legal" / filename)

    # Next to executable (Inno Setup / portable root)
    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / filename)

    here = Path(__file__).resolve()
    # Package resources/legal, opennde_studio root, and repository root
    candidates.append(here.parents[1] / "resources" / "legal" / filename)
    if len(here.parents) > 3:
        candidates.append(here.parents[3] / filename)
    if len(here.parents) > 4:
        candidates.append(here.parents[4] / filename)

    for cand in candidates:
        if cand.is_file():
            return cand

    # Wheel dist-info/licenses fallback
    try:
        dist = importlib.metadata.distribution("opennde-studio")
        for rel in (f"licenses/{filename}", filename):
            p = Path(str(dist.locate_file(rel)))
            if p.is_file():
                return p
    except importlib.metadata.PackageNotFoundError:
        pass

    return None


def load_legal_document(filename: str, fallback: str) -> str:
    """Read a bundled legal notice file as UTF-8, or return a safe fallback string."""
    path = _find_legal_file(filename)
    if path is not None:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            pass
    return fallback


class AboutDialog(QDialog):
    """Displays VISCO company info, upstream Evident fork attribution, MIT LICENSE, NOTICE, and OSS licenses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {__app_name__} — {__company__}")
        self.resize(840, 700)
        self.setMinimumSize(700, 560)

        self.license_text = load_legal_document(
            "LICENSE",
            "MIT License\n\nCopyright (c) 2025 Evident\n"
            f"Copyright (c) 2026 {__company_full__} — {__website__}\n",
        )
        self.notice_text = load_legal_document(
            "NOTICE",
            f"{__app_name__} by {__company_full__} ({__website__}).\n"
            f"Independent fork of {__upstream_repo__} (MIT License, Copyright (c) 2025 Evident).\n",
        )
        self.third_party_text = load_legal_document(
            "THIRD_PARTY_LICENSES.md",
            "OpenNDE Studio uses PySide6 / Qt 6 (GNU LGPL v3), PyQtGraph (MIT), "
            "h5py / HDF5 (BSD), NumPy / SciPy (BSD), and fastjsonschema (BSD).\n",
        )

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        # --- Header Banner ---
        header = QFrame()
        header.setStyleSheet(
            "QFrame { background-color: #122136; border: 1px solid #28456B; border-radius: 6px; }"
        )
        h_lay = QVBoxLayout(header)
        h_lay.setContentsMargins(14, 12, 14, 12)
        h_lay.setSpacing(4)

        title_row = QHBoxLayout()
        title_lbl = QLabel(f"{__app_name__}  v{__version__}")
        title_lbl.setStyleSheet("color: #FFFFFF; font-size: 18px; font-weight: 700; border: none;")
        title_row.addWidget(title_lbl)

        badge = QLabel(f"MIT License  •  NDE v{__nde_target_version__}  •  by {__company__}")
        badge.setStyleSheet(
            "background-color: #0D3B66; color: #7CC4FF; border: 1px solid #1E6BB8; "
            "border-radius: 4px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )
        title_row.addStretch(1)
        title_row.addWidget(badge)
        h_lay.addLayout(title_row)

        sub_lbl = QLabel(tr("about.subtitle", ver=__nde_target_version__))
        sub_lbl.setStyleSheet("color: #B4CCE6; font-size: 12px; border: none;")
        sub_lbl.setWordWrap(True)
        h_lay.addWidget(sub_lbl)
        root.addWidget(header)

        # --- Tabs ---
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overview_tab(), tr("about.tab_overview"))
        self.tabs.addTab(self._build_license_notice_tab(), tr("about.tab_license"))
        self.tabs.addTab(self._build_third_party_tab(), tr("about.tab_oss"))
        root.addWidget(self.tabs, stretch=1)

        # --- Footer Actions ---
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        visco_btn = QPushButton("Website VISCO (visco.com.vn)")
        visco_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(__website__)))
        btn_row.addWidget(visco_btn)

        fork_btn = QPushButton("GitHub Fork (VISCO)")
        fork_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(__fork_repo__)))
        btn_row.addWidget(fork_btn)

        upstream_btn = QPushButton("Upstream Evident Repo")
        upstream_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(__upstream_repo__)))
        btn_row.addWidget(upstream_btn)

        btn_row.addStretch(1)

        close_btn = QPushButton(tr("about.btn_close"))
        close_btn.setObjectName("PrimaryAction")
        close_btn.setMinimumWidth(96)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        root.addLayout(btn_row)

    def _build_overview_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        is_en = get_language() == "en"

        # Card 1: VISCO Company Profile
        visco_card = QFrame()
        visco_card.setStyleSheet(
            "QFrame { background-color: #101D2E; border: 1px solid #243C5C; border-radius: 6px; }"
        )
        vc_lay = QVBoxLayout(visco_card)
        vc_lay.setContentsMargins(12, 10, 12, 10)
        vc_lay.setSpacing(6)

        vc_hdr = QLabel(
            "Developer & Maintainer — VISCO" if is_en else "Đơn vị phát triển & duy trì — VISCO"
        )
        vc_hdr.setStyleSheet("color: #60B3FF; font-size: 13px; font-weight: 700; border: none;")
        vc_lay.addWidget(vc_hdr)

        if is_en:
            vc_html = (
                f"<b>{__company_full__} (VISCO)</b><br>"
                "<i>Công ty TNHH Giải pháp Kiểm định Việt Nam</i><br><br>"
                "Founded in <b>2000</b>, <b>VISCO</b> is a pioneer in <b>Non-Destructive Testing (NDT)</b> "
                "in Vietnam with the philosophy <i>\"Heart logo, dedicated consulting, worthy solutions!\"</i>.<br><br>"
                "• <b>NDT/DT/RVI/XRF Systems &amp; Solutions:</b> Conventional UT, Phased Array (PAUT), "
                "TOFD, FMC/TFM, Eddy Current (ECT/ECA), Remote Visual Inspection (RVI), Material Analysis (XRF/XRD), "
                "and Destructive Testing (DT).<br>"
                "• <b>Training &amp; Technical Support:</b> Industrial weld inspection training, procedure transfer, "
                "and NDT application consulting for Oil &amp; Gas, Power, Steel Structures, Marine &amp; Shipbuilding.<br>"
                "• <b>ISO/IEC 17025 Calibration (VILAS-431):</b> Internationally accredited NDT calibration laboratory "
                "ensuring reliable measurements under industrial standards.<br><br>"
                f"<b>Website:</b> <a style='color:#60B3FF;' href='{__website__}'>{__website__}</a> &nbsp;|&nbsp; "
                f"<b>Email:</b> <a style='color:#60B3FF;' href='mailto:{__email__}'>{__email__}</a><br>"
                "<b>Headquarters:</b> No. 60 Vong Thi Street, Tay Ho District, Hanoi, Vietnam."
            )
        else:
            vc_html = (
                f"<b>Công ty TNHH Giải pháp Kiểm định Việt Nam (VISCO)</b><br>"
                f"<i>{__company_full__}</i><br><br>"
                "Thành lập từ năm <b>2000</b>, <b>VISCO</b> là đơn vị tiên phong trong lĩnh vực "
                "<b>Kiểm tra Không phá hủy (NDT)</b> tại Việt Nam với phương châm "
                "<i>\"Logo trái tim, tư vấn có tâm, giải pháp xứng tầm!\"</i>.<br><br>"
                "• <b>Thiết bị &amp; Giải pháp NDT/DT/RVI/XRF:</b> Cung cấp đồng bộ hệ thống kiểm tra siêu âm "
                "truyền thống (UT), Phased Array (PAUT), TOFD, FMC/TFM, dòng xoáy (ECT/ECA), nội soi công nghiệp "
                "(RVI), phân tích thành phần vật liệu (XRF/XRD) và thử nghiệm cơ lý (DT).<br>"
                "• <b>Đào tạo &amp; Hỗ trợ kỹ thuật:</b> Đào tạo, chuyển giao quy trình kiểm tra mối hàn công nghiệp "
                "và tư vấn tối ưu hóa ứng dụng NDT cho dầu khí, năng lượng, kết cấu thép, hàng hải và đóng tàu.<br>"
                "• <b>Hiệu chuẩn ISO/IEC 17025 (VILAS-431):</b> Phòng thí nghiệm hiệu chuẩn thiết bị NDT đạt chuẩn "
                "quốc tế, đảm bảo độ tin cậy phép đo theo tiêu chuẩn công nghiệp.<br><br>"
                f"<b>Website:</b> <a style='color:#60B3FF;' href='{__website__}'>{__website__}</a> &nbsp;|&nbsp; "
                f"<b>Email:</b> <a style='color:#60B3FF;' href='mailto:{__email__}'>{__email__}</a><br>"
                "<b>Trụ sở:</b> Số 60 phố Võng Thị, quận Tây Hồ, TP. Hà Nội, Việt Nam."
            )
        vc_body = QLabel(vc_html)
        vc_body.setWordWrap(True)
        vc_body.setOpenExternalLinks(True)
        vc_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        vc_body.setStyleSheet("color: #DCE7F5; font-size: 12px; line-height: 1.45; border: none;")
        vc_lay.addWidget(vc_body)
        lay.addWidget(visco_card)

        # Card 2: Fork & Evident Original License / Trademark Compliance
        fork_card = QFrame()
        fork_card.setStyleSheet(
            "QFrame { background-color: #101D2E; border: 1px solid #243C5C; border-radius: 6px; }"
        )
        fc_lay = QVBoxLayout(fork_card)
        fc_lay.setContentsMargins(12, 10, 12, 10)
        fc_lay.setSpacing(6)

        fc_hdr = QLabel(
            "Upstream Fork Attribution & Evident Copyright / Trademark Notice"
            if is_en
            else "Nguồn gốc bản Fork & Tuyên bố Bản quyền / Nhãn hiệu (Evident)"
        )
        fc_hdr.setStyleSheet("color: #34D399; font-size: 13px; font-weight: 700; border: none;")
        fc_lay.addWidget(fc_hdr)

        if is_en:
            fc_html = (
                f"• <b>Independent Fork:</b> Repository "
                f"<a style='color:#60B3FF;' href='{__fork_repo__}'>khanhntq/NDE_Open_File_Format_VISCO</a> "
                f"is an independent fork of "
                f"<a style='color:#60B3FF;' href='{__upstream_repo__}'>Evident-Industrial/NDE_Open_File_Format</a> "
                f"(<a style='color:#60B3FF;' href='https://ndeformat.com/'>ndeformat.com</a>).<br>"
                "• <b>Upstream MIT License:</b> The NDE Open File Format specification, documentation, and JSON Schemas "
                "(<code>Properties-Schema-4.4.0.json</code>, <code>Setup-Schema-4.4.0.json</code>) remain "
                "<b>Copyright (c) 2025 Evident</b> under the <b>MIT License</b>.<br>"
                "• <b>Independence &amp; Trademarks:</b> <b>OpenNDE Studio</b> is independently developed by <b>VISCO</b> "
                "and is <b>NOT</b> an official Evident product, nor sponsored or endorsed by Evident Corporation. "
                "<i>Evident®, OmniScan™, OmniPC™, WeldSight™, MXU™, PipeWIZARD™, AeroView™, NORTEC™, "
                "UNIS™</i> are trademarks of Evident Corporation or its affiliates, cited solely to describe "
                "<code>.nde</code> open file format interoperability.<br>"
                "• <b>Binary Distribution Compliance (GNU LGPL v3):</b> Windows builds bundle <b>PySide6 / Qt 6</b> "
                "as dynamically linked libraries (<code>onedir</code>) replaceable per LGPLv3; see "
                "<i>Third-Party OSS (LGPLv3)</i>."
            )
        else:
            fc_html = (
                f"• <b>Bản Fork Độc Lập:</b> Kho mã nguồn "
                f"<a style='color:#60B3FF;' href='{__fork_repo__}'>khanhntq/NDE_Open_File_Format_VISCO</a> "
                f"là bản fork phát triển độc lập từ kho đặc tả gốc "
                f"<a style='color:#60B3FF;' href='{__upstream_repo__}'>Evident-Industrial/NDE_Open_File_Format</a> "
                f"(<a style='color:#60B3FF;' href='https://ndeformat.com/'>ndeformat.com</a>).<br>"
                "• <b>Bản quyền gốc MIT License:</b> Đặc tả NDE Open File Format, tài liệu và JSON Schemas "
                "(<code>Properties-Schema-4.4.0.json</code>, <code>Setup-Schema-4.4.0.json</code>) có bản quyền "
                "<b>Copyright (c) 2025 Evident</b> theo giấy phép <b>MIT License</b> và được giữ nguyên vẹn.<br>"
                "• <b>Tính độc lập &amp; Nhãn hiệu:</b> <b>OpenNDE Studio</b> do <b>VISCO</b> phát triển độc lập, "
                "<b>KHÔNG phải</b> phần mềm chính thức và không có quan hệ tài trợ hay chứng thực từ Evident Corporation. "
                "Các nhãn hiệu <i>Evident®, OmniScan™, OmniPC™, WeldSight™, MXU™, PipeWIZARD™, AeroView™, NORTEC™, "
                "UNIS™</i> thuộc sở hữu của Evident Corporation hoặc công ty liên kết và chỉ được nêu nhằm mô tả "
                "khả năng tương thích định dạng tệp mở <code>.nde</code>.<br>"
                "• <b>Tuân thủ phân phối nhị phân (GNU LGPL v3):</b> Bộ cài Windows sử dụng <b>PySide6 / Qt 6</b> "
                "dưới dạng thư viện liên kết động (<code>onedir</code>) có thể thay thế theo LGPLv3; xem chi tiết tại "
                "tab <i>Third-Party OSS (LGPLv3)</i>."
            )
        fc_body = QLabel(fc_html)
        fc_body.setWordWrap(True)
        fc_body.setOpenExternalLinks(True)
        fc_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        fc_body.setStyleSheet("color: #DCE7F5; font-size: 12px; line-height: 1.45; border: none;")
        fc_lay.addWidget(fc_body)
        lay.addWidget(fork_card)

        lay.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _build_license_notice_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        self.license_edit = QPlainTextEdit()
        self.license_edit.setReadOnly(True)
        self.license_edit.setFont(self._mono_font())
        combined = (
            "=== LICENSE (MIT — Evident Original + VISCO Fork) ===\n\n"
            + self.license_text.strip()
            + "\n\n"
            + "=" * 64
            + "\n\n"
            + self.notice_text.strip()
            + "\n"
        )
        self.license_edit.setPlainText(combined)
        lay.addWidget(self.license_edit)
        return w

    def _build_third_party_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        self.third_party_view = QTextBrowser()
        self.third_party_view.setOpenExternalLinks(True)
        pal = self.third_party_view.palette()
        pal.setColor(QPalette.ColorRole.Link, QColor("#60B3FF"))
        pal.setColor(QPalette.ColorRole.LinkVisited, QColor("#9CD1FF"))
        self.third_party_view.setPalette(pal)
        self.third_party_view.setStyleSheet(
            "QTextBrowser { background-color: #0C1522; color: #DCE7F5; border: 1px solid #223652; "
            "padding: 10px; font-size: 12px; }"
        )
        self.third_party_view.document().setDefaultStyleSheet(
            "a { color: #60B3FF; } "
            "h1, h2, h3 { color: #7CC4FF; } "
            "code { color: #A6E3A1; background-color: #16263B; } "
            "table { border-collapse: collapse; margin: 6px 0; } "
            "th { background-color: #16263B; color: #9AC7F5; padding: 5px 8px; border: 1px solid #2A4366; } "
            "td { padding: 5px 8px; border: 1px solid #223652; }"
        )
        self.third_party_view.setMarkdown(self.third_party_text.strip())
        lay.addWidget(self.third_party_view)
        return w

    @staticmethod
    def _mono_font() -> QFont:
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        return font
