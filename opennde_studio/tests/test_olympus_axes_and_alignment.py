"""Tests for Olympus OmniPC colored axes and pixel-exact C-Scan / B-Scan viewport alignment."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from opennde_studio.i18n import set_language
from opennde_studio.ui.main_window import OpenNdeMainWindow
from opennde_studio.ui.views.olympus_axis import OLYMPUS_AXIS_STYLES, OlympusAxisItem

REPO_ROOT = Path(__file__).resolve().parents[2]
ALPHA_SAMPLE = (
    REPO_ROOT
    / "opennde_studio"
    / "tests"
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)


def _get_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _flush(app: QApplication, n: int = 5) -> None:
    for _ in range(n):
        app.processEvents()


def test_olympus_axis_roles_and_colors_all_four_views() -> None:
    """All 4 views must use OlympusAxisItem with Evident/Olympus role colors and toggle C-Scan VPA->Index."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app)
        aw = win.analysis_workspace

        c_left = aw.cscan_view.plot.getAxis("left")
        c_bot = aw.cscan_view.plot.getAxis("bottom")
        b_left = aw.bscan_view.plot.getAxis("left")
        b_bot = aw.bscan_view.plot.getAxis("bottom")
        s_left = aw.sscan_view.plot.getAxis("left")
        s_bot = aw.sscan_view.plot.getAxis("bottom")
        a_left = aw.ascan_view.plot.getAxis("left")
        a_bot = aw.ascan_view.plot.getAxis("bottom")
        a_right = aw.ascan_view.plot.getAxis("right")

        for ax in (c_left, c_bot, b_left, b_bot, s_left, s_bot, a_left, a_bot, a_right):
            assert isinstance(ax, OlympusAxisItem)

        # Uncorrected C-Scan: Left = VPA (gray), Bottom = Scan (teal), Right = hidden
        assert c_left.olympus_role == "vpa"
        assert c_left.olympus_style.fill == OLYMPUS_AXIS_STYLES["vpa"].fill
        assert c_bot.olympus_role == "scan"
        assert c_bot.olympus_style.fill == OLYMPUS_AXIS_STYLES["scan"].fill
        assert not aw.cscan_view.plot.getAxis("right").isVisible()

        # B-Scan: Left = UT (purple), Bottom = Scan (teal), Right = hidden
        assert b_left.olympus_role == "ut"
        assert b_left.olympus_style.fill == OLYMPUS_AXIS_STYLES["ut"].fill
        assert b_bot.olympus_role == "scan"
        assert b_bot.olympus_style.fill == OLYMPUS_AXIS_STYLES["scan"].fill
        assert not aw.bscan_view.plot.getAxis("right").isVisible()

        # S-Scan: Left = UT (purple), Bottom = Index (jade), Right = hidden
        assert s_left.olympus_role == "ut"
        assert s_bot.olympus_role == "index"
        assert s_bot.olympus_style.fill == OLYMPUS_AXIS_STYLES["index"].fill
        assert not aw.sscan_view.plot.getAxis("right").isVisible()

        # A-Scan: Left = UT (purple), Bottom = Amplitude (light yellow), Right = Time (soft purple, visible)
        assert a_left.olympus_role == "ut"
        assert a_bot.olympus_role == "amplitude"
        assert a_bot.olympus_style.fill == OLYMPUS_AXIS_STYLES["amplitude"].fill
        assert a_right.olympus_role == "time"
        assert a_right.olympus_style.fill == OLYMPUS_AXIS_STYLES["time"].fill
        assert a_right.isVisible()

        # Toggle Corrected C-Scan ON -> Left axis switches from VPA (gray) to Index (jade)
        win.ribbon.corrected_cscan_btn.click()
        _flush(app)
        assert c_left.olympus_role == "index"
        assert c_left.olympus_style.fill == OLYMPUS_AXIS_STYLES["index"].fill

        # Toggle back OFF -> returns to VPA (gray)
        win.ribbon.corrected_cscan_btn.click()
        _flush(app)
        assert c_left.olympus_role == "vpa"
    finally:
        win.close()
        _flush(app)


def test_cscan_and_bscan_scan_viewport_pixel_alignment() -> None:
    """C-Scan and B-Scan ViewBoxes must share identical left edge & width at full view, zoom, and resize."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 8)
        aw = win.analysis_workspace

        def _assert_aligned(label: str) -> None:
            c_vb = aw.cscan_view.plot.plotItem.vb.sceneBoundingRect()
            b_vb = aw.bscan_view.plot.plotItem.vb.sceneBoundingRect()
            assert abs(c_vb.left() - b_vb.left()) <= 1.0, (
                f"[{label}] left mismatch: c={c_vb.left():.2f}, b={b_vb.left():.2f}"
            )
            assert abs(c_vb.width() - b_vb.width()) <= 1.0, (
                f"[{label}] width mismatch: c={c_vb.width():.2f}, b={b_vb.width():.2f}"
            )
            assert abs(c_vb.right() - b_vb.right()) <= 1.0, (
                f"[{label}] right mismatch: c={c_vb.right():.2f}, b={b_vb.right():.2f}"
            )

        _assert_aligned("full")

        # Corrected C-Scan (wider Index label text must NOT shift ViewBox left edge!)
        win.ribbon.corrected_cscan_btn.click()
        _flush(app, 6)
        _assert_aligned("corrected_cscan")

        # Zoom C-Scan X (tick digits change width -> must NOT shift ViewBox!)
        x0, x1 = aw.cscan_view.plot.viewRange()[0]
        mid = 0.5 * (x0 + x1)
        span = 0.25 * (x1 - x0)
        aw.cscan_view.plot.setXRange(mid - span, mid + span, padding=0.0)
        _flush(app, 6)
        _assert_aligned("zoomed_x")

        # Resize window
        win.resize(1220, 760)
        _flush(app, 8)
        _assert_aligned("resized")

        # Switch language to English (axis labels change length -> must stay aligned!)
        set_language("en")
        _flush(app, 6)
        _assert_aligned("english")
    finally:
        set_language("vi")
        win.close()
        _flush(app)
