"""Authentic Evident OmniScan / OmniPC colormaps and custom .pal file loader.

Supports:
- Bundled Evident OmniScan XML v2.0 palettes:
  * ``EVDNT_Amplitude`` (default — white background, high-contrast flaw amplitude)
  * ``EVDNT_Corrosion`` (32-band stepped corrosion thickness palette)
  * ``EVDNT_ONDT`` (classic black-background OmniScan/ONDT palette)
- Built-in procedural palettes (``OmniScan Classic (White BG)``, ``OmniScan Dark``,
  ``TOFD Grayscale``, ``Ironbow NDT``).
- User-imported custom ``.pal`` files in either:
  * Evident / OmniScan XML v2.0 format (``<Palette><MainColors><Color R G B F/>...``)
  * JASC-PAL plain-text format (``JASC-PAL / 0100 / N / R G B ...``)
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyqtgraph as pg

StopList = list[tuple[float, tuple[int, int, int]]]

DEFAULT_PALETTE_NAME = "EVDNT_Amplitude"
_BUNDLED_PALETTE_STEMS: tuple[str, ...] = (
    "EVDNT_Amplitude",
    "EVDNT_Corrosion",
    "EVDNT_ONDT",
)


@dataclass(slots=True)
class PalPalette:
    """Parsed 256-entry RGBA lookup table loaded from a .pal definition file."""

    name: str
    lut: np.ndarray  # (256, 4) uint8 RGBA
    source_path: Path | None = None
    is_custom: bool = False
    version: str = "2.0"
    special_colors: list[tuple[int, int, int]] = field(default_factory=list)

    def to_stops(self) -> StopList:
        """Convert the 256-entry LUT into normalized [0, 1] RGB stops."""
        pos = np.linspace(0.0, 1.0, self.lut.shape[0])
        return [
            (float(p), (int(r), int(g), int(b)))
            for p, (r, g, b) in zip(pos, self.lut[:, :3])
        ]


def _build_lut(stops: StopList) -> np.ndarray:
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


def _colors_to_lut256(colors_rgb: list[tuple[int, int, int]]) -> np.ndarray:
    """Convert an arbitrary list of RGB tuples into an exact (256, 4) uint8 RGBA LUT.

    When exactly 256 entries are supplied (standard OmniScan .pal files), RGB values are
    preserved bit-for-bit without re-interpolation (retaining stepped bands such as
    ``EVDNT_Corrosion.pal``).
    """
    if not colors_rgb:
        raise ValueError("Palette file contains no color entries.")

    arr = np.asarray(colors_rgb, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise ValueError("Palette color entries must have exactly 3 channels (R, G, B).")
    arr = np.clip(np.round(arr), 0.0, 255.0)

    lut = np.empty((256, 4), dtype=np.uint8)
    if arr.shape[0] == 256:
        lut[:, :3] = arr.astype(np.uint8)
    elif arr.shape[0] == 1:
        lut[:, :3] = arr[0].astype(np.uint8)
    else:
        src_pos = np.linspace(0.0, 1.0, arr.shape[0])
        dst_pos = np.linspace(0.0, 1.0, 256)
        for ch in range(3):
            lut[:, ch] = np.clip(np.round(np.interp(dst_pos, src_pos, arr[:, ch])), 0, 255).astype(
                np.uint8
            )
    lut[:, 3] = 255
    return lut


def _parse_rgb_channel(raw: str | None, channel: str) -> int:
    if raw is None:
        raise ValueError(f"Missing '{channel}' attribute in palette <Color> tag.")
    val = int(round(float(raw.strip())))
    if not (0 <= val <= 255):
        raise ValueError(f"Color channel '{channel}'={val} is out of valid range 0..255.")
    return val


def _parse_omniscan_xml_pal(text: str, name: str, path: Path) -> PalPalette:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML syntax in palette '{path.name}': {exc}") from exc

    if root.tag.split("}")[-1].lower() != "palette":
        raise ValueError(
            f"Unsupported XML root <{root.tag}> in '{path.name}' (expected <Palette>)."
        )

    version = (root.findtext("Version") or "2.0").strip()

    special_colors: list[tuple[int, int, int]] = []
    for elem in root.findall("./SpecialColors/Color"):
        special_colors.append(
            (
                _parse_rgb_channel(elem.attrib.get("R"), "R"),
                _parse_rgb_channel(elem.attrib.get("G"), "G"),
                _parse_rgb_channel(elem.attrib.get("B"), "B"),
            )
        )

    main_colors: list[tuple[int, int, int]] = []
    for elem in root.findall("./MainColors/Color"):
        main_colors.append(
            (
                _parse_rgb_channel(elem.attrib.get("R"), "R"),
                _parse_rgb_channel(elem.attrib.get("G"), "G"),
                _parse_rgb_channel(elem.attrib.get("B"), "B"),
            )
        )

    # Fallback: accept flat <Color> children under <Palette> if <MainColors> omitted
    if not main_colors:
        for elem in root.findall("./Color"):
            main_colors.append(
                (
                    _parse_rgb_channel(elem.attrib.get("R"), "R"),
                    _parse_rgb_channel(elem.attrib.get("G"), "G"),
                    _parse_rgb_channel(elem.attrib.get("B"), "B"),
                )
            )

    if not main_colors:
        raise ValueError(f"No <MainColors>/<Color> entries found in '{path.name}'.")

    return PalPalette(
        name=name,
        lut=_colors_to_lut256(main_colors),
        source_path=path,
        version=version,
        special_colors=special_colors,
    )


def _parse_jasc_pal(text: str, name: str, path: Path) -> PalPalette:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 4 or lines[0].upper() != "JASC-PAL":
        raise ValueError(f"Invalid JASC-PAL header in '{path.name}'.")
    try:
        count = int(lines[2])
    except ValueError as exc:
        raise ValueError(f"Invalid color count in JASC-PAL '{path.name}': {lines[2]!r}") from exc
    if count <= 0:
        raise ValueError(f"JASC-PAL '{path.name}' declares {count} colors (must be > 0).")

    colors: list[tuple[int, int, int]] = []
    for ln in lines[3 : 3 + count]:
        parts = ln.split()
        if len(parts) < 3:
            raise ValueError(f"Invalid RGB entry in JASC-PAL '{path.name}': {ln!r}")
        r, g, b = (_parse_rgb_channel(parts[i], ch) for i, ch in enumerate(("R", "G", "B")))
        colors.append((r, g, b))

    if not colors:
        raise ValueError(f"No RGB entries found in JASC-PAL '{path.name}'.")

    return PalPalette(
        name=name,
        lut=_colors_to_lut256(colors),
        source_path=path,
        version=lines[1],
    )


def parse_pal_file(path: str | Path, *, name: str | None = None) -> PalPalette:
    """Parse an Evident/OmniScan XML ``.pal`` or JASC-PAL text ``.pal`` file.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        ValueError: If the file format or color values are invalid.
    """
    pal_path = Path(path)
    if not pal_path.is_file():
        raise FileNotFoundError(f"Palette file not found: {pal_path}")

    raw_bytes = pal_path.read_bytes()
    text: str | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"Cannot decode palette file '{pal_path.name}'.")

    stripped = text.lstrip()
    if not stripped:
        raise ValueError(f"Palette file '{pal_path.name}' is empty.")

    pal_name = (name or pal_path.stem).strip() or pal_path.stem
    if stripped.startswith("<"):
        return _parse_omniscan_xml_pal(stripped, pal_name, pal_path)
    if stripped.upper().startswith("JASC-PAL"):
        return _parse_jasc_pal(stripped, pal_name, pal_path)

    raise ValueError(
        f"Unsupported .pal format in '{pal_path.name}'. Expected OmniScan XML (<Palette>) or JASC-PAL."
    )


def _find_bundled_palettes_dir() -> Path | None:
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "opennde_studio" / "resources" / "palettes")
    candidates.append(Path(__file__).resolve().parents[1] / "resources" / "palettes")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


# Authentic OmniPC / OmniScan X3-X4 white-background UT/PAUT amplitude palette
# Low noise -> pure white, rising through pale blue, royal blue, cyan, green, yellow, orange, crimson
OMNISCAN_WHITE_STOPS: StopList = [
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
OMNISCAN_DARK_STOPS: StopList = [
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
TOFD_GRAY_STOPS: StopList = [
    (0.00, (10, 10, 12)),
    (0.50, (132, 136, 144)),
    (1.00, (250, 250, 252)),
]

# High-contrast Ironbow / Thermal NDT palette
IRONBOW_STOPS: StopList = [
    (0.00, (0, 0, 0)),
    (0.20, (44, 16, 112)),
    (0.45, (164, 36, 116)),
    (0.70, (238, 116, 24)),
    (0.90, (254, 224, 68)),
    (1.00, (255, 255, 255)),
]

_BUILTIN_LUTS: dict[str, np.ndarray] = {}
_CUSTOM_PALETTES: dict[str, PalPalette] = {}
_BUILTIN_NAMES: set[str] = set()
PALETTE_REGISTRY: dict[str, StopList] = {}


def _init_builtin_palettes() -> None:
    pal_dir = _find_bundled_palettes_dir()
    if pal_dir is not None:
        for stem in _BUNDLED_PALETTE_STEMS:
            fpath = pal_dir / f"{stem}.pal"
            if fpath.is_file():
                pal = parse_pal_file(fpath, name=stem)
                _BUILTIN_LUTS[stem] = pal.lut
                PALETTE_REGISTRY[stem] = pal.to_stops()
                _BUILTIN_NAMES.add(stem)

    procedural: list[tuple[str, StopList]] = [
        ("OmniScan Classic (White BG)", OMNISCAN_WHITE_STOPS),
        ("OmniScan Dark", OMNISCAN_DARK_STOPS),
        ("TOFD Grayscale", TOFD_GRAY_STOPS),
        ("Ironbow NDT", IRONBOW_STOPS),
    ]
    for pname, stops in procedural:
        _BUILTIN_LUTS[pname] = _build_lut(stops)
        PALETTE_REGISTRY[pname] = stops
        _BUILTIN_NAMES.add(pname)


_init_builtin_palettes()


def _fallback_lut() -> np.ndarray:
    if DEFAULT_PALETTE_NAME in _BUILTIN_LUTS:
        return _BUILTIN_LUTS[DEFAULT_PALETTE_NAME]
    return _BUILTIN_LUTS["OmniScan Classic (White BG)"]


def list_palette_names() -> list[str]:
    """Return ordered list of all built-in and loaded custom palette names."""
    return list(PALETTE_REGISTRY.keys())


def is_custom_palette(palette_name: str) -> bool:
    """Return True if ``palette_name`` was imported by the user from a custom .pal file."""
    return palette_name in _CUSTOM_PALETTES


def get_custom_palette_paths() -> list[str]:
    """Return resolved file paths for all currently registered custom .pal palettes."""
    return [
        str(p.source_path)
        for p in _CUSTOM_PALETTES.values()
        if p.source_path is not None
    ]


def get_palette_source_path(palette_name: str) -> Path | None:
    """Return source .pal Path for a custom palette, or bundled path if available."""
    if palette_name in _CUSTOM_PALETTES:
        return _CUSTOM_PALETTES[palette_name].source_path
    pal_dir = _find_bundled_palettes_dir()
    if pal_dir is not None and palette_name in _BUNDLED_PALETTE_STEMS:
        cand = pal_dir / f"{palette_name}.pal"
        if cand.is_file():
            return cand
    return None


def register_custom_pal_file(path: str | Path, *, name: str | None = None) -> str:
    """Parse and register a user ``.pal`` file in the global palette registry.

    If the exact same file path is already registered as a custom palette, it is refreshed
    in-place under its existing name. If another palette already uses the same stem name,
    a unique suffix (e.g. ``" (Custom)"``, ``" (2)"``) is appended.
    """
    pal_path = Path(path).resolve()

    # Reuse existing entry when re-importing the same path
    for existing_name, existing_pal in _CUSTOM_PALETTES.items():
        if existing_pal.source_path is not None and existing_pal.source_path.resolve() == pal_path:
            refreshed = parse_pal_file(pal_path, name=existing_name)
            refreshed.is_custom = True
            _CUSTOM_PALETTES[existing_name] = refreshed
            PALETTE_REGISTRY[existing_name] = refreshed.to_stops()
            return existing_name

    base_name = (name or pal_path.stem).strip() or pal_path.stem
    reg_name = base_name
    if reg_name in _BUILTIN_NAMES or reg_name in _CUSTOM_PALETTES:
        reg_name = f"{base_name} (Custom)"
        idx = 2
        while reg_name in _BUILTIN_NAMES or reg_name in _CUSTOM_PALETTES:
            reg_name = f"{base_name} (Custom {idx})"
            idx += 1

    pal = parse_pal_file(pal_path, name=reg_name)
    pal.is_custom = True
    _CUSTOM_PALETTES[reg_name] = pal
    PALETTE_REGISTRY[reg_name] = pal.to_stops()
    return reg_name


def unregister_custom_palette(palette_name: str) -> bool:
    """Remove a custom palette from the global registry (built-in palettes cannot be removed)."""
    if palette_name not in _CUSTOM_PALETTES:
        return False
    _CUSTOM_PALETTES.pop(palette_name, None)
    PALETTE_REGISTRY.pop(palette_name, None)
    return True


def _resolve_lut(palette_name: str) -> np.ndarray:
    if palette_name in _CUSTOM_PALETTES:
        return _CUSTOM_PALETTES[palette_name].lut
    if palette_name in _BUILTIN_LUTS:
        return _BUILTIN_LUTS[palette_name]
    if palette_name in PALETTE_REGISTRY:
        return _build_lut(PALETTE_REGISTRY[palette_name])
    return _fallback_lut()


def is_light_palette(palette_name: str) -> bool:
    """Return True when the palette's index-0 background color is light (e.g. white)."""
    lut = _resolve_lut(palette_name)
    r, g, b = float(lut[0, 0]), float(lut[0, 1]), float(lut[0, 2])
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return luminance >= 200.0


def get_lut(palette_name: str = DEFAULT_PALETTE_NAME) -> np.ndarray:
    """Return a (256, 4) uint8 RGBA LUT for PyQtGraph ImageItem.setLookupTable."""
    return _resolve_lut(palette_name).copy()


def get_pg_colormap(palette_name: str = DEFAULT_PALETTE_NAME) -> pg.ColorMap:
    """Return a pyqtgraph.ColorMap object for ColorBarItem legends."""
    lut = _resolve_lut(palette_name)
    pos = np.linspace(0.0, 1.0, lut.shape[0], dtype=np.float64)
    return pg.ColorMap(pos=pos, color=lut.astype(np.ubyte, copy=True))
