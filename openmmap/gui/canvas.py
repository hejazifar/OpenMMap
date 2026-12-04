"""The map canvas: QGraphicsScene that renders a layout and the interactive view."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsPathItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView, QRubberBand)

from .items import (InlineEditor, RelationshipItem, RelationshipPreview, TopicItem, connector_path,
                    plus_actions)
from .layout import LayoutResult, subtree_rect
from .style import THEMES, DEFAULT_THEME


def boundary_groups(nodes) -> list:
    """Visible topics with a boundary, grouped by the boundary they are drawn in.

    A topic's own boundary encloses its branch. Siblings that share a boundary
    group id (several subtopics boxed together) form one boundary around all of
    them; members on the other side of the central topic get their own."""
    groups: dict = {}
    for n in nodes:
        t = n.topic
        if not t.has_boundary:
            continue
        gid = t.boundary_group
        if gid and n.parent is not None and n.depth > 0:
            key = ("group", n.parent.oid, n.side, gid)
        else:
            key = ("topic", n.oid)
        groups.setdefault(key, []).append(n)
    return list(groups.values())


class MapScene(QGraphicsScene):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.theme = THEMES[DEFAULT_THEME]
        self.export_mode = False
        self.topic_items: dict[str, TopicItem] = {}
        self.rel_items: dict[str, RelationshipItem] = {}
        self.inline: InlineEditor | None = None
        self._ghost: QGraphicsRectItem | None = None
        self._drop: TopicItem | None = None
        self._rel_preview: RelationshipPreview | None = None
        self._rect: QRectF | None = None

    # ------------------------------------------------------------ build
    def build(self, result: LayoutResult, theme, selection, current, hits, rel_sel, relationships,
              connector_style: str = "curved") -> None:
        if self.inline is not None:
            self.inline._done = True
            self.inline = None
        self._ghost = None
        self._drop = None
        self._rel_preview = None
        self.topic_items = {}
        self.rel_items = {}
        self.clear()
        self.theme = theme
        self.setBackgroundBrush(QColor(theme.background))

        for members in boundary_groups(result.nodes):
            r = QRectF()
            for n in members:
                r = r.united(subtree_rect(n))
            r = r.adjusted(-12, -10, 12, 10)
            path = QPainterPath()
            path.addRoundedRect(r, 14, 14)
            item = QGraphicsPathItem(path)
            col = QColor(members[0].style.branch)
            pen = QPen(col, 1.4, Qt.DashLine)
            item.setPen(pen)
            fill = QColor(col)
            fill.setAlpha(22)
            item.setBrush(fill)
            item.setZValue(-3)
            self.addItem(item)

        for parent, child, kind in result.connectors:
            item = QGraphicsPathItem(connector_path(parent, child, kind, connector_style))
            if kind == "callout":
                pen = QPen(child.style.border or child.style.branch, 1.2, Qt.DashLine)
            else:
                pen = QPen(child.style.branch, 2.6 if child.depth == 1 else 1.5)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.MiterJoin if connector_style == "angled" else Qt.RoundJoin)
            item.setPen(pen)
            item.setZValue(-1)
            self.addItem(item)

        sel = set(selection)
        balanced = result.mode == "map" and result.root.topic.is_central
        for n in result.nodes:
            item = TopicItem(n, self, plus_actions(n, result.mode, balanced))
            item.selected = n.oid in sel
            item.current = n.oid == current
            item.hit = n.oid in hits
            self.addItem(item)
            self.topic_items[n.oid] = item

        rel_color = QColor(theme.relationship)
        label_font = self.label_font()
        label_text = QColor(theme.sub.text)
        label_bg = QColor(theme.background)
        for rel in relationships:
            a, b = self.topic_items.get(rel.source), self.topic_items.get(rel.target)
            if a is None or b is None:
                continue
            item = RelationshipItem(rel.oid, a.node.rect, b.node.rect, rel_color, rel.oid == rel_sel,
                                    rel.line_shape or connector_style, (rel.control(0), rel.control(1)),
                                    (rel.end_point(0), rel.end_point(1)), rel.label,
                                    label_font, label_text, label_bg)
            self.addItem(item)
            self.rel_items[rel.oid] = item

        content = self.itemsBoundingRect().adjusted(-600, -400, 600, 400)
        self._rect = content if self._rect is None else self._rect.united(content)
        self.setSceneRect(self._rect)

    def label_font(self) -> QFont:
        """Font of relationship labels: the theme's, a little smaller than subtopics."""
        f = QFont(self.theme.font_family)
        f.setPointSizeF(max(7.5, self.theme.sub.font_size - 1.0))
        return f

    def reset_rect(self) -> None:
        self._rect = None

    def content_rect(self) -> QRectF:
        rect = QRectF()
        for it in self.items():
            if it is self._ghost or it is self._rel_preview or isinstance(it, InlineEditor):
                continue
            rect = rect.united(it.sceneBoundingRect())
        return rect

    # ------------------------------------------------------------ state updates
    def update_selection(self, selection, current, rel_sel) -> None:
        sel = set(selection)
        for oid, item in self.topic_items.items():
            s, c = oid in sel, oid == current
            if s != item.selected or c != item.current:
                item.selected, item.current = s, c
                item.update()
        for oid, item in self.rel_items.items():
            s = oid == rel_sel
            if s != item.selected:
                item.set_selected(s)

    def set_hits(self, hits) -> None:
        for oid, item in self.topic_items.items():
            h = oid in hits
            if h != item.hit:
                item.hit = h
                item.update()

    def set_export_mode(self, on: bool) -> None:
        self.export_mode = on
        if self._ghost is not None:
            self._ghost.setVisible(not on)
        self.update()

    # ------------------------------------------------------------ drag feedback
    def show_ghost(self, rect: QRectF) -> None:
        self.hide_ghost()
        self._ghost = QGraphicsRectItem(rect)
        col = QColor(self.theme.selection)
        self._ghost.setPen(QPen(col, 1.2, Qt.DashLine))
        fill = QColor(col)
        fill.setAlpha(40)
        self._ghost.setBrush(fill)
        self._ghost.setZValue(60)
        self.addItem(self._ghost)

    def move_ghost(self, offset: QPointF) -> None:
        if self._ghost is not None:
            self._ghost.setPos(offset)

    def hide_ghost(self) -> None:
        if self._ghost is not None:
            self.removeItem(self._ghost)
            self._ghost = None

    # ------------------------------------------------------------ relationship preview
    def show_rel_preview(self, src_oid: str, pos: QPointF, target_oid: str | None = None) -> None:
        src = self.topic_items.get(src_oid)
        if src is None:
            self.hide_rel_preview()
            return
        if self._rel_preview is None:
            self._rel_preview = RelationshipPreview(QColor(self.theme.relationship))
            self.addItem(self._rel_preview)
        dst = self.topic_items.get(target_oid) if target_oid and target_oid != src_oid else None
        self._rel_preview.update_line(src.node.rect, pos, dst.node.rect if dst is not None else None)

    def hide_rel_preview(self) -> None:
        if self._rel_preview is not None:
            self.removeItem(self._rel_preview)
            self._rel_preview = None

    def set_drop(self, oid: str | None, zone: str | None) -> None:
        item = self.topic_items.get(oid) if oid else None
        if self._drop is not None and (self._drop is not item or self._drop.drop_zone != zone):
            self._drop.drop_zone = None
            self._drop.update()
            self._drop = None
        if item is not None:
            item.drop_zone = zone
            item.update()
            self._drop = item


