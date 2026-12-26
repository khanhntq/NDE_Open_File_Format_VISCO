"""Evident / Olympus OmniPC colored ruler AxisItem and axis color convention constants.

Color conventions matching Evident / Olympus OmniPC (and user specification):
- UT TrueDepth / Sound Path (``ut``):       Purple (tím)       — ``#A174AE``
- Scan axis (``scan``):                     Teal (xanh cổ vịt) — ``#009BA8``
- Index axis (``index``):                   Jade (xanh ngọc)   — ``#22AD80``
- VPA / Beam Angle axis (``vpa``):          Gray (xám)         — ``#8F98A3``
- Echo Amplitude axis (``amplitude``):      Light Yellow       — ``#E6EA7E``
- Time-of-Flight companion axis (``time``): Soft Purple        — ``#C5A5CF``
"""

from __future__ import annotations

from dataclasses import dataclass

import pyqtgraph as pg
from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QFont, QPen


@dataclass(frozen=True, slots=True)
class OlympusAxisStyle:
    """Visual styling for a single Olympus OmniPC colored ruler bar."""

    role: str
    fill: str
    border: str
    text: str
    tick: str


OLYMPUS_AXIS_STYLES: dict[str, OlympusAxisStyle] = {
    # UT TrueDepth / Sound Path — Purple (tím)
    "ut": OlympusAxisStyle(
        role="ut",
        fill="#A174AE",
        border="#6D437A",
        text="#1A0C20",
        tick="#2D1536",
    ),
    # Scan axis — Teal (xanh cổ vịt)
    "scan": OlympusAxisStyle(
        role="scan",
        fill="#009BA8",
        border="#006670",
        text="#05181C",
        tick="#072830",
    ),
    # Index axis — Jade / turquoise green (xanh ngọc)
    "index": OlympusAxisStyle(
        role="index",
        fill="#22AD80",
        border="#147555",
        text="#052117",
        tick="#0A3324",
    ),
    # VPA / Beam Angle axis — Gray (xám)
    "vpa": OlympusAxisStyle(
        role="vpa",
        fill="#9AA3AE",
        border="#646E7A",
        text="#111827",
        tick="#1F2937",
    ),
    # Echo Amplitude axis — Light Yellow (vàng nhạt)
    "amplitude": OlympusAxisStyle(
        role="amplitude",
        fill="#E6EA7E",
        border="#A9AE42",
        text="#1D2005",
        tick="#33380A",
    ),
    # Companion Time-of-Flight (µs) axis on A-Scan — Soft Purple
    "time": OlympusAxisStyle(
        role="time",
        fill="#C6A9D0",
        border="#8C6699",
        text="#1A0C20",
        tick="#2D1536",
    ),
}

# Shared compact pixel metrics (color-only ruler bars, no text label row)
# guaranteeing pixel-exact Scan viewport alignment across C-Scan & B-Scan
LEFT_AXIS_WIDTH_PX = 38
RIGHT_AXIS_WIDTH_PX = 34
BOTTOM_AXIS_HEIGHT_PX = 20

# Dark-blue cursor colors (xanh lam đậm) across all 4 views
CURSOR_COLOR_LIGHT = "#0B3D91"
CURSOR_COLOR_DARK = "#1E6BFF"
CURSOR_HOVER_COLOR = "#D97706"


def cursor_color(light: bool) -> str:
    """Return dark-blue cursor pen color adapted for light or dark plot background."""
    return CURSOR_COLOR_LIGHT if light else CURSOR_COLOR_DARK


def make_cursor_badge(
    role: str,
    *,
    anchor: tuple[float, float] = (0.0, 0.5),
    z_value: float = 25.0,
) -> pg.TextItem:
    """Create a compact pill badge matching an Olympus axis color for inline cursor readouts."""
    st = OLYMPUS_AXIS_STYLES.get(role, OLYMPUS_AXIS_STYLES["ut"])
    item = pg.TextItem("", color=st.text, anchor=anchor)
    font = QFont("Segoe UI", 7)
    font.setBold(True)
    item.setFont(font)
    item.fill = pg.mkBrush(st.fill)
    item.border = pg.mkPen(st.border, width=0.9)
    item.textItem.document().setDocumentMargin(1.0)
    item.setZValue(z_value)
    item.setVisible(False)
    return item


