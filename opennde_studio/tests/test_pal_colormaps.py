"""Unit & GUI tests for bundled Evident .pal colormaps and custom .pal file loading."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from opennde_studio.dsp.colormaps import (
    DEFAULT_PALETTE_NAME,
    PALETTE_REGISTRY,
    get_lut,
    get_palette_source_path,
    get_pg_colormap,
    is_custom_palette,
    is_light_palette,
    list_palette_names,
    parse_pal_file,
    register_custom_pal_file,
    unregister_custom_palette,
)
from opennde_studio.i18n import set_language
from opennde_studio.ui.main_window import OpenNdeMainWindow

ALPHA_FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "alpha_ndt"
    / "LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde"
)


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_bundled_evdnt_pal_files_loaded_exact_and_amplitude_is_default() -> None:
    assert DEFAULT_PALETTE_NAME == "EVDNT_Amplitude"
    names = list_palette_names()
    assert names[0] == "EVDNT_Amplitude"
    assert "EVDNT_Corrosion" in names
    assert "EVDNT_ONDT" in names
    assert "OmniScan Classic (White BG)" in names
    assert "OmniScan Dark" in names

    # Exact RGB endpoints from the attached Evident XML v2.0 .pal definitions
    amp_lut = get_lut("EVDNT_Amplitude")
    assert amp_lut.shape == (256, 4)
    assert tuple(int(x) for x in amp_lut[0]) == (255, 255, 255, 255)
    assert tuple(int(x) for x in amp_lut[51]) == (62, 105, 190, 255)
    assert tuple(int(x) for x in amp_lut[255]) == (140, 3, 29, 255)
    assert is_light_palette("EVDNT_Amplitude") is True

    corr_lut = get_lut("EVDNT_Corrosion")
    assert tuple(int(x) for x in corr_lut[0]) == (254, 0, 0, 255)
    assert tuple(int(x) for x in corr_lut[7]) == (254, 0, 0, 255)  # Preserves stepped band verbatim!
    assert tuple(int(x) for x in corr_lut[8]) == (254, 149, 0, 255)
    assert tuple(int(x) for x in corr_lut[255]) == (18, 0, 254, 255)
    assert is_light_palette("EVDNT_Corrosion") is False

    ondt_lut = get_lut("EVDNT_ONDT")
    assert tuple(int(x) for x in ondt_lut[0]) == (0, 0, 0, 255)
    assert tuple(int(x) for x in ondt_lut[255]) == (255, 4, 0, 255)
    assert is_light_palette("EVDNT_ONDT") is False

    # Bundled source paths resolve cleanly & ColorMap works
    for stem in ("EVDNT_Amplitude", "EVDNT_Corrosion", "EVDNT_ONDT"):
        p = get_palette_source_path(stem)
        assert p is not None and p.is_file()
        assert stem in PALETTE_REGISTRY
        cm = get_pg_colormap(stem)
        assert cm.getLookupTable(nPts=256, alpha=True).shape == (256, 4)


def test_parse_custom_xml_jasc_and_reject_invalid_pal(tmp_path: Path) -> None:
    # 1. OmniScan XML v2.0 with 3 entries (interpolated to 256)
    xml_path = tmp_path / "CustomLight.pal"
    xml_path.write_text(
        "<?xml version='1.0'?>\n"
        "<Palette>\n"
        "  <Version>2.0</Version>\n"
        "  <MainColors>\n"
        '    <Color R="250" G="250" B="250" F="1"></Color>\n'
        '    <Color R="0" G="128" B="255" F="0"></Color>\n'
        '    <Color R="220" G="0" B="0" F="1"></Color>\n'
        "  </MainColors>\n"
        "</Palette>\n",
        encoding="utf-8",
    )
    pal_xml = parse_pal_file(xml_path)
    assert pal_xml.name == "CustomLight"
    assert pal_xml.lut.shape == (256, 4)
    assert tuple(int(x) for x in pal_xml.lut[0, :3]) == (250, 250, 250)
    assert tuple(int(x) for x in pal_xml.lut[255, :3]) == (220, 0, 0)

    # 2. JASC-PAL text format
    jasc_path = tmp_path / "CustomThermal.pal"
    jasc_path.write_text(
        "JASC-PAL\n0100\n3\n0 0 0\n255 128 0\n255 255 255\n",
        encoding="utf-8",
    )
    pal_jasc = parse_pal_file(jasc_path)
    assert pal_jasc.lut.shape == (256, 4)
    assert tuple(int(x) for x in pal_jasc.lut[0, :3]) == (0, 0, 0)
    assert tuple(int(x) for x in pal_jasc.lut[255, :3]) == (255, 255, 255)

    # 3. Invalid XML / out-of-range RGB / empty files rejected cleanly
    empty = tmp_path / "empty.pal"
    empty.write_text("   \n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        parse_pal_file(empty)

    bad_rgb = tmp_path / "bad_rgb.pal"
    bad_rgb.write_text(
        '<Palette><MainColors><Color R="300" G="0" B="0" F="0"/></MainColors></Palette>',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="out of valid range"):
        parse_pal_file(bad_rgb)

    unknown_fmt = tmp_path / "unknown.pal"
    unknown_fmt.write_text("NOT A PALETTE FILE\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        parse_pal_file(unknown_fmt)


def test_custom_pal_registration_deduplication_and_gui_workflow(tmp_path: Path) -> None:
    app = _get_app()
    set_language("vi")

    # Create a custom dark JASC-PAL and a colliding-name OmniScan XML .pal
    custom_dark = tmp_path / "VISCO_Weld_Dark.pal"
    custom_dark.write_text(
        "JASC-PAL\n0100\n4\n10 10 20\n0 160 220\n255 210 0\n220 20 60\n",
        encoding="utf-8",
    )
    colliding = tmp_path / "EVDNT_Amplitude.pal"
    colliding.write_text(
        "<Palette><Version>2.0</Version><MainColors>"
        '<Color R="245" G="245" B="255" F="0"/>'
        '<Color R="120" G="0" B="180" F="0"/>'
        "</MainColors></Palette>",
        encoding="utf-8",
    )

    win = OpenNdeMainWindow()
    win.resize(1460, 860)
    win.show()
    win.open_nde_file(ALPHA_FIXTURE)
    win.ribbon._on_tab_clicked("display")
    app.processEvents()

    aw = win.analysis_workspace
    reg_dark = ""
    reg_collide = ""
    try:
        # 1. Default palette MUST be EVDNT_Amplitude with white BG on all 4 panes!
        assert win.ribbon.palette_combo.currentText() == "EVDNT_Amplitude"
        assert win.ribbon.remove_pal_btn.isVisible() is False
        for view in (aw.cscan_view, aw.bscan_view, aw.sscan_view, aw.ascan_view):
            assert view.plot.backgroundBrush().color().name().lower() == "#ffffff"

        # 2. Switching to EVDNT_Corrosion & EVDNT_ONDT updates all 4 views + MergeWorkspace
        win.ribbon.palette_combo.setCurrentText("EVDNT_Corrosion")
        app.processEvents()
        assert aw.cscan_view.plot.backgroundBrush().color().name().lower() == "#000000"
        assert win.merge_workspace._palette_name == "EVDNT_Corrosion"
        np.testing.assert_array_equal(aw.cscan_view.img_item.lut, get_lut("EVDNT_Corrosion"))

        win.ribbon.palette_combo.setCurrentText("EVDNT_ONDT")
        app.processEvents()
        assert aw.sscan_view.plot.backgroundBrush().color().name().lower() == "#000000"
        np.testing.assert_array_equal(aw.sscan_view.img_item.lut, get_lut("EVDNT_ONDT"))

        # 3. Built-in palettes cannot be removed
        assert unregister_custom_palette("EVDNT_Amplitude") is False

        # 4. Import custom dark .pal -> registered, selected, remove button visible
        reg_dark = win.load_custom_pal_file(custom_dark)
        app.processEvents()
        assert reg_dark == "VISCO_Weld_Dark"
        assert is_custom_palette(reg_dark) is True
        assert win.ribbon.palette_combo.currentText() == reg_dark
        assert win.ribbon.remove_pal_btn.isVisible() is True
        assert aw.cscan_view.plot.backgroundBrush().color().name().lower() == "#000000"
        assert win.merge_workspace._palette_name == reg_dark

        # 5. Re-importing exact same path refreshes in-place without duplicating entries
        before_count = win.ribbon.palette_combo.count()
        assert register_custom_pal_file(custom_dark) == reg_dark
        win.ribbon.refresh_palette_list(reg_dark)
        assert win.ribbon.palette_combo.count() == before_count

        # 6. Importing a file whose stem collides with built-in gets "(Custom)" suffix
        reg_collide = win.load_custom_pal_file(colliding)
        app.processEvents()
        assert reg_collide == "EVDNT_Amplitude (Custom)"
        assert aw.cscan_view.plot.backgroundBrush().color().name().lower() == "#ffffff"

        # 7. Clicking remove button removes active custom palette & returns to EVDNT_Amplitude
        win.ribbon.remove_pal_btn.click()
        app.processEvents()
        assert is_custom_palette(reg_collide) is False
        assert win.ribbon.palette_combo.currentText() == "EVDNT_Amplitude"
        assert win.ribbon.remove_pal_btn.isVisible() is False

        # 8. Bilingual tooltip retranslation check
        win.ribbon.lang_combo.setCurrentIndex(1)
        app.processEvents()
        assert "custom .pal" in win.ribbon.load_pal_btn.toolTip().lower()
    finally:
        if reg_dark:
            unregister_custom_palette(reg_dark)
        if reg_collide:
            unregister_custom_palette(reg_collide)
        set_language("vi")
        win.close()
        app.processEvents()
