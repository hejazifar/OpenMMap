"""Graphics items used on the map canvas."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker,
                           QPen, QPolygonF, QTextCursor)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsTextItem, QStyle,
                               QStyleOptionGraphicsItem)

from . import icons
from .layout import LIST_TRUNK, TEXT_FLAGS, TRUNK, Node

TOGGLE_R = 6.5          # collapse / expand button on the branch junction
PLUS_R = 7.0            # hover "+" buttons
PLUS_GAP = 3.0          # gap between a "+" button and the topic or the collapse button
SIDES = ("top", "right", "bottom", "left")

PLUS_TIPS = {
    "child": "Add a subtopic",
    "child_first": "Add a subtopic (first)",
    "parent": "Add a parent topic",
    "before": "Add a topic before this one",
    "after": "Add a topic after this one",
    "main_left": "Add a main topic on the left",
    "main_right": "Add a main topic on the right",
    "main_top": "Add a main topic at the top",
    "main_bottom": "Add a main topic at the bottom",
}


# ============================================================================ text on any device
_SCREEN_DPI: int | None = None


def _screen_dpi() -> int:
    """The DPI text is measured at: Qt sizes fonts for the primary screen."""
    global _SCREEN_DPI
    if _SCREEN_DPI is None:
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        _SCREEN_DPI = round(screen.logicalDotsPerInchY()) if screen is not None else 96
    return _SCREEN_DPI


def device_font(font: QFont, p: QPainter) -> QFont:
    """``font`` for drawing on the painter's device at the size it was laid out at.

    Point sizes are turned into pixels with the device's DPI and the painter then
    scales the map to the page as well, so on a PDF, printer or SVG device text
    came out larger or smaller than its box. This cancels the device's DPI."""
    dev = p.device()
    dpi = dev.logicalDpiY() if dev is not None else 0
    ref = _screen_dpi()
    if dpi <= 0 or dpi == ref or font.pointSizeF() <= 0:
        return font
    f = QFont(font)
    f.setPointSizeF(font.pointSizeF() * ref / dpi)
    return f


# ============================================================================ shapes
def shape_path(shape: str, r: QRectF) -> QPainterPath:
    path = QPainterPath()
    if shape == "Rectangle":
        path.addRect(r)
    elif shape == "Oval":
        path.addEllipse(r)
    elif shape == "Capsule":
        rad = r.height() / 2
        path.addRoundedRect(r, rad, rad)
    elif shape == "Hexagon":
        inset = min(r.height() / 2, r.width() / 4)
        path.addPolygon(QPolygonF([
            QPointF(r.left() + inset, r.top()), QPointF(r.right() - inset, r.top()),
            QPointF(r.right(), r.center().y()), QPointF(r.right() - inset, r.bottom()),
            QPointF(r.left() + inset, r.bottom()), QPointF(r.left(), r.center().y()),
        ]))
        path.closeSubpath()
    else:
        rad = min(9.0, r.height() / 3)
        path.addRoundedRect(r, rad, rad)
    return path


def edge_point(rect: QRectF, toward: QPointF) -> QPointF:
    """Point where the line from ``rect`` centre to ``toward`` leaves the rect."""
    c = rect.center()
    dx, dy = toward.x() - c.x(), toward.y() - c.y()
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return c
    sx = (rect.width() / 2) / abs(dx) if abs(dx) > 1e-6 else math.inf
    sy = (rect.height() / 2) / abs(dy) if abs(dy) > 1e-6 else math.inf
    s = min(sx, sy)
    return QPointF(c.x() + dx * s, c.y() + dy * s)


def junction(n: Node) -> QPointF | None:
    """Scene point where the lines to a topic's subtopics split.

    The collapse button sits on this point. The central topic has none: it
    cannot be collapsed, and its lines start at the topic itself."""
    if n.depth == 0 or not n.has_children:
        return None
    d = n.child_dir
    if d == "right":
        return QPointF(n.x + n.w + TRUNK, n.y + n.anchor_y)
    if d == "left":
        return QPointF(n.x - TRUNK, n.y + n.anchor_y)
    if d == "down":
        return QPointF(n.x + n.w / 2, n.y + n.h + TRUNK)
    return QPointF(n.x + min(14.0, n.w / 2), n.y + n.h + LIST_TRUNK)


