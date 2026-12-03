"""Graphics items used on the map canvas."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPainterPathStroker,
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

        p.setFont(st.font)
        p.setPen(st.text_color)
        if n.text.strip():
            p.drawText(n.text_rect, TEXT_FLAGS, n.text)

        muted = QColor(theme.muted_text) if st.fill is None or st.fill.lightness() > 110 else QColor("#e5e7eb")
        for ir, kind in n.indicators:
            icons.paint_indicator(p, ir, kind, muted)

        if n.labels:
            p.setFont(n.small_font)
            for lr, text in n.labels:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(st.branch.red(), st.branch.green(), st.branch.blue(), 38))
                p.drawRoundedRect(lr, lr.height() / 2, lr.height() / 2)
                p.setPen(st.text_color)
                p.drawText(lr, Qt.AlignCenter, text)

        if n.task_rect is not None:
            p.setFont(n.small_font)
            p.setPen(muted)
            p.drawText(n.task_rect, Qt.AlignCenter, n.task_text)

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


class RelationshipItem(QGraphicsPathItem):
    """Dashed curved arrow between two topics."""

    def __init__(self, rel_oid: str, src: QRectF, dst: QRectF, color: QColor, selected: bool):
        super().__init__()
        self.rel_oid = rel_oid
        self.selected = selected
        self.color = color
        self.setZValue(4)
        c1c, c2c = src.center(), dst.center()
        dx, dy = c2c.x() - c1c.x(), c2c.y() - c1c.y()
        length = max(1.0, math.hypot(dx, dy))
        nx, ny = -dy / length, dx / length
        bulge = min(90.0, length * 0.28)
        ctrl1 = QPointF(c1c.x() + dx * 0.3 + nx * bulge, c1c.y() + dy * 0.3 + ny * bulge)
        ctrl2 = QPointF(c1c.x() + dx * 0.7 + nx * bulge, c1c.y() + dy * 0.7 + ny * bulge)
        p1 = edge_point(src.adjusted(-3, -3, 3, 3), ctrl1)
        p2 = edge_point(dst.adjusted(-4, -4, 4, 4), ctrl2)
        path = QPainterPath(p1)
        path.cubicTo(ctrl1, ctrl2, p2)
        self.setPath(path)
        self.arrow = _arrow_head(p2, math.atan2(p2.y() - ctrl2.y(), p2.x() - ctrl2.x()))

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(12)
        return stroker.createStroke(self.path())

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-12, -12, 12, 12)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        export = self.scene().export_mode if self.scene() is not None else False
        if self.selected and not export:
            hl = QColor(self.color)
            hl.setAlpha(70)
            p.setPen(QPen(hl, 7, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(self.path())
        p.setPen(relationship_pen(self.color, 2.0 if self.selected else 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path())
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawPolygon(self.arrow)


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
