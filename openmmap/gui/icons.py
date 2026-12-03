"""Vector-drawn topic icons (priority, progress, stock markers, indicators).

All artwork is drawn with QPainter so the application ships without bitmap
assets.  Unknown icon types from a file are drawn as a lettered disc and are
preserved unchanged in the document.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)

PRIORITY_COLORS = ["#d93025", "#ef6c00", "#e3a800", "#2e9d5b", "#1a8fd6",
                   "#3f51b5", "#8e24aa", "#5f6368", "#795548"]

# (group name, mutually exclusive?, [(IconType, label), ...])
ICON_GROUPS = [
    ("Smileys", True, [
        ("urn:mindjet:SmileyHappy", "Happy"), ("urn:mindjet:SmileyNeutral", "Neutral"),
        ("urn:mindjet:SmileySad", "Sad"), ("urn:mindjet:SmileyAngry", "Angry"),
        ("urn:mindjet:SmileyScreaming", "Surprised"),
    ]),
    ("Flags", True, [
        ("urn:mindjet:RedFlag", "Red flag"), ("urn:mindjet:OrangeFlag", "Orange flag"),
        ("urn:mindjet:YellowFlag", "Yellow flag"), ("urn:mindjet:GreenFlag", "Green flag"),
        ("urn:mindjet:BlueFlag", "Blue flag"), ("urn:mindjet:PurpleFlag", "Purple flag"),
        ("urn:mindjet:BlackFlag", "Black flag"),
    ]),
    ("Arrows", True, [
        ("urn:mindjet:ArrowRight", "Arrow right"), ("urn:mindjet:ArrowLeft", "Arrow left"),
        ("urn:mindjet:ArrowUp", "Arrow up"), ("urn:mindjet:ArrowDown", "Arrow down"),
        ("urn:mindjet:TwoEndArrow", "Two-way arrow"),
    ]),
    ("Symbols", False, [
        ("urn:mindjet:QuestionMark", "Question"), ("urn:mindjet:ExclamationMark", "Important"),
        ("urn:mindjet:ThumbsUp", "Thumbs up"), ("urn:mindjet:ThumbsDown", "Thumbs down"),
        ("urn:mindjet:LightBulb", "Idea"), ("urn:mindjet:Calendar", "Calendar"),
        ("urn:mindjet:Clock", "Time"), ("urn:mindjet:Dollar", "Money"),
        ("urn:mindjet:Stop", "Stop"), ("urn:mindjet:Emergency", "Risk"),
        ("urn:mindjet:MagnifyingGlass", "Research"), ("urn:mindjet:Star", "Star"),
    ]),
]
ICON_LABELS = {urn: label for _g, _x, items in ICON_GROUPS for urn, label in items}


def icon_group(icon_type: str) -> tuple[str, bool] | None:
    for name, exclusive, items in ICON_GROUPS:
        if any(urn == icon_type for urn, _ in items):
            return name, exclusive
    return None


def icon_label(icon_type: str) -> str:
    if icon_type in ICON_LABELS:
        return ICON_LABELS[icon_type]
    name = icon_type.rsplit(":", 1)[-1]
    return "".join(" " + c if c.isupper() and i else c for i, c in enumerate(name)).strip()


# ------------------------------------------------------------------ primitives
def _glyph_font(size: float, bold: bool = True) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(max(6, int(size)))
    f.setBold(bold)
    return f


def _disc(p: QPainter, r: QRectF, color: str) -> None:
    p.setPen(QPen(QColor(color).darker(125), max(0.8, r.width() / 16)))
    p.setBrush(QColor(color))
    p.drawEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))


def _disc_glyph(p: QPainter, r: QRectF, color: str, glyph: str) -> None:
    _disc(p, r, color)
    p.setPen(QColor("white"))
    p.setFont(_glyph_font(r.height() * 0.68))
    p.drawText(r, Qt.AlignCenter, glyph)


def _color_from_name(name: str) -> str:
    for key, col in (("red", "#e53935"), ("orange", "#fb8c00"), ("yellow", "#fdd835"),
                     ("green", "#43a047"), ("blue", "#1e88e5"), ("purple", "#8e24aa"),
                     ("pink", "#ec407a"), ("black", "#333333"), ("gray", "#9e9e9e"), ("grey", "#9e9e9e")):
        if key in name:
            return col
    return "#e53935"


def _smiley(p: QPainter, r: QRectF, name: str) -> None:
    face = "#ffd54f"
    if "angry" in name:
        face = "#ff8a65"
    _disc(p, r, face)
    w, h = r.width(), r.height()
    p.setBrush(QColor("#3e2723"))
    p.setPen(Qt.NoPen)
    er = w * 0.08
    p.drawEllipse(QPointF(r.left() + w * 0.34, r.top() + h * 0.38), er, er * 1.2)
    p.drawEllipse(QPointF(r.left() + w * 0.66, r.top() + h * 0.38), er, er * 1.2)
    pen = QPen(QColor("#3e2723"), max(1.0, w / 12))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    mouth = QRectF(r.left() + w * 0.28, r.top() + h * 0.42, w * 0.44, h * 0.34)
    if "happy" in name:
        p.drawArc(mouth, 200 * 16, 140 * 16)
    elif "sad" in name or "angry" in name:
        p.drawArc(mouth.translated(0, h * 0.2), 20 * 16, 140 * 16)
    elif "scream" in name or "surpris" in name:
        p.setBrush(QColor("#3e2723"))
        p.drawEllipse(QPointF(r.center().x(), r.top() + h * 0.7), w * 0.1, h * 0.13)
    else:
        y = r.top() + h * 0.68
        p.drawLine(QPointF(r.left() + w * 0.32, y), QPointF(r.left() + w * 0.68, y))


def _flag(p: QPainter, r: QRectF, color: str) -> None:
    w, h = r.width(), r.height()
    pole = QPen(QColor("#555555"), max(1.0, w / 12))
    pole.setCapStyle(Qt.RoundCap)
    p.setPen(pole)
    x0 = r.left() + w * 0.22
    p.drawLine(QPointF(x0, r.top() + h * 0.1), QPointF(x0, r.bottom() - h * 0.05))
    path = QPainterPath()
    path.moveTo(x0, r.top() + h * 0.12)
    path.cubicTo(r.left() + w * 0.5, r.top(), r.left() + w * 0.6, r.top() + h * 0.28, r.right() - w * 0.08, r.top() + h * 0.14)
    path.lineTo(r.right() - w * 0.08, r.top() + h * 0.56)
    path.cubicTo(r.left() + w * 0.6, r.top() + h * 0.7, r.left() + w * 0.5, r.top() + h * 0.42, x0, r.top() + h * 0.56)
    path.closeSubpath()
    p.setPen(QPen(QColor(color).darker(140), max(0.7, w / 20)))
    p.setBrush(QColor(color))
    p.drawPath(path)


def _arrow(p: QPainter, r: QRectF, name: str) -> None:
    _disc(p, r, "#1e88e5")
    c = r.center()
    s = r.width() * 0.3
    angle = {"right": 0, "left": 180, "up": -90, "down": 90}
    p.setPen(QPen(QColor("white"), max(1.2, r.width() / 9), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if "twoend" in name or "both" in name or "leftright" in name:
        p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
        for d in (1, -1):
            tip = QPointF(c.x() + d * s, c.y())
            p.drawLine(tip, QPointF(tip.x() - d * s * 0.5, c.y() - s * 0.5))
            p.drawLine(tip, QPointF(tip.x() - d * s * 0.5, c.y() + s * 0.5))
        return
    deg = next((v for k, v in angle.items() if k in name), 0)
    p.save()
    p.translate(c)
    p.rotate(deg)
    p.drawLine(QPointF(-s, 0), QPointF(s, 0))
    p.drawLine(QPointF(s, 0), QPointF(s * 0.35, -s * 0.6))
    p.drawLine(QPointF(s, 0), QPointF(s * 0.35, s * 0.6))
    p.restore()


def _thumb(p: QPainter, r: QRectF, up: bool) -> None:
    _disc(p, r, "#43a047" if up else "#e53935")
    c = r.center()
    s = r.width() * 0.26
    poly = QPolygonF([QPointF(c.x() - s, c.y() + s * 0.45), QPointF(c.x() + s, c.y() + s * 0.45),
                      QPointF(c.x(), c.y() - s * 0.75)])
    if not up:
        poly = QPolygonF([QPointF(pt.x(), 2 * c.y() - pt.y()) for pt in poly])
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("white"))
    p.drawPolygon(poly)


def _bulb(p: QPainter, r: QRectF) -> None:
    w, h = r.width(), r.height()
    glass = QRectF(r.left() + w * 0.2, r.top() + h * 0.05, w * 0.6, h * 0.6)
    p.setPen(QPen(QColor("#c49000"), max(0.8, w / 16)))
    p.setBrush(QColor("#ffe066"))
    p.drawEllipse(glass)
    p.setBrush(QColor("#9e9e9e"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(r.left() + w * 0.36, r.top() + h * 0.64, w * 0.28, h * 0.28), 1.5, 1.5)


def _calendar(p: QPainter, r: QRectF) -> None:
    w, h = r.width(), r.height()
    body = r.adjusted(w * 0.08, h * 0.12, -w * 0.08, -h * 0.06)
    p.setPen(QPen(QColor("#5f6368"), max(0.8, w / 16)))
    p.setBrush(QColor("white"))
    p.drawRoundedRect(body, 2, 2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#e53935"))
    p.drawRect(QRectF(body.left(), body.top(), body.width(), body.height() * 0.3))
    p.setBrush(QColor("#5f6368"))
    for i in range(3):
        for j in range(2):
            p.drawRect(QRectF(body.left() + body.width() * (0.18 + i * 0.25), body.top() + body.height() * (0.45 + j * 0.25),
                              body.width() * 0.14, body.height() * 0.14))


def _clock(p: QPainter, r: QRectF) -> None:
    _disc(p, r, "#ffffff")
    p.setPen(QPen(QColor("#37474f"), max(1.0, r.width() / 12), Qt.SolidLine, Qt.RoundCap))
    c = r.center()
    p.drawLine(c, QPointF(c.x(), r.top() + r.height() * 0.22))
    p.drawLine(c, QPointF(r.left() + r.width() * 0.72, c.y()))


def _octagon(p: QPainter, r: QRectF) -> None:
    c = r.center()
    rad = r.width() / 2
    poly = QPolygonF([QPointF(c.x() + rad * math.cos(math.radians(22.5 + 45 * i)),
                              c.y() + rad * math.sin(math.radians(22.5 + 45 * i))) for i in range(8)])
    p.setPen(QPen(QColor("#b71c1c"), 0.8))
    p.setBrush(QColor("#e53935"))
    p.drawPolygon(poly)
    p.setPen(QPen(QColor("white"), max(1.2, r.width() / 9)))
    p.drawLine(QPointF(r.left() + r.width() * 0.3, c.y()), QPointF(r.right() - r.width() * 0.3, c.y()))


def _warning(p: QPainter, r: QRectF) -> None:
    poly = QPolygonF([QPointF(r.center().x(), r.top() + 1), QPointF(r.right() - 0.5, r.bottom() - 1),
                      QPointF(r.left() + 0.5, r.bottom() - 1)])
    p.setPen(QPen(QColor("#b71c1c"), 0.8))
    p.setBrush(QColor("#f44336"))
    p.drawPolygon(poly)
    p.setPen(QColor("white"))
    p.setFont(_glyph_font(r.height() * 0.6))
    p.drawText(r.adjusted(0, r.height() * 0.15, 0, 0), Qt.AlignCenter, "!")


def _magnifier(p: QPainter, r: QRectF) -> None:
    w = r.width()
    p.setPen(QPen(QColor("#455a64"), max(1.4, w / 8), Qt.SolidLine, Qt.RoundCap))
    p.setBrush(QColor("#e3f2fd"))
    lens = QRectF(r.left() + w * 0.1, r.top() + w * 0.1, w * 0.55, w * 0.55)
    p.drawEllipse(lens)
    p.drawLine(QPointF(r.left() + w * 0.6, r.top() + w * 0.6), QPointF(r.right() - w * 0.1, r.bottom() - w * 0.1))


def _star(p: QPainter, r: QRectF) -> None:
    c = r.center()
    outer, inner = r.width() / 2, r.width() / 4.6
    pts = []
    for i in range(10):
        rad = outer if i % 2 == 0 else inner
        a = math.radians(-90 + 36 * i)
        pts.append(QPointF(c.x() + rad * math.cos(a), c.y() + rad * math.sin(a)))
    p.setPen(QPen(QColor("#c49000"), 0.8))
    p.setBrush(QColor("#ffca28"))
    p.drawPolygon(QPolygonF(pts))


def _check(p: QPainter, r: QRectF, color: str = "#2e9d5b") -> None:
    _disc(p, r, color)
    pen = QPen(QColor("white"), max(1.4, r.width() / 8), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    w, h = r.width(), r.height()
    path = QPainterPath(QPointF(r.left() + w * 0.27, r.top() + h * 0.52))
    path.lineTo(r.left() + w * 0.44, r.top() + h * 0.68)
    path.lineTo(r.left() + w * 0.74, r.top() + h * 0.34)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


# ------------------------------------------------------------------ public painters
def paint_priority(p: QPainter, r: QRectF, n: int) -> None:
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    _disc_glyph(p, r, PRIORITY_COLORS[(n - 1) % 9], str(n))
    p.restore()


def paint_progress(p: QPainter, r: QRectF, pct: int) -> None:
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    if pct >= 100:
        _check(p, r)
    else:
        rr = r.adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#2e9d5b"), max(1.0, r.width() / 14)))
        p.setBrush(QColor("white"))
        p.drawEllipse(rr)
        if pct > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2e9d5b"))
            p.drawPie(rr.adjusted(1.5, 1.5, -1.5, -1.5), 90 * 16, -int(360 * 16 * pct / 100))
    p.restore()


def paint_icon(p: QPainter, r: QRectF, icon_type: str) -> None:
    name = icon_type.rsplit(":", 1)[-1].lower()
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    try:
        if "smiley" in name:
            _smiley(p, r, name)
        elif "flag" in name:
            _flag(p, r, _color_from_name(name))
        elif "arrow" in name:
            _arrow(p, r, name)
        elif "question" in name:
            _disc_glyph(p, r, "#3b82f6", "?")
        elif "exclamation" in name or "important" in name:
            _disc_glyph(p, r, "#f59e0b", "!")
        elif "emergency" in name or "warning" in name or "risk" in name:
            _warning(p, r)
        elif "thumbsup" in name or "thumbup" in name:
            _thumb(p, r, True)
        elif "thumbsdown" in name or "thumbdown" in name:
            _thumb(p, r, False)
        elif "bulb" in name or "idea" in name:
            _bulb(p, r)
        elif "calendar" in name:
            _calendar(p, r)
        elif "clock" in name or "time" in name:
            _clock(p, r)
        elif "dollar" in name or "money" in name or "cost" in name:
            _disc_glyph(p, r, "#2e9d5b", "$")
        elif "stop" in name or "noentry" in name:
            _octagon(p, r)
        elif "magnif" in name or "search" in name:
            _magnifier(p, r)
        elif "star" in name:
            _star(p, r)
        elif "check" in name or name in ("ok", "done", "yes"):
            _check(p, r)
        elif name.startswith("prio") and name[-1:].isdigit():
            paint_priority(p, r, int(name[-1]))
        else:
            _disc_glyph(p, r, "#94a3b8", (name[:1] or "?").upper())
    finally:
        p.restore()


def paint_indicator(p: QPainter, r: QRectF, kind: str, color: QColor) -> None:
    """Small indicators shown after the topic text: notes, link, attachment."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(color, max(1.0, r.width() / 11), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    w, h = r.width(), r.height()
    if kind == "notes":
        page = QPainterPath()
        page.moveTo(r.left() + w * 0.18, r.top() + h * 0.08)
        page.lineTo(r.left() + w * 0.62, r.top() + h * 0.08)
        page.lineTo(r.right() - w * 0.16, r.top() + h * 0.3)
        page.lineTo(r.right() - w * 0.16, r.bottom() - h * 0.06)
        page.lineTo(r.left() + w * 0.18, r.bottom() - h * 0.06)
        page.closeSubpath()
        p.setBrush(QColor(255, 255, 255, 220))
        p.drawPath(page)
        for i in range(3):
            y = r.top() + h * (0.42 + i * 0.17)
            p.drawLine(QPointF(r.left() + w * 0.32, y), QPointF(r.right() - w * 0.3, y))
    elif kind == "link":
        p.drawEllipse(r.adjusted(w * 0.08, h * 0.08, -w * 0.08, -h * 0.08))
        p.drawEllipse(r.adjusted(w * 0.32, h * 0.08, -w * 0.32, -h * 0.08))
        p.drawLine(QPointF(r.left() + w * 0.1, r.center().y()), QPointF(r.right() - w * 0.1, r.center().y()))
    elif kind == "attachment":
        path = QPainterPath()
        path.moveTo(r.left() + w * 0.62, r.top() + h * 0.3)
        path.lineTo(r.left() + w * 0.62, r.bottom() - h * 0.25)
        path.arcTo(QRectF(r.left() + w * 0.3, r.bottom() - h * 0.42, w * 0.32, h * 0.34), 0, -180)
        path.lineTo(r.left() + w * 0.3, r.top() + h * 0.22)
        path.arcTo(QRectF(r.left() + w * 0.3, r.top() + h * 0.06, w * 0.44, h * 0.3), 180, -180)
        path.lineTo(r.left() + w * 0.74, r.bottom() - h * 0.3)
        p.drawPath(path)
    p.restore()