def connector_path(p: Node, c: Node, kind: str, style: str = "curved") -> QPainterPath:
    """Branch line from parent ``p`` to child ``c``.

    ``style`` is 'curved' (smooth), 'angled' (right angles with sharp corners)
    or 'straight'."""
    path = QPainterPath()
    j = junction(p)
    if kind == "h":
        right = c.side >= 0
        ex = c.x if right else c.x + c.w
        ey = c.y + c.anchor_y
        if j is not None:
            sx, sy = j.x(), j.y()
        else:
            sx = p.x + p.w if right else p.x
            sy = p.y + (p.h / 2 if p.depth == 0 else p.anchor_y)
            if p.depth == 0 and style == "curved" and p.style.shape not in ("Line", "None"):
                sx += -8 if right else 8     # start slightly inside the central topic
        path.moveTo(sx, sy)
        if style == "straight":
            path.lineTo(ex, ey)
        elif style == "angled":
            mx = sx if j is not None else sx + (ex - sx) / 2
            path.lineTo(mx, sy)
            path.lineTo(mx, ey)
            path.lineTo(ex, ey)
        else:
            dx = ex - sx
            path.cubicTo(sx + dx * 0.55, sy, ex - dx * 0.45, ey, ex, ey)
    elif kind == "v":
        sx = p.x + p.w / 2
        sy = j.y() if j is not None else p.y + p.h
        ex, ey = c.x + c.w / 2, c.y
        my = sy + (ey - sy) / 2
        path.moveTo(sx, sy)
        if style == "straight" or abs(ex - sx) < 1:
            path.lineTo(ex, ey)
        elif style == "angled":
            path.lineTo(sx, my)
            path.lineTo(ex, my)
            path.lineTo(ex, ey)
        else:
            r = min(8.0, abs(ex - sx) / 2, (ey - sy) / 4)
            d = 1 if ex > sx else -1
            path.lineTo(sx, my - r)
            path.quadTo(sx, my, sx + d * r, my)
            path.lineTo(ex - d * r, my)
            path.quadTo(ex, my, ex, my + r)
            path.lineTo(ex, ey)
    elif kind == "list":
        sx = p.x + min(14.0, p.w / 2)
        sy = p.y + p.h
        ey = c.y + c.anchor_y
        ex = c.x
        path.moveTo(sx, sy)
        if style == "curved":
            r = min(7.0, max(1.0, (ey - sy) / 2))
            path.lineTo(sx, ey - r)
            path.quadTo(sx, ey, sx + r, ey)
        else:
            path.lineTo(sx, ey)
        path.lineTo(ex, ey)
    elif kind == "callout":
        a = edge_point(p.rect, c.rect.center())
        b = edge_point(c.rect, p.rect.center())
        path.moveTo(a)
        path.lineTo(b)
    return path


def plus_actions(n: Node, mode: str, balanced: bool) -> dict:
    """Which hover '+' buttons a topic shows, and what each one adds.

    The new topic lands on the side of the button: toward the subtopics it is a
    new subtopic, toward the parent a new parent, and across a new sibling."""
    if n.depth == 0:   # central topic (or the root of a single shown branch)
        if mode == "org":
            return {"bottom": "child", "left": "child_first", "right": "child"}
        if mode == "tree":
            return {"right": "child", "bottom": "child_first"}
        if balanced:
            return {"top": "main_top", "right": "main_right", "bottom": "main_bottom", "left": "main_left"}
        return {"top": "child_first", "right": "child", "bottom": "child"}
    if n.link == "v":  # org chart: siblings sit side by side, subtopics below
        return {"top": "parent", "right": "after", "bottom": "child", "left": "before"}
    child = "left" if n.child_dir == "left" else "right"
    parent = "right" if child == "left" else "left"
    return {"top": "before", child: "child", "bottom": "after", parent: "parent"}


