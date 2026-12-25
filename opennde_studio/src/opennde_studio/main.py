"""Entry point for OpenNDE Studio Windows desktop application."""

from __future__ import annotations

import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtWidgets import QApplication

from opennde_studio import __app_name__, __company__, __version__
from opennde_studio.ui.main_window import OpenNdeMainWindow


def _load_stylesheet() -> str:
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "opennde_studio" / "resources" / "themes" / "omnipc_dark.qss")
        candidates.append(Path(sys._MEIPASS) / "resources" / "themes" / "omnipc_dark.qss")
    candidates.append(Path(__file__).resolve().parent / "resources" / "themes" / "omnipc_dark.qss")
    for c in candidates:
        if c.is_file():
            return c.read_text(encoding="utf-8")
    return ""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv
    pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")

    app = QApplication(args)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__company__)
    app.setStyle("Fusion")

    qss = _load_stylesheet()
    if qss:
        app.setStyleSheet(qss)

    initial_file: Path | None = None
    if len(args) > 1:
        cand = Path(args[1])
        if cand.is_file():
            initial_file = cand

    win = OpenNdeMainWindow(initial_file=initial_file)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