def _relationship_glyph(p: QPainter, r: QRectF) -> None:
    """Dashed curved arrow (toolbar icon for relationships)."""
    col = QColor("#6d5bd0")
    pen = QPen(col, 1.6, Qt.DashLine, Qt.FlatCap)
    pen.setDashPattern([2.2, 1.6])
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    a = QPointF(r.left() + 1, r.bottom() - 2)
    b = QPointF(r.right() - 2, r.top() + 3)
    path = QPainterPath(a)
    path.cubicTo(QPointF(r.left() + 1, r.top() + 4), QPointF(r.center().x(), r.top()), b)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawPolygon(QPolygonF([b, QPointF(b.x() - 6, b.y() - 2.5), QPointF(b.x() - 3.5, b.y() + 4)]))


def _picture_glyph(p: QPainter, r: QRectF) -> None:
    """Framed landscape (toolbar icon for picture topics)."""
    box = r.adjusted(1, 3, -1, -2)
    p.setPen(QPen(QColor("#4b5563"), 1.3))
    p.setBrush(QColor("#eef4fb"))
    p.drawRoundedRect(box, 2, 2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#4fa56a"))
    p.drawPolygon(QPolygonF([QPointF(box.left() + 1.5, box.bottom() - 1), QPointF(box.left() + box.width() * 0.4, box.top() + box.height() * 0.4),
                             QPointF(box.left() + box.width() * 0.65, box.bottom() - 1)]))
    p.setBrush(QColor("#2e98c7"))
    p.drawPolygon(QPolygonF([QPointF(box.left() + box.width() * 0.45, box.bottom() - 1), QPointF(box.left() + box.width() * 0.7, box.top() + box.height() * 0.55),
                             QPointF(box.right() - 1.5, box.bottom() - 1)]))
    p.setBrush(QColor("#ee9a3a"))
    p.drawEllipse(QPointF(box.right() - 3.5, box.top() + 3.5), 1.8, 1.8)


def icon_pixmap(kind: str, value=None, size: int = 18) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(1, 1, size - 2, size - 2)
    if kind == "priority":
        paint_priority(p, r, int(value))
    elif kind == "progress":
        paint_progress(p, r, int(value))
    elif kind == "icon":
        paint_icon(p, r, value)
    elif kind == "relationship":
        _relationship_glyph(p, r)
    elif kind == "picture":
        _picture_glyph(p, r)
    else:
        paint_indicator(p, r, kind, QColor("#4b5563"))
    p.end()
    return pm


def qicon(kind: str, value=None, size: int = 18) -> QIcon:
    return QIcon(icon_pixmap(kind, value, size))


def missing_image(size: tuple[float, float] | None = None) -> QPixmap:
    """Stand-in for a picture whose data is missing or cannot be decoded, so the
    topic shows that a picture belongs there instead of an empty box."""
    w, h = size if size and size[0] > 4 and size[1] > 4 else (96.0, 64.0)
    w, h = max(24, min(int(w), 600)), max(18, min(int(h), 600))
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(QColor("#f3f4f6"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#9ca3af"), 1, Qt.DashLine))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
    g = min(22.0, w - 6, h - 6)
    _picture_glyph(p, QRectF((w - g) / 2, (h - g) / 2, g, g))
    p.end()
    return pm


def app_icon() -> QIcon:
    """A small original mind-map glyph used as the window icon."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        s = size / 64.0
        p.setPen(QPen(QColor("#5869d8"), 3.2 * s, Qt.SolidLine, Qt.RoundCap))
        c = QPointF(32 * s, 32 * s)
        nodes = [(10, 12, "#e05a47"), (54, 14, "#ee9a3a"), (8, 50, "#4fa56a"), (55, 50, "#2e98c7")]
        for x, y, _ in nodes:
            p.drawLine(c, QPointF(x * s, y * s))
        for x, y, col in nodes:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(x * s, y * s), 7 * s, 7 * s)
        p.setBrush(QColor("#2b3a55"))
        p.drawRoundedRect(QRectF(18 * s, 23 * s, 28 * s, 18 * s), 7 * s, 7 * s)
        p.end()
        icon.addPixmap(pm)
    return icon