# ============================================================================ topic
class TopicItem(QGraphicsItem):
    def __init__(self, node: Node, scene, actions: dict | None = None):
        super().__init__()
        self.node = node
        self.oid = node.oid
        self.map_scene = scene
        self.selected = False
        self.current = False
        self.hit = False
        self.drop_zone: str | None = None
        self.hover = False
        self.plus_hot: str | None = None      # side of the + button under the pointer
        self.toggle_hot = False
        self.plus_map: dict = dict(actions or {})
        self.setPos(node.x, node.y)
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        tip = []
        t = node.topic
        if t.hyperlink:
            tip.append(f"Link: {t.hyperlink}")
        if t.has_notes:
            note = t.notes_plain
            tip.append(note[:400] + ("…" if len(note) > 400 else ""))
        if t.attachments:
            tip.append("Attachments: " + ", ".join(n for n, _ in t.attachments))
        self._base_tip = "\n\n".join(tip)
        if self._base_tip:
            self.setToolTip(self._base_tip)
        self._compute_geometry()

    # ------------------------------------------------------------ geometry
    def _compute_geometry(self) -> None:
        n = self.node
        body = QRectF(0, 0, n.w, n.h)
        j = junction(n)
        if j is None:
            self._toggle = None
        else:
            c = QPointF(j.x() - n.x, j.y() - n.y)
            self._toggle = QRectF(c.x() - TOGGLE_R, c.y() - TOGGLE_R, 2 * TOGGLE_R, 2 * TOGGLE_R)
        self._plus = {side: self._place_plus(side) for side in SIDES if side in self.plus_map}
        self._zones = {side: self._zone(side) for side in self._plus}

        base = QPainterPath()
        base.addRect(body)
        if self._toggle is not None:
            ring = QPainterPath()
            ring.addEllipse(self._toggle.adjusted(-1, -1, 1, 1))
            base = base.united(ring)
        self._shape = base
        hover = QPainterPath(base)
        for zone in self._zones.values():
            z = QPainterPath()
            z.addRect(zone)
            hover = hover.united(z)
        self._hover_shape = hover

        bounds = body.adjusted(-10, -10, 10, 10)
        if self._toggle is not None:
            bounds = bounds.united(self._toggle.adjusted(-3, -3, 3, 3))
        for zone in self._zones.values():
            bounds = bounds.united(zone.adjusted(-3, -3, 3, 3))
        self._bounds = bounds

    def _place_plus(self, side: str) -> QRectF:
        n, R = self.node, PLUS_R
        inset = R - 3.0            # top/bottom buttons straddle the edge slightly
        if side == "right":
            c = QPointF(n.w + PLUS_GAP + R, n.h / 2)
        elif side == "left":
            c = QPointF(-PLUS_GAP - R, n.h / 2)
        elif side == "top":
            c = QPointF(n.w / 2, -inset)
        else:
            c = QPointF(n.w / 2, n.h + inset)
        tr = self._toggle
        r = QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R)
        if tr is not None and r.intersects(tr.adjusted(-PLUS_GAP, -PLUS_GAP, PLUS_GAP, PLUS_GAP)):
            if side == "right":      # past the collapse button, on the branch line
                c = QPointF(tr.right() + PLUS_GAP + R, tr.center().y())
            elif side == "left":
                c = QPointF(tr.left() - PLUS_GAP - R, tr.center().y())
            elif abs(tr.center().x() - c.x()) < 1:      # straight past the collapse button
                c.setY(tr.bottom() + PLUS_GAP + R if side == "bottom" else tr.top() - PLUS_GAP - R)
            else:                                        # step sideways, clear of it
                c.setX(tr.right() + PLUS_GAP + R)
            r = QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R)
        return r

    def _zone(self, side: str) -> QRectF:
        """The button plus the gap leading to it, so hover is kept on the way."""
        pr = self._plus[side]
        w, h = self.node.w, self.node.h
        if side == "right":
            bridge = QRectF(w, pr.top(), max(0.0, pr.left() - w), pr.height())
        elif side == "left":
            bridge = QRectF(pr.right(), pr.top(), max(0.0, -pr.right()), pr.height())
        elif side == "top":
            bridge = QRectF(pr.left(), pr.bottom(), pr.width(), max(0.0, -pr.bottom()))
        else:
            bridge = QRectF(pr.left(), h, pr.width(), max(0.0, pr.top() - h))
        return bridge.united(pr).adjusted(-2, -2, 2, 2)

    def boundingRect(self) -> QRectF:
        return self._bounds

    def shape(self) -> QPainterPath:
        return self._hover_shape if self.plus_visible() else self._shape

    def toggle_rect(self) -> QRectF | None:
        return self._toggle

    def plus_rect(self, side: str | None = None) -> QRectF | None:
        """Local rect of a '+' button (default: the one that adds a subtopic)."""
        if side is None:
            side = next((s for s, a in self.plus_map.items() if a in ("child", "main_right")), None)
        return self._plus.get(side) if side else None

    def plus_sides(self) -> list:
        return list(self._plus)

    def plus_visible(self) -> bool:
        scene = self.map_scene
        ed = scene.editor
        return (self.hover and bool(self._plus) and not scene.export_mode
                and not getattr(ed, "_drag", None) and not getattr(ed, "pending_relationship", None))

    def part_at(self, local: QPointF):
        """Return ('plus'|'toggle'|'indicator'|'icon'|'topic', detail) for a local point."""
        if self.plus_visible():
            for side, r in self._plus.items():
                if r.adjusted(-2, -2, 2, 2).contains(local):
                    return "plus", side
        tr = self._toggle
        if tr is not None and tr.adjusted(-3, -3, 3, 3).contains(local):
            return "toggle", None
        for r, kind in self.node.indicators:
            if r.adjusted(-2, -2, 2, 2).contains(local):
                return "indicator", kind
        for r, kind, value in self.node.icons:
            if r.contains(local):
                return "icon", (kind, value)
        return "topic", None

    def hoverEnterEvent(self, event):
        self.hover = True
        self.setZValue(3)      # keep the + buttons above neighbouring topics
        self.update()

    def hoverMoveEvent(self, event):
        part, detail = self.part_at(event.pos())
        hot = detail if part == "plus" else None
        thot = part == "toggle"
        if hot != self.plus_hot or thot != self.toggle_hot:
            self.plus_hot, self.toggle_hot = hot, thot
            if hot:
                self.setToolTip(PLUS_TIPS.get(self.plus_map.get(hot), "Add a topic"))
            elif thot:
                self.setToolTip("Expand" if self.node.hidden else "Collapse")
            else:
                self.setToolTip(self._base_tip)
            self.update()
        if part in ("plus", "toggle"):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def hoverLeaveEvent(self, event):
        self.hover = False
        self.plus_hot = None
        self.toggle_hot = False
        self.setToolTip(self._base_tip)
        self.setZValue(2)
        self.unsetCursor()
        self.update()

    # ------------------------------------------------------------ painting
    def paint(self, p: QPainter, option, widget=None) -> None:
        n, st = self.node, self.node.style
        export = self.map_scene.export_mode
        theme = self.map_scene.theme
        r = QRectF(0, 0, n.w, n.h)
        p.setRenderHint(QPainter.Antialiasing)

        if self.hit and not export:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 196, 0, 110))
            p.drawRoundedRect(r.adjusted(-5, -5, 5, 5), 8, 8)

        # stub of the branch line from the topic to the junction (collapse button)
        tr = self._toggle
        if tr is not None:
            jc = tr.center()
            if n.child_dir == "right":
                a = QPointF(n.w, jc.y())
            elif n.child_dir == "left":
                a = QPointF(0, jc.y())
            else:
                a = QPointF(jc.x(), n.h)
            pen = QPen(st.branch, 1.5)
            pen.setCapStyle(Qt.FlatCap)
            p.setPen(pen)
            p.drawLine(a, jc)

        line_w = 2.6 if n.depth == 1 else 1.5
        if st.shape == "Line":
            if st.fill is not None:
                p.setPen(Qt.NoPen)
                p.setBrush(st.fill)
                p.drawRoundedRect(r, 3, 3)
            pen = QPen(st.branch if n.link != "floating" else st.border, line_w)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(0, n.h), QPointF(n.w, n.h))
        elif st.shape == "None":
            if st.fill is not None:
                p.setPen(Qt.NoPen)
                p.setBrush(st.fill)
                p.drawRoundedRect(r, 3, 3)
        else:
            path = shape_path(st.shape, r)
            if n.depth <= 1 and not export:
                shadow = QPainterPath(path)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 22))
                p.drawPath(shadow.translated(0, 2))
            p.setBrush(st.fill if st.fill is not None else Qt.NoBrush)
            if st.border is not None:
                p.setPen(QPen(st.border, 2.0 if n.depth == 0 else 1.4))
            else:
                p.setPen(Qt.NoPen)
            p.drawPath(path)

        if not export:
            sel = QColor(theme.selection)
            if self.drop_zone == "child":
                p.setPen(QPen(sel, 3))
                p.setBrush(QColor(sel.red(), sel.green(), sel.blue(), 40))
                p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 7, 7)
            elif self.selected:
                p.setPen(QPen(sel, 2.4 if self.current else 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 7, 7)
            elif self.hover:
                hov = QColor(sel)
                hov.setAlpha(90)
                p.setPen(QPen(hov, 1.2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 7, 7)
            if self.drop_zone in ("before", "after"):
                p.setPen(QPen(sel, 3, Qt.SolidLine, Qt.RoundCap))
                horizontal_row = n.link == "v"
                if horizontal_row:
                    x = -8 if self.drop_zone == "before" else n.w + 8
                    p.drawLine(QPointF(x, -2), QPointF(x, n.h + 2))
                else:
                    y = -7 if self.drop_zone == "before" else n.h + 7
                    p.drawLine(QPointF(-4, y), QPointF(n.w + 4, y))

        if n.pixmap is not None and n.image_rect is not None:
            framed = n.image_only and st.shape == "None"
            if framed and not export:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 30))
                p.drawRect(n.image_rect.translated(1.5, 2.5))
            p.drawPixmap(n.image_rect, n.pixmap, QRectF(n.pixmap.rect()))
            if framed:   # the picture is the topic: a thin frame instead of a box
                p.setPen(QPen(QColor(0, 0, 0, 60), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(n.image_rect.adjusted(-0.5, -0.5, 0.5, 0.5))

        for ir, kind, value in n.icons:
            if kind == "priority":
                icons.paint_priority(p, ir, value)
            elif kind == "progress":
                icons.paint_progress(p, ir, value)
            else:
                icons.paint_icon(p, ir, value)

        p.setFont(device_font(st.font, p))
        p.setPen(st.text_color)
        if n.text.strip():
            text_box = n.text_rect
            if export:   # glyph widths differ a little on other devices: keep the screen's line breaks
                pad = 2.0 + text_box.width() * 0.04
                text_box = text_box.adjusted(-pad, 0, pad, 0)
            p.drawText(text_box, TEXT_FLAGS | Qt.TextDontClip, n.text)

        muted = QColor(theme.muted_text) if st.fill is None or st.fill.lightness() > 110 else QColor("#e5e7eb")
        for ir, kind in n.indicators:
            icons.paint_indicator(p, ir, kind, muted)

        if n.labels:
            p.setFont(device_font(n.small_font, p))
            for lr, text in n.labels:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(st.branch.red(), st.branch.green(), st.branch.blue(), 38))
                p.drawRoundedRect(lr, lr.height() / 2, lr.height() / 2)
                p.setPen(st.text_color)
                p.drawText(lr, Qt.AlignCenter | Qt.TextDontClip, text)

        if n.task_rect is not None:
            p.setFont(device_font(n.small_font, p))
            p.setPen(muted)
            p.drawText(n.task_rect, Qt.AlignCenter | Qt.TextDontClip, n.task_text)

        # collapse / expand button on the branch junction: always shown on screen;
        # exports only mark collapsed branches
        if tr is not None and (not export or n.hidden):
            bg = QColor(theme.background)
            if self.toggle_hot and not export:
                fill = QColor(st.branch)
                fill.setAlpha(60)
                p.setPen(Qt.NoPen)
                p.setBrush(bg)
                p.drawEllipse(tr)
                p.setBrush(fill)
            else:
                p.setBrush(bg)
            p.setPen(QPen(st.branch, 1.3))
            p.drawEllipse(tr)
            p.setPen(QPen(st.branch, 1.5, Qt.SolidLine, Qt.RoundCap))
            c = tr.center()
            if n.hidden and not export:
                f = QFont(st.font)
                f.setPixelSize(9)
                f.setBold(True)
                f.setItalic(False)
                f.setUnderline(False)
                f.setStrikeOut(False)
                p.setFont(f)
                label = str(n.hidden) if n.hidden < 100 else "+"
                p.drawText(tr, Qt.AlignCenter, label)
            elif n.hidden:
                p.drawLine(QPointF(c.x() - 3, c.y()), QPointF(c.x() + 3, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 3), QPointF(c.x(), c.y() + 3))
            else:
                p.drawLine(QPointF(c.x() - 3.2, c.y()), QPointF(c.x() + 3.2, c.y()))

        if self.plus_visible():
            for side, pr in self._plus.items():
                accent = QColor(theme.selection)
                if self.plus_hot == side:
                    accent = accent.darker(118)
                    pr = pr.adjusted(-1.5, -1.5, 1.5, 1.5)
                p.setPen(QPen(QColor(theme.background), 1.5))
                p.setBrush(accent)
                p.drawEllipse(pr)
                p.setPen(QPen(QColor("white"), 1.8, Qt.SolidLine, Qt.RoundCap))
                c, s = pr.center(), pr.width() * 0.26
                p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - s), QPointF(c.x(), c.y() + s))


