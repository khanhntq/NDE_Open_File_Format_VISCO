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

        # Switch language to English (must stay aligned!)
        set_language("en")
        _flush(app, 6)
        _assert_aligned("english")
    finally:
        set_language("vi")
        win.close()
        _flush(app)


def test_compact_label_free_axes_zoom_out_limits_and_fixed_ascan_amplitude() -> None:
    """Axes must omit visual label text, zoom-out must clamp to data bounds, and A-Scan X (Amplitude) must stay fixed."""
    app = _get_app()
    set_language("vi")
    win = OpenNdeMainWindow()
    win.resize(1360, 860)
    win.show()
    try:
        win.open_nde_file(ALPHA_SAMPLE)
        _flush(app, 10)
        aw = win.analysis_workspace

        # 1. All Olympus axes have compact ruler size and zero rendered label text
        for view in (aw.cscan_view, aw.bscan_view, aw.sscan_view, aw.ascan_view):
            for side in ("left", "bottom", "right"):
                ax = view.plot.getAxis(side)
                if isinstance(ax, OlympusAxisItem) and ax.isVisible():
                    assert ax.labelText == ""
                    assert not ax.label.isVisible()
        assert aw.cscan_view.plot.getAxis("left").width() <= 40.0
        assert aw.cscan_view.plot.getAxis("bottom").height() <= 22.0
        assert aw.bscan_view.plot.getAxis("left").width() <= 40.0
        assert aw.bscan_view.plot.getAxis("bottom").height() <= 22.0
        assert aw.ascan_view.plot.getAxis("right").width() <= 36.0

        # 2. C-Scan & B-Scan zoom-out cannot exceed initial data bounds
        cx0, cx1, cy0, cy1 = aw.cscan_view._full_bounds
        bx0, bx1, by0, by1 = aw.bscan_view._full_bounds
        aw.cscan_view.plot.setXRange(cx0 - 150.0, cx1 + 150.0, padding=0.0)
        aw.cscan_view.plot.setYRange(cy0 - 50.0, cy1 + 50.0, padding=0.0)
        aw.bscan_view.plot.setXRange(bx0 - 150.0, bx1 + 150.0, padding=0.0)
        aw.bscan_view.plot.setYRange(by0 - 50.0, by1 + 50.0, padding=0.0)
        _flush(app, 6)

        cvx, cvy = aw.cscan_view.plot.viewRange()
        bvx, bvy = aw.bscan_view.plot.viewRange()
        assert cvx[0] >= cx0 - 1e-3 and cvx[1] <= cx1 + 1e-3
        assert cvy[0] >= cy0 - 1e-3 and cvy[1] <= cy1 + 1e-3
        assert bvx[0] >= bx0 - 1e-3 and bvx[1] <= bx1 + 1e-3
        assert bvy[0] >= by0 - 1e-3 and bvy[1] <= by1 + 1e-3

        # 3. S-Scan zoom-out cannot exceed its initial aspect-fitted view bounds
        s_init_x, s_init_y = aw.sscan_view.plot.viewRange()
        aw.sscan_view.plot.setXRange(s_init_x[0] - 80.0, s_init_x[1] + 80.0, padding=0.0)
        aw.sscan_view.plot.setYRange(s_init_y[0] - 80.0, s_init_y[1] + 80.0, padding=0.0)
        _flush(app, 6)
        svx, svy = aw.sscan_view.plot.viewRange()
        assert (svx[1] - svx[0]) <= (s_init_x[1] - s_init_x[0]) + 0.05
        assert (svy[1] - svy[0]) <= (s_init_y[1] - s_init_y[0]) + 0.05

        # 4. A-Scan Amplitude (X) axis is strictly fixed; only Depth/Time (Y) zooms (and clamps)
        a_vb = aw.ascan_view.plot.getViewBox()
        assert a_vb.state["mouseEnabled"] == [False, True]
        ax0, ax1 = aw.ascan_view.plot.viewRange()[0]
        ay0, ay1 = aw.ascan_view._full_y_bounds

        # Attempt to zoom IN on Amplitude X -> must stay locked
        aw.ascan_view.plot.setXRange(10.0, 50.0, padding=0.0)
        _flush(app, 4)
        cur_x0, cur_x1 = aw.ascan_view.plot.viewRange()[0]
        assert abs(cur_x0 - ax0) <= 1e-2 and abs(cur_x1 - ax1) <= 1e-2

        # Attempt to zoom OUT on Amplitude X -> must stay locked
        aw.ascan_view.plot.setXRange(-100.0, 950.0, padding=0.0)
        _flush(app, 4)
        cur_x0, cur_x1 = aw.ascan_view.plot.viewRange()[0]
        assert abs(cur_x0 - ax0) <= 1e-2 and abs(cur_x1 - ax1) <= 1e-2

        # Zoom IN on Depth Y -> works freely
        mid_y = 0.5 * (ay0 + ay1)
        aw.ascan_view.plot.setYRange(mid_y - 1.5, mid_y + 1.5, padding=0.0)
        _flush(app, 4)
        zy0, zy1 = aw.ascan_view.plot.viewRange()[1]
        assert (zy1 - zy0) < 0.7 * (ay1 - ay0)

        # Zoom OUT on Depth Y beyond data bounds -> clamps strictly to [ay0, ay1]
        aw.ascan_view.plot.setYRange(ay0 - 50.0, ay1 + 50.0, padding=0.0)
        _flush(app, 4)
        zy0, zy1 = aw.ascan_view.plot.viewRange()[1]
        assert zy0 >= ay0 - 1e-3 and zy1 <= ay1 + 1e-3
    finally:
        win.close()
        _flush(app)