def style_cursor_badge(item: pg.TextItem, role: str) -> None:
    """Update an existing cursor badge's colors when the axis semantic role changes (e.g. VPA <-> Index)."""
    st = OLYMPUS_AXIS_STYLES.get(role, OLYMPUS_AXIS_STYLES["ut"])
    item.setColor(st.text)
    item.fill = pg.mkBrush(st.fill)
    item.border = pg.mkPen(st.border, width=0.9)
    item.update()


def format_cursor_value(val: float, role: str) -> str:
    """Format a compact cursor coordinate readout for display on its badge."""
    if role == "vpa":
        return f"{val:.1f}°"
    if role == "amplitude":
        return f"{val:.1f}%"
    return f"{val:.1f}"


class OlympusAxisItem(pg.AxisItem):
    """PyQtGraph AxisItem painted as a compact Olympus OmniPC solid colored ruler bar."""

    def __init__(
        self,
        orientation: str,
        role: str = "ut",
        **kwargs,
    ) -> None:
        self._olympus_style: OlympusAxisStyle = OLYMPUS_AXIS_STYLES.get(
            role, OLYMPUS_AXIS_STYLES["ut"]
        )
        self._logical_label: str = ""
        super().__init__(orientation=orientation, **kwargs)
        self.enableAutoSIPrefix(False)
        tick_font = QFont("Segoe UI", 8)
        tick_font.setBold(True)
        self.setTickFont(tick_font)
        self.setStyle(autoExpandTextSpace=False, tickLength=-4, tickTextOffset=2)
        self.showLabel(False)
        self._apply_olympus_pens()

    @property
    def olympus_role(self) -> str:
        return self._olympus_style.role

    @property
    def olympus_style(self) -> OlympusAxisStyle:
        return self._olympus_style

    @property
    def logical_label(self) -> str:
        """Semantic axis name stored for tooltips/accessibility while visual text is omitted."""
        return self._logical_label

    def set_olympus_role(self, role: str) -> None:
        style = OLYMPUS_AXIS_STYLES.get(role, OLYMPUS_AXIS_STYLES["ut"])
        self._olympus_style = style
        self._apply_olympus_pens()
        self.picture = None
        self.update()

    def _apply_olympus_pens(self) -> None:
        st = self._olympus_style
        self.setPen(pg.mkPen(st.tick, width=1.0))
        self.setTextPen(pg.mkPen(st.text))

    def setLabel(self, text=None, units=None, unitPrefix=None, **args):  # type: ignore[override]
        # Axis meaning is conveyed by the Olympus color bar; omit rendered label text
        # to maximize the data viewport while retaining tooltip metadata.
        self._logical_label = str(text) if text else ""
        if self._logical_label:
            self.setToolTip(self._logical_label)
        res = super().setLabel(text=None, units=None, unitPrefix=None, show=False)
        self.showLabel(False)
        return res

    def paint(self, p, opt, widget) -> None:  # type: ignore[override]
        st = self._olympus_style
        # Note: AxisItem.boundingRect() expands over the entire ViewBox for grid lines.
        # Restrict the solid ruler bar fill strictly to the laid-out axis strip size().
        sz = self.size()
        rect = QRectF(0.0, 0.0, float(sz.width()), float(sz.height())).adjusted(
            0.5, 0.5, -0.5, -0.5
        )
        if rect.width() > 0.0 and rect.height() > 0.0:
            p.save()
            p.fillRect(rect, QBrush(QColor(st.fill)))
            p.setPen(QPen(QColor(st.border), 1.0))
            p.drawRect(rect)
            p.restore()
        super().paint(p, opt, widget)