# ============================================================================ relationship
def _arrow_head(tip: QPointF, ang: float, size: float = 9.0) -> QPolygonF:
    return QPolygonF([
        tip,
        QPointF(tip.x() - size * math.cos(ang - 0.42), tip.y() - size * math.sin(ang - 0.42)),
        QPointF(tip.x() - size * math.cos(ang + 0.42), tip.y() - size * math.sin(ang + 0.42)),
    ])


def relationship_pen(color: QColor, width: float = 1.8) -> QPen:
    pen = QPen(color, width, Qt.DashLine, Qt.FlatCap)
    pen.setDashPattern([4, 2.5])
    return pen


REL_HANDLE = 5.0    # half-size of the diamond handles on a selected relationship
LABEL_MAX_W = 180.0  # a relationship label wraps beyond this width
LABEL_PAD = QPointF(6.0, 2.5)


def _dist(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def auto_controls(src: QRectF, dst: QRectF, style: str) -> tuple[QPointF, QPointF]:
    """Control points of a relationship nobody has reshaped: a gentle arc when
    curved, one right-angled step when angled, the other topic when straight."""
    a, b = src.center(), dst.center()
    dx, dy = b.x() - a.x(), b.y() - a.y()
    if style == "straight":
        return QPointF(b), QPointF(a)
    if style == "angled":
        if dx >= 0:
            gap_h, mx = dst.left() - src.right(), (src.right() + dst.left()) / 2
        else:
            gap_h, mx = src.left() - dst.right(), (dst.right() + src.left()) / 2
        if dy >= 0:
            gap_v, my = dst.top() - src.bottom(), (src.bottom() + dst.top()) / 2
        else:
            gap_v, my = src.top() - dst.bottom(), (dst.bottom() + src.top()) / 2
        if gap_h >= gap_v:
            return QPointF(mx, a.y()), QPointF(mx, b.y())
        return QPointF(a.x(), my), QPointF(b.x(), my)
    length = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    bulge = min(90.0, length * 0.28)
    return (QPointF(a.x() + dx * 0.3 + nx * bulge, a.y() + dy * 0.3 + ny * bulge),
            QPointF(a.x() + dx * 0.7 + nx * bulge, a.y() + dy * 0.7 + ny * bulge))


def _ortho_end(rect: QRectF, c: QPointF, fallback: QPointF):
    """For an angled line: where it leaves ``rect`` heading for control point ``c``,
    its first corner, and whether that first stretch is horizontal."""
    if rect.contains(c):
        c = fallback
        if rect.contains(c):
            p = edge_point(rect, c)
            return p, QPointF(p), True
    dx = c.x() - min(max(c.x(), rect.left()), rect.right())
    dy = c.y() - min(max(c.y(), rect.top()), rect.bottom())
    if abs(dx) >= abs(dy):
        inset = min(6.0, rect.height() / 2)
        y = min(max(c.y(), rect.top() + inset), rect.bottom() - inset)
        p = QPointF(rect.right() if dx > 0 else rect.left(), y)
        return p, QPointF(c.x(), y), True
    inset = min(6.0, rect.width() / 2)
    x = min(max(c.x(), rect.left() + inset), rect.right() - inset)
    p = QPointF(x, rect.bottom() if dy > 0 else rect.top())
    return p, QPointF(x, c.y()), False


def _simplify(points: list) -> list:
    """Drop repeated points and corners that lie on a straight run."""
    out: list = []
    for q in points:
        if out and _dist(out[-1], q) < 0.5:
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            same_x = abs(a.x() - b.x()) < 0.01 and abs(b.x() - q.x()) < 0.01
            same_y = abs(a.y() - b.y()) < 0.01 and abs(b.y() - q.y()) < 0.01
            if (same_x and (a.y() - b.y()) * (b.y() - q.y()) >= 0) or \
               (same_y and (a.x() - b.x()) * (b.x() - q.x()) >= 0):
                out[-1] = q
                continue
        out.append(q)
    return out


def _border_point(rect: QRectF, q: QPointF) -> QPointF:
    """The point of the rectangle's outline nearest to ``q``."""
    x = min(max(q.x(), rect.left()), rect.right())
    y = min(max(q.y(), rect.top()), rect.bottom())
    if x == q.x() and y == q.y():          # inside: push out through the nearest side
        d = {"l": q.x() - rect.left(), "r": rect.right() - q.x(),
             "t": q.y() - rect.top(), "b": rect.bottom() - q.y()}
        side = min(d, key=d.get)
        if side == "l":
            x = rect.left()
        elif side == "r":
            x = rect.right()
        elif side == "t":
            y = rect.top()
        else:
            y = rect.bottom()
    return QPointF(x, y)


def _side_normal(rect: QRectF, p: QPointF) -> QPointF:
    """Outward direction of the side of ``rect`` that point ``p`` (on its outline) lies on."""
    d = {(-1, 0): abs(p.x() - rect.left()), (1, 0): abs(p.x() - rect.right()),
         (0, -1): abs(p.y() - rect.top()), (0, 1): abs(p.y() - rect.bottom())}
    n = min(d, key=d.get)
    return QPointF(*n)


def _pinned_corner(rect: QRectF, p: QPointF, c: QPointF):
    """For an angled line whose end is pinned at ``p``: its first corner (at least
    a short stub away from the topic) and whether the first stretch is horizontal."""
    n = _side_normal(rect, p)
    if n.x():
        x = max(c.x(), p.x() + 10) if n.x() > 0 else min(c.x(), p.x() - 10)
        return QPointF(x, p.y()), True
    y = max(c.y(), p.y() + 10) if n.y() > 0 else min(c.y(), p.y() - 10)
    return QPointF(p.x(), y), False


class RelationshipItem(QGraphicsPathItem):
    """Dashed arrow between two topics, drawn in the map's line style.

    MindManager stores a relationship's shape per end: a control point and an
    optional pinned end point, both as offsets from that end's topic. When the
    relationship is selected, round handles sit where it meets each topic (drag
    one around the topic's outline to move the end) and diamond handles shape it
    (a curve's control points, an angled line's corners). Dragging the line
    itself bends it. A label sits on the middle of the line."""

    def __init__(self, rel_oid: str, src: QRectF, dst: QRectF, color: QColor, selected: bool,
                 style: str = "curved", controls=(None, None), ends=(None, None), label: str = "",
                 font: QFont | None = None, text_color: QColor | None = None,
                 background: QColor | None = None):
        super().__init__()
        self.rel_oid = rel_oid
        self.color = color
        self.src, self.dst = QRectF(src), QRectF(dst)
        self.style = style if style in ("curved", "angled", "straight") else "curved"
        self.selected = False
        self._ctrl = [controls[0], controls[1]]     # stored offsets, None = automatic
        self._end = [ends[0], ends[1]]
        self.label = label or ""
        self.label_font = QFont(font) if font is not None else QFont()
        self.label_color = QColor(text_color) if text_color is not None else QColor("#22272e")
        self.label_bg = QColor(background) if background is not None else QColor("white")
        self.label_rect = QRectF()
        self.handles: list = []      # (kind 'end' | 'ctrl', end index, scene point)
        self.guides: list = []
        self._bounds = QRectF()
        self.setZValue(4)
        self._update()
        self.set_selected(selected)

    # ------------------------------------------------------------ geometry
    def _rects(self):
        return self.src.adjusted(-3, -3, 3, 3), self.dst.adjusted(-4, -4, 4, 4)

    def _update(self) -> None:
        self.prepareGeometryChange()
        s_rect, d_rect = self._rects()
        sc, dc = self.src.center(), self.dst.center()
        pin0 = _border_point(s_rect, sc + QPointF(*self._end[0])) if self._end[0] else None
        pin1 = _border_point(d_rect, dc + QPointF(*self._end[1])) if self._end[1] else None
        reach = max(40.0, min(160.0, _dist(pin0 or sc, pin1 or dc) * 0.35))
        if self.style == "angled":
            reach = 22.0         # a short square stub; the corners do the rest
        auto = auto_controls(self.src, self.dst, self.style)

        def control(i, center, pin, rect):
            if self._ctrl[i] is not None:
                return center + QPointF(*self._ctrl[i])
            if pin is not None:          # leave a pinned end square to its side
                return pin + _side_normal(rect, pin) * reach
            return auto[i]

        c0, c1 = control(0, sc, pin0, s_rect), control(1, dc, pin1, d_rect)
        self.c0, self.c1 = c0, c1
        ctrl_handles, self.guides = [], []
        if self.style == "angled":
            # right angles only: leave each topic square to its side, turn at the
            # corners (the diamond handles) and meet in between
            if pin0 is not None:
                p0 = pin0
                a, h0 = _pinned_corner(s_rect, p0, c0)
            else:
                p0, a, h0 = _ortho_end(s_rect, c0, dc)
            if pin1 is not None:
                p1 = pin1
                b, h1 = _pinned_corner(d_rect, p1, c1)
            else:
                p1, b, h1 = _ortho_end(d_rect, c1, sc)
            pts = [p0, a]
            if h0 and h1:
                ym = (a.y() + b.y()) / 2
                pts += [QPointF(a.x(), ym), QPointF(b.x(), ym)]
            elif not h0 and not h1:
                xm = (a.x() + b.x()) / 2
                pts += [QPointF(xm, a.y()), QPointF(xm, b.y())]
            elif h0:
                pts.append(QPointF(a.x(), b.y()))
            else:
                pts.append(QPointF(b.x(), a.y()))
            pts = _simplify(pts + [b, p1])
            path = QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            before = pts[-2] if len(pts) > 1 else p0
            ctrl_handles = [a, b]
        elif self.style == "curved":
            p0 = pin0 or edge_point(s_rect, c0 if _dist(c0, sc) > 1 else dc)
            p1 = pin1 or edge_point(d_rect, c1 if _dist(c1, dc) > 1 else sc)
            path = QPainterPath(p0)
            path.cubicTo(c0, c1, p1)
            before = c1 if _dist(c1, p1) > 2 else (c0 if _dist(c0, p1) > 2 else p0)
            ctrl_handles, self.guides = [c0, c1], [(p0, c0), (p1, c1)]
        else:
            # straight: unpinned ends face the other topic (or its pinned end)
            p0, p1 = pin0, pin1
            if p0 is None and p1 is None:
                p0, p1 = edge_point(s_rect, dc), edge_point(d_rect, sc)
            elif p0 is None:
                p0 = edge_point(s_rect, p1 if not s_rect.contains(p1) else dc)
            elif p1 is None:
                p1 = edge_point(d_rect, p0 if not d_rect.contains(p0) else sc)
            path = QPainterPath(p0)
            path.lineTo(p1)
            before = p0
        self.p0, self.p1 = p0, p1
        self.handles = [("end", 0, p0), ("end", 1, p1)] + \
                       [("ctrl", i, q) for i, q in enumerate(ctrl_handles)]
        self.setPath(path)
        self.arrow = _arrow_head(p1, math.atan2(p1.y() - before.y(), p1.x() - before.x()))
        self.label_rect = self.label_box()
        r = path.boundingRect()
        for _k, _i, h in self.handles:
            r = r.united(QRectF(h.x() - 8, h.y() - 8, 16, 16))
        if self.label:
            r = r.united(self.label_rect)
        self._bounds = r.adjusted(-12, -12, 12, 12)
        self.update()

    def label_box(self, text: str | None = None) -> QRectF:
        """Scene rect of the label (``text``, default the current one), centred on the
        middle of the line; a placeholder size when there is no text."""
        text = self.label if text is None else text
        mid = self.path().pointAtPercent(0.5)
        fm = QFontMetricsF(self.label_font)
        if text:
            br = fm.boundingRect(QRectF(0, 0, LABEL_MAX_W, 1e5), TEXT_FLAGS, text)
            w, h = br.width(), br.height()
        else:
            w, h = 60.0, fm.height()
        w, h = w + 2 * LABEL_PAD.x(), h + 2 * LABEL_PAD.y()
        return QRectF(mid.x() - w / 2, mid.y() - h / 2, w, h)

    def set_controls(self, c0: QPointF, c1: QPointF) -> None:
        """Fix both control points at these scene positions."""
        self._ctrl = [(c0.x() - self.src.center().x(), c0.y() - self.src.center().y()),
                      (c1.x() - self.dst.center().x(), c1.y() - self.dst.center().y())]
        self._update()

    def control_offsets(self) -> tuple:
        """Stored control points (offsets from each topic's centre; None = automatic)."""
        return tuple(self._ctrl)

    def end_offsets(self) -> tuple:
        """Pinned end points (offsets from each topic's centre; None = automatic)."""
        return tuple(self._end)

    def handle_pos(self, kind: str, index: int) -> QPointF | None:
        return next((QPointF(h) for k, i, h in self.handles if k == kind and i == index), None)

    def handle_at(self, pos: QPointF, tolerance: float):
        """(kind, index) of the handle under ``pos``, if the relationship is selected."""
        if not self.selected:
            return None
        best = None
        for kind, i, h in self.handles:
            d = _dist(h, pos)
            if d <= tolerance and (best is None or d < best[0]):
                best = (d, kind, i)
        return best[1:] if best else None

    def drag_handle(self, kind: str, index: int, pos: QPointF, snap: float = 0.0) -> None:
        if kind == "end":
            # move where the line meets the topic: anywhere on its outline,
            # snapping to the middle of a side
            rect = self._rects()[index]
            q = _border_point(rect, pos)
            if snap > 0:
                mids = [QPointF(rect.center().x(), rect.top()), QPointF(rect.center().x(), rect.bottom()),
                        QPointF(rect.left(), rect.center().y()), QPointF(rect.right(), rect.center().y())]
                q = next((m for m in mids if _dist(m, q) < snap * 2), q)
            c = (self.src if index == 0 else self.dst).center()
            self._end[index] = (q.x() - c.x(), q.y() - c.y())
            self._update()
            return
        new = QPointF(pos)
        if self.style == "angled" and snap > 0:
            # line the corner up with its end and the other corner: right angles come easily
            own = self.p0 if index == 0 else self.p1
            other = self.handle_pos("ctrl", 1 - index)
            for q in (own, other):
                if q is None:
                    continue
                if abs(new.x() - q.x()) < snap:
                    new.setX(q.x())
                if abs(new.y() - q.y()) < snap:
                    new.setY(q.y())
        if index == 0:
            self.set_controls(new, self.c1)
        else:
            self.set_controls(self.c0, new)

    def bend(self, start0: QPointF, start1: QPointF, delta: QPointF) -> None:
        """Move the middle of the line by ``delta`` (both control points together)."""
        if self.style == "straight":
            return
        k = 4.0 / 3.0 if self.style == "curved" else 1.0   # a cubic's midpoint moves 3/4 as far
        self.set_controls(start0 + delta * k, start1 + delta * k)

    def set_selected(self, selected: bool) -> None:
        self.prepareGeometryChange()
        self.selected = selected
        self.setZValue(50 if selected else 4)      # handles on the topic outline stay on top
        if selected:
            self.setCursor(Qt.SizeAllCursor)
        else:
            self.unsetCursor()
        self.update()

    # ------------------------------------------------------------ QGraphicsItem
    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(12)
        path = stroker.createStroke(self.path())
        if self.label:
            path.addRect(self.label_rect)
        if self.selected:
            for _k, _i, h in self.handles:
                path.addEllipse(h, REL_HANDLE + 3, REL_HANDLE + 3)
        return path

    def boundingRect(self) -> QRectF:
        return self._bounds

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        export = self.scene().export_mode if self.scene() is not None else False
        editing = self.selected and not export
        join = Qt.MiterJoin if self.style == "angled" else Qt.RoundJoin
        if editing:
            hl = QColor(self.color)
            hl.setAlpha(70)
            p.setPen(QPen(hl, 7, Qt.SolidLine, Qt.RoundCap, join))
            p.drawPath(self.path())
        pen = relationship_pen(self.color, 2.0 if self.selected else 1.8)
        pen.setJoinStyle(join)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path())
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawPolygon(self.arrow)
        if self.label:
            # on a patch of the canvas colour, so the dashes do not run through the text
            box = self.label_rect
            edge = QColor(self.color)
            edge.setAlpha(150 if editing else 90)
            p.setPen(QPen(edge, 1.0))
            p.setBrush(self.label_bg)
            p.drawRoundedRect(box, min(8.0, box.height() / 2), min(8.0, box.height() / 2))
            p.setFont(device_font(self.label_font, p))
            p.setPen(self.label_color)
            p.drawText(box.adjusted(LABEL_PAD.x(), LABEL_PAD.y(), -LABEL_PAD.x(), -LABEL_PAD.y()),
                       TEXT_FLAGS | Qt.TextDontClip, self.label)
        if not editing:
            return
        guide = QColor(self.color)
        guide.setAlpha(150)
        p.setPen(QPen(guide, 1.0, Qt.DotLine))
        for a, b in self.guides:
            p.drawLine(a, b)
        s = REL_HANDLE
        for kind, _i, h in self.handles:
            if kind == "end":          # round: where the line meets the topic
                p.setPen(QPen(QColor("white"), 1.4))
                p.setBrush(self.color)
                p.drawEllipse(h, s - 0.5, s - 0.5)
            else:                      # diamond: shapes the line
                p.setPen(QPen(self.color, 1.4))
                p.setBrush(QColor("white"))
                p.drawPolygon(QPolygonF([QPointF(h.x(), h.y() - s), QPointF(h.x() + s, h.y()),
                                         QPointF(h.x(), h.y() + s), QPointF(h.x() - s, h.y())]))


