"""The balance tab's sections: the rail down the left, and the panel each one opens beside the chart.

One section is open at a time. Clicking the open one again closes the panel, so the chart gets the
whole width. The rail's order is set in Settings → Section Order (``section_order`` in config.json).
"""

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

# key, rail label, panel title, icon: an SVG path in a 24×24 box, drawn as a 2 px line.
SECTIONS = (
    ("connect", "Connect", "Connection and tab", "M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"),
    (
        "record",
        "Record",
        "Recording and flow",
        "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    ),
    ("chart", "Chart", "Chart", "M3 3v18h18M7 15l4-4 3 3 5-6"),
    ("analysis", "Analysis", "Analysis and notes", "M4 20L20 4M4 4h6M14 20h6M17 14v6"),
    ("saving", "Saving", "Saving", "M5 3h11l3 3v15H5zM8 3v6h8V3M8 21v-7h8v7"),
)
SECTION_KEYS = [s[0] for s in SECTIONS]
# 2.0 had eight sections; three went into others in 2.1. A key saved by 2.0 (the open section in
# window_state.json, the order in config.json) means the section it went into.
MERGED = {"tab": "connect", "flow": "record", "notes": "analysis"}
DEFAULT_SECTION = "connect"
_BY_KEY = {s[0]: s for s in SECTIONS}

ICON_COLOR = "#9aa0a6"  # readable on the dark and the light theme


def section_label(key):
    return _BY_KEY[key][1]


def section_title(key):
    return _BY_KEY[key][2]


def section_key(key):
    """The section a saved key means now (2.0's tab, flow and notes were merged into others)."""
    return MERGED.get(key, key)


def section_order(config):
    """The rail's order: the saved one, then any section it doesn't list, in the default order."""
    saved = config.get("section_order") if isinstance(config, dict) else None
    saved = [section_key(k) for k in saved if isinstance(k, str)] if isinstance(saved, list) else []
    order = [k for k in saved if k in _BY_KEY]
    order = list(dict.fromkeys(order))
    return order + [k for k in SECTION_KEYS if k not in order]


def _pixmap(path, color, size):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>'
    )
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return pixmap


def section_icon(key, on_color, size=44):
    """The section's icon: grey, and ``on_color`` (the theme's highlight) while its section is open."""
    path = _BY_KEY[key][3]
    icon = QIcon()
    icon.addPixmap(_pixmap(path, ICON_COLOR, size), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_pixmap(path, on_color, size), QIcon.Mode.Normal, QIcon.State.On)
    return icon
