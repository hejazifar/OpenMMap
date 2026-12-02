"""Graphics items used on the map canvas."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPainterPath, QPainterPathStroker,
                           QPen, QPolygonF, QTextCursor)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsTextItem, QStyle,
                               QStyleOptionGraphicsItem)

from . import icons
from .layout import TEXT_FLAGS, Node

TOGGLE_R = 6.5
PLUS_R = 7.5
PLUS_GAP = 4.0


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


def connector_path(p: Node, c: Node, kind: str) -> QPainterPath:
    path = QPainterPath()
    if kind == "h":
        if c.side >= 0:
            sx, ex = p.x + p.w, c.x
        else:
            sx, ex = p.x, c.x + c.w
        sy = p.y + (p.h / 2 if p.depth == 0 else p.anchor_y)
        ey = c.y + c.anchor_y
        if p.depth == 0 and p.style.shape not in ("Line", "None"):
            sx += -8 if c.side >= 0 else 8     # start slightly inside the central topic
        dx = ex - sx
        path.moveTo(sx, sy)
        path.cubicTo(sx + dx * 0.55, sy, ex - dx * 0.45, ey, ex, ey)
    elif kind == "v":
        sx, sy = p.x + p.w / 2, p.y + p.h
        ex, ey = c.x + c.w / 2, c.y
        my = sy + (ey - sy) / 2
        path.moveTo(sx, sy)
        if abs(ex - sx) < 1:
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
        r = min(7.0, max(1.0, (ey - sy) / 2))
        path.moveTo(sx, sy)
        path.lineTo(sx, ey - r)
        path.quadTo(sx, ey, sx + r, ey)
        path.lineTo(ex, ey)
    elif kind == "callout":
        a = edge_point(p.rect, c.rect.center())
        b = edge_point(c.rect, p.rect.center())
        path.moveTo(a)
        path.lineTo(b)
    return path


# ============================================================================ topic
class TopicItem(QGraphicsItem):
    def __init__(self, node: Node, scene):
        super().__init__()
        self.node = node
        self.oid = node.oid
        self.map_scene = scene
        self.selected = False
        self.current = False
        self.hit = False
        self.drop_zone: str | None = None
        self.hover = False
        self.plus_hot = False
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
        if tip:
            self.setToolTip("\n\n".join(tip))

    # ------------------------------------------------------------ geometry
    def boundingRect(self) -> QRectF:
        return QRectF(-46, -12, self.node.w + 92, self.node.h + 56)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(QRectF(0, 0, self.node.w, self.node.h))
        tr = self.toggle_rect()
        if tr is not None:
            path.addEllipse(tr)
        if self.plus_visible():
            # include the button and the gap leading to it, so the hover is not
            # lost while the pointer travels from the topic to the button
            path.addRect(self._plus_zone())
        return path

    def toggle_rect(self) -> QRectF | None:
        n = self.node
        if n.depth == 0 or not n.has_children:
            return None
        d = n.child_dir
        if d == "right":
            c = QPointF(n.w + TOGGLE_R + 2, n.anchor_y)
        elif d == "left":
            c = QPointF(-TOGGLE_R - 2, n.anchor_y)
        elif d == "down":
            c = QPointF(n.w / 2, n.h + TOGGLE_R + 2)
        else:
            c = QPointF(min(14.0, n.w / 2), n.h + TOGGLE_R + 2)
        return QRectF(c.x() - TOGGLE_R, c.y() - TOGGLE_R, 2 * TOGGLE_R, 2 * TOGGLE_R)

    def plus_visible(self) -> bool:
        scene = self.map_scene
        return self.hover and not scene.export_mode and not getattr(scene.editor, "_drag", None)

    def plus_rect(self) -> QRectF:
        """Round 'add subtopic' button, placed on the side where children grow."""
        n = self.node
        tr = self.toggle_rect()
        d = n.child_dir
        if d == "right":
            c = QPointF((tr.right() if tr is not None else n.w) + PLUS_GAP + PLUS_R, n.anchor_y)
        elif d == "left":
            c = QPointF((tr.left() if tr is not None else 0) - PLUS_GAP - PLUS_R, n.anchor_y)
        elif d == "down":
            c = QPointF(n.w / 2, (tr.bottom() if tr is not None else n.h) + PLUS_GAP + PLUS_R)
        else:  # tree / list layouts: to the right of the topic
            c = QPointF(n.w + PLUS_GAP + PLUS_R, n.h / 2)
        return QRectF(c.x() - PLUS_R, c.y() - PLUS_R, 2 * PLUS_R, 2 * PLUS_R)

    def _plus_zone(self) -> QRectF:
        pr = self.plus_rect()
        body = QRectF(0, 0, self.node.w, self.node.h)
        if pr.left() >= body.right():
            bridge = QRectF(body.right(), pr.top(), pr.left() - body.right(), pr.height())
        elif pr.right() <= body.left():
            bridge = QRectF(pr.right(), pr.top(), body.left() - pr.right(), pr.height())
        else:
            bridge = QRectF(pr.left(), body.bottom(), pr.width(), max(0.0, pr.top() - body.bottom()))
        return bridge.united(pr).adjusted(-2, -2, 2, 2)

    def part_at(self, local: QPointF):
        """Return ('plus'|'toggle'|'indicator'|'icon'|'topic', detail) for a local point."""
        if self.plus_visible() and self.plus_rect().adjusted(-3, -3, 3, 3).contains(local):
            return "plus", None
        tr = self.toggle_rect()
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
        self.setZValue(3)      # keep the + button above neighbouring topics
        self.update()

    def hoverMoveEvent(self, event):
        part, _ = self.part_at(event.pos())
        hot = part == "plus"
        if hot != self.plus_hot:
            self.plus_hot = hot
            self.update()
        if part in ("plus", "toggle"):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def hoverLeaveEvent(self, event):
        self.hover = False
        self.plus_hot = False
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
            p.drawPixmap(n.image_rect, n.pixmap, QRectF(n.pixmap.rect()))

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

        tr = self.toggle_rect()
        if tr is not None and not export and (n.hidden or self.hover or self.selected):
            p.setPen(QPen(st.branch, 1.3))
            p.setBrush(QColor(theme.background))
            p.drawEllipse(tr)
            p.setPen(QPen(st.branch, 1.5))
            c = tr.center()
            if n.hidden:
                f = QFont(st.font)
                f.setPixelSize(9)
                f.setBold(True)
                f.setItalic(False)
                f.setUnderline(False)
                f.setStrikeOut(False)
                p.setFont(f)
                label = str(n.hidden) if n.hidden < 100 else "+"
                p.drawText(tr, Qt.AlignCenter, label)
            else:
                p.drawLine(QPointF(c.x() - 3.5, c.y()), QPointF(c.x() + 3.5, c.y()))
        elif tr is not None and n.hidden and export:
            p.setPen(QPen(st.branch, 1.3))
            p.setBrush(QColor(theme.background))
            p.drawEllipse(tr)
            c = tr.center()
            p.drawLine(QPointF(c.x() - 3, c.y()), QPointF(c.x() + 3, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - 3), QPointF(c.x(), c.y() + 3))

        if self.plus_visible():
            pr = self.plus_rect()
            accent = QColor(theme.selection)
            if self.plus_hot:
                accent = accent.darker(118)
                pr = pr.adjusted(-1.5, -1.5, 1.5, 1.5)
            p.setPen(QPen(QColor(theme.background), 1.5))
            p.setBrush(accent)
            p.drawEllipse(pr)
            p.setPen(QPen(QColor("white"), 1.9, Qt.SolidLine, Qt.RoundCap))
            c, s = pr.center(), pr.width() * 0.26
            p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - s), QPointF(c.x(), c.y() + s))


# ============================================================================ relationship
class RelationshipItem(QGraphicsPathItem):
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
        ang = math.atan2(p2.y() - ctrl2.y(), p2.x() - ctrl2.x())
        size = 9.0
        self.arrow = QPolygonF([
            p2,
            QPointF(p2.x() - size * math.cos(ang - 0.42), p2.y() - size * math.sin(ang - 0.42)),
            QPointF(p2.x() - size * math.cos(ang + 0.42), p2.y() - size * math.sin(ang + 0.42)),
        ])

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
        pen = QPen(self.color, 1.8, Qt.DashLine if not self.selected else Qt.SolidLine, Qt.RoundCap)
        pen.setDashPattern([6, 3])
        p.setPen(pen)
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