class RelationshipPreview(QGraphicsPathItem):
    """Dashed line that follows the pointer while a relationship is being drawn."""

    def __init__(self, color: QColor):
        super().__init__()
        self.color = color
        self.arrow = QPolygonF()
        self.setZValue(70)
        self.setPen(relationship_pen(color))

    def update_line(self, src: QRectF, target: QPointF, dst: QRectF | None = None) -> None:
        if dst is not None:
            target = edge_point(dst.adjusted(-4, -4, 4, 4), src.center())
        start = edge_point(src.adjusted(-3, -3, 3, 3), target)
        path = QPainterPath(start)
        path.lineTo(target)
        self.setPath(path)
        self.arrow = _arrow_head(target, math.atan2(target.y() - start.y(), target.x() - start.x()))
        self.update()

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-12, -12, 12, 12)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(self.pen())
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path())
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawPolygon(self.arrow)


# ============================================================================ inline editor
class InlineEditor(QGraphicsTextItem):
    committed = Signal(str, str)   # oid, text
    cancelled = Signal(str)

    def __init__(self, oid: str, text: str, font: QFont, color: QColor, rect: QRectF, select_all: bool):
        super().__init__()
        self.oid = oid
        self._done = False
        self.setFont(font)
        self.setDefaultTextColor(color)
        self.setPlainText(text)
        self.document().setDocumentMargin(3)
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        width = max(rect.width() + 24, 150)
        self.setTextWidth(width)
        doc_opt = self.document().defaultTextOption()
        doc_opt.setAlignment(Qt.AlignHCenter)
        self.document().setDefaultTextOption(doc_opt)
        self.setPos(rect.center().x() - width / 2, rect.top() - 4)
        self.setZValue(100)
        cursor = self.textCursor()
        if select_all:
            cursor.select(QTextCursor.Document)
        else:
            cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#1a73e8"), 1.5))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(self.boundingRect(), 4, 4)
        opt = QStyleOptionGraphicsItem(option)
        opt.state = opt.state & ~QStyle.State_HasFocus & ~QStyle.State_Selected
        self.setDefaultTextColor(QColor("#111111"))
        super().paint(p, opt, widget)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            self.finish(True)
            return
        if event.key() == Qt.Key_Escape:
            self.finish(False)
            return
        if event.key() == Qt.Key_Tab:
            self.finish(True)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if event.reason() != Qt.PopupFocusReason:
            self.finish(True)

    def finish(self, ok: bool) -> None:
        if self._done:
            return
        self._done = True
        if ok:
            self.committed.emit(self.oid, self.toPlainText())
        else:
            self.cancelled.emit(self.oid)