class MapView(QGraphicsView):
    MIN_ZOOM, MAX_ZOOM = 0.08, 5.0

    def __init__(self, editor):
        super().__init__(editor.scene)
        self.editor = editor
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        # Repaint the whole visible canvas on every change. Partial repaints (and
        # scrolling by copying pixels) leave faint lines behind with fractional
        # Windows display scaling (125 %, 150 %) and break dashed outlines where
        # two repaints meet; a full repaint of even a large map takes ~10 ms.
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self._mode: str | None = None
        self._press_pos = QPoint()
        self._last = QPoint()
        self._press_oid: str | None = None
        self._moved = False
        self._suppress_double = False
        self._rubber: QRubberBand | None = None
        self._rel_drag = None    # (relationship oid, handle index or None, start c0, start c1)

    # ------------------------------------------------------------ zoom
    def zoom(self) -> float:
        return self.transform().m11()

    def set_zoom(self, z: float, around_mouse: bool = False) -> None:
        z = max(self.MIN_ZOOM, min(self.MAX_ZOOM, z))
        factor = z / self.zoom()
        if not around_mouse:
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        self.scale(factor, factor)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.editor.zoomChanged.emit(self.zoom())

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom() * (1.0015 ** event.angleDelta().y()), around_mouse=True)
            event.accept()
        else:
            super().wheelEvent(event)

    # ------------------------------------------------------------ hit testing
    def _hit(self, pos: QPoint):
        for it in self.items(pos):
            if isinstance(it, (InlineEditor, TopicItem)):
                if isinstance(it, TopicItem):
                    local = it.mapFromScene(self.mapToScene(pos))
                    if not it.shape().contains(local):
                        continue
                return it
        return None

    def _rel_at(self, pos: QPoint):
        for it in self.items(pos):
            if isinstance(it, RelationshipItem):
                return it
        return None

    def _label_at(self, pos: QPoint):
        """The relationship whose label is under ``pos``: labels are drawn above
        topics, so they take the click."""
        sp = self.mapToScene(pos)
        for it in self.items(pos):
            if isinstance(it, RelationshipItem) and it.label and it.label_rect.contains(sp):
                return it
        return None

    def _topic_hit(self, pos: QPoint):
        """The topic under ``pos`` unless a relationship label covers it."""
        hit = self._hit(pos)
        if isinstance(hit, TopicItem) and not self.editor.pending_relationship and self._label_at(pos):
            return None
        return hit

    def _rel_handle_at(self, pos: QPoint):
        """(item, (kind, index)) when ``pos`` is on a handle of the selected relationship."""
        item = self.editor.scene.rel_items.get(self.editor.selected_rel or "")
        if item is None:
            return None
        handle = item.handle_at(self.mapToScene(pos), 8.0 / max(self.zoom(), 0.01))
        return None if handle is None else (item, handle)

    def _drag_relationship(self, pos: QPoint) -> None:
        oid, handle, start0, start1 = self._rel_drag
        item = self.editor.scene.rel_items.get(oid)
        if item is None:
            self._mode = None
            return
        if self._mode == "relpress":
            if (pos - self._press_pos).manhattanLength() < QApplication.startDragDistance():
                return
            if item.style == "straight":     # nothing to bend; its ends have handles
                self._mode = None
                return
            self._mode = "relbend"
            start0, start1 = QPointF(item.c0), QPointF(item.c1)
            self._rel_drag = (oid, None, start0, start1)
        self._moved = True
        scene_pos = self.mapToScene(pos)
        if self._mode == "relhandle":
            item.drag_handle(*handle, scene_pos, 6.0 / max(self.zoom(), 0.01))
        else:
            item.bend(start0, start1, scene_pos - self.mapToScene(self._press_pos))

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, event) -> None:
        ed = self.editor
        pos = event.position().toPoint()
        hit = self._topic_hit(pos)
        if isinstance(hit, InlineEditor):
            super().mousePressEvent(event)
            return
        if ed.inline_active():
            ed.finish_inline(True)
            hit = self._topic_hit(pos)
        self.setFocus()
        self._moved = False
        self._suppress_double = False
        self._press_pos = self._last = pos
        if event.button() == Qt.MiddleButton:
            self._mode = "pan"
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton:
            grab = None if ed.pending_relationship else self._rel_handle_at(pos)
            if grab is not None:       # reshape the selected relationship or move one of its ends
                item, handle = grab
                self._mode = "relhandle"
                self._rel_drag = (item.rel_oid, handle, QPointF(item.c0), QPointF(item.c1))
                return
            if isinstance(hit, TopicItem):
                if ed.pending_relationship:
                    ed.complete_relationship(hit.oid)
                    return
                part, detail = hit.part_at(hit.mapFromScene(self.mapToScene(pos)))
                if part == "plus":
                    self._suppress_double = True
                    ed.plus_clicked(hit.oid, detail)
                    return
                if part == "toggle":
                    self._suppress_double = True
                    ed.toggle_collapse([hit.oid])
                    return
                mods = event.modifiers()
                if mods & Qt.ControlModifier:
                    ed.toggle_in_selection(hit.oid)
                elif mods & Qt.ShiftModifier:
                    ed.add_to_selection(hit.oid)
                elif hit.oid not in ed.selection:
                    ed.select([hit.oid])
                else:
                    ed.set_current(hit.oid)
                if part == "indicator":
                    ed.activate_indicator(hit.oid, detail)
                    return
                self._mode = "press"
                self._press_oid = hit.oid
                return
            rel = self._rel_at(pos)
            if rel is not None:
                ed.select_relationship(rel.rel_oid)
                self._mode = "relpress"        # dragging the line bends it
                self._rel_drag = (rel.rel_oid, None, None, None)
                return
            if ed.pending_relationship:
                ed.cancel_relationship()
            if event.modifiers() & Qt.ShiftModifier:
                self._mode = "rubber"
                self._rubber = QRubberBand(QRubberBand.Rectangle, self.viewport())
                self._rubber.setGeometry(QRect(pos, QSize()))
                self._rubber.show()
            else:
                self._mode = "pan"
                self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.RightButton:
            if isinstance(hit, TopicItem):
                if hit.oid not in ed.selection:
                    ed.select([hit.oid])
            else:
                rel = self._rel_at(pos)
                if rel is not None:
                    ed.select_relationship(rel.rel_oid)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._mode == "pan":
            delta = pos - self._last
            self._last = pos
            if (pos - self._press_pos).manhattanLength() > 3:
                self._moved = True
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return
        if self._mode in ("relhandle", "relpress", "relbend"):
            self._drag_relationship(pos)
            return
        if self._mode == "press":
            if (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                if self.editor.begin_drag(self._press_oid, self.mapToScene(self._press_pos)):
                    self._mode = "drag"
                else:
                    self._mode = None
        if self._mode == "drag":
            self.editor.update_drag(self.mapToScene(pos))
            return
        if self._mode == "rubber" and self._rubber is not None:
            self._rubber.setGeometry(QRect(self._press_pos, pos).normalized())
            return
        self.update_rel_preview(pos)
        super().mouseMoveEvent(event)

    def update_rel_preview(self, pos: QPoint | None = None) -> None:
        """While a relationship is being drawn, run a dashed line from its source to the pointer."""
        ed = self.editor
        src = ed.pending_relationship
        if not src or src == ed.PICK_SOURCE:
            ed.scene.hide_rel_preview()
            return
        if pos is None:
            pos = self.viewport().mapFromGlobal(QCursor.pos())
            if not self.viewport().rect().contains(pos):
                return
        hit = self._hit(pos)
        target = hit.oid if isinstance(hit, TopicItem) else None
        ed.scene.show_rel_preview(src, self.mapToScene(pos), target)

    def mouseReleaseEvent(self, event) -> None:
        mode, self._mode = self._mode, None
        pos = event.position().toPoint()
        if mode == "pan":
            self.viewport().unsetCursor()
            if not self._moved and event.button() == Qt.LeftButton:
                self.editor.clear_selection()
            return
        if mode == "drag":
            self.editor.end_drag(self.mapToScene(pos))
            return
        if mode in ("relhandle", "relbend", "relpress"):
            item = self.editor.scene.rel_items.get(self._rel_drag[0])
            self._rel_drag = None
            if mode != "relpress" and self._moved and item is not None:
                self.editor.set_relationship_geometry(item.rel_oid, item.control_offsets(), item.end_offsets())
            return
        if mode == "rubber" and self._rubber is not None:
            rect = self.mapToScene(self._rubber.geometry()).boundingRect()
            self._rubber.hide()
            self._rubber.deleteLater()
            self._rubber = None
            oids = [oid for oid, it in self.editor.scene.topic_items.items()
                    if rect.intersects(it.node.rect)]
            self.editor.select(list(dict.fromkeys(self.editor.selection + oids)))
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        pos = event.position().toPoint()
        hit = self._topic_hit(pos)
        if isinstance(hit, InlineEditor):
            super().mouseDoubleClickEvent(event)
            return
        if self._suppress_double:
            # second click of a fast double-click on the + button or the toggle
            self._suppress_double = False
            return
        if event.button() != Qt.LeftButton:
            return
        if isinstance(hit, TopicItem):
            part, _ = hit.part_at(hit.mapFromScene(self.mapToScene(pos)))
            if part == "topic":
                self.editor.start_edit(hit.oid)
            return
        rel = self._rel_at(pos)
        if rel is not None:
            self._mode, self._rel_drag = None, None
            self.editor.edit_relationship_label(rel.rel_oid)
        else:
            self.editor.add_floating_at(self.mapToScene(pos))

    def contextMenuEvent(self, event) -> None:
        hit = self._topic_hit(event.pos())
        if isinstance(hit, InlineEditor):
            super().contextMenuEvent(event)
            return
        if isinstance(hit, TopicItem):
            kind = "topic"
        elif self._rel_at(event.pos()) is not None:
            kind = "relationship"
        else:
            kind = "canvas"
            self.editor.last_context_pos = self.mapToScene(event.pos())
        self.editor.contextMenuRequested.emit(event.globalPos(), kind)

    # ------------------------------------------------------------ keyboard
    def keyPressEvent(self, event) -> None:
        if self.editor.inline_active():
            super().keyPressEvent(event)
            return
        if self.editor.handle_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def focusNextPrevChild(self, next_: bool) -> bool:
        return False
