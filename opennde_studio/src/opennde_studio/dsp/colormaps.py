"""Authentic Evident OmniScan / OmniPC ultrasonic amplitude and TOFD colormaps."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg


def _build_lut(stops: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    """Interpolate RGB stops in [0, 1] into a (256, 4) uint8 RGBA lookup table."""
    positions = np.array([s[0] for s in stops], dtype=np.float64)
    colors = np.array([s[1] for s in stops], dtype=np.float64)
    grid = np.linspace(0.0, 1.0, 256)
    lut = np.empty((256, 4), dtype=np.uint8)
    for ch in range(3):
        lut[:, ch] = np.clip(np.round(np.interp(grid, positions, colors[:, ch])), 0, 255).astype(
            np.uint8
        )
    lut[:, 3] = 255
    return lut


# Authentic OmniPC / OmniScan X3-X4 white-background UT/PAUT amplitude palette
# Low noise -> pure white, rising through pale blue, royal blue, cyan, green, yellow, orange, crimson
OMNISCAN_WHITE_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (255, 255, 255)),
    (0.08, (242, 246, 255)),
    (0.16, (170, 206, 248)),
    (0.28, (30, 102, 224)),
    (0.42, (0, 196, 210)),
    (0.56, (60, 208, 72)),
    (0.70, (245, 228, 30)),
    (0.84, (245, 118, 12)),
    (0.94, (220, 20, 20)),
    (1.00, (128, 0, 32)),
]

# Dark-background OmniScan S-Scan / B-Scan palette (matches black plot canvas cleanly)
OMNISCAN_DARK_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (0, 0, 0)),
    (0.07, (8, 16, 42)),
    (0.18, (18, 64, 168)),
    (0.32, (0, 162, 232)),
    (0.48, (36, 204, 110)),
    (0.65, (246, 224, 34)),
    (0.82, (248, 112, 16)),
    (0.94, (226, 22, 22)),
    (1.00, (255, 255, 255)),
]

# Classic bipolar TOFD D-Scan / B-Scan grayscale (negative = black, 0 = mid-gray, positive = white)
TOFD_GRAY_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (10, 10, 12)),
    (0.50, (132, 136, 144)),
    (1.00, (250, 250, 252)),
]

# High-contrast Ironbow / Thermal NDT palette
IRONBOW_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (0, 0, 0)),
    (0.20, (44, 16, 112)),
    (0.45, (164, 36, 116)),
    (0.70, (238, 116, 24)),
    (0.90, (254, 224, 68)),
    (1.00, (255, 255, 255)),
]

PALETTE_REGISTRY: dict[str, list[tuple[float, tuple[int, int, int]]]] = {
    "OmniScan Classic (White BG)": OMNISCAN_WHITE_STOPS,
    "OmniScan Dark": OMNISCAN_DARK_STOPS,
    "TOFD Grayscale": TOFD_GRAY_STOPS,
    "Ironbow NDT": IRONBOW_STOPS,
}


def is_light_palette(palette_name: str) -> bool:
    """Return True when the palette uses a white background (OmniScan Classic)."""
    return palette_name == "OmniScan Classic (White BG)"


def get_lut(palette_name: str = "OmniScan Classic (White BG)") -> np.ndarray:
    """Return a (256, 4) uint8 RGBA LUT for PyQtGraph ImageItem.setLookupTable."""
    stops = PALETTE_REGISTRY.get(palette_name, OMNISCAN_WHITE_STOPS)
    return _build_lut(stops)


def get_pg_colormap(palette_name: str = "OmniScan Classic (White BG)") -> pg.ColorMap:
    """Return a pyqtgraph.ColorMap object for ColorBarItem legends."""
    stops = PALETTE_REGISTRY.get(palette_name, OMNISCAN_WHITE_STOPS)
    pos = np.array([s[0] for s in stops], dtype=np.float64)
    cols = np.array([(*s[1], 255) for s in stops], dtype=np.ubyte)
    return pg.ColorMap(pos=pos, color=cols)
