"""MapEditor: one open map (canvas + find bar) and all editing commands."""
from __future__ import annotations

import math
import os
import tempfile
from contextlib import contextmanager

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QPoint, QPointF, QRectF, QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPageSize, QPainter, QPdfWriter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QToolButton,
                               QVBoxLayout, QWidget)

from .. import converters
from ..model import MapDocument, assign_sides
from ..ns import new_oid
from .canvas import MapScene, MapView
from . import icons
from .icons import icon_group
from .items import InlineEditor
from .layout import CONNECTOR_STYLES, LAYOUTS, PICTURE_LIMIT, PICTURE_MAX, LayoutEngine
from .style import DEFAULT_THEME, THEMES

MIME_TOPICS = "application/x-openmmap-topics"


class History:
    """Snapshot based undo/redo stack."""

    def __init__(self, limit: int = 150):
        self.limit = limit
        self.undo_stack: list = []   # (label, xml, selection, state)
        self.redo_stack: list = []
        self.state = 0
        self.saved_state = 0
        self._counter = 0

    @property
    def modified(self) -> bool:
        return self.state != self.saved_state

    def mark_saved(self) -> None:
        self.saved_state = self.state

    def push(self, label: str, xml: bytes, selection) -> None:
        self.undo_stack.append((label, xml, selection, self.state))
        if len(self.undo_stack) > self.limit:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self._counter += 1
        self.state = self._counter

    def undo(self, current_xml: bytes, current_sel):
        label, xml, sel, state = self.undo_stack.pop()
        self.redo_stack.append((label, current_xml, current_sel, self.state))
        self.state = state
        return label, xml, sel

    def redo(self, current_xml: bytes, current_sel):
        label, xml, sel, state = self.redo_stack.pop()
        self.undo_stack.append((label, current_xml, current_sel, self.state))
        self.state = state
        return label, xml, sel

    def undo_label(self) -> str | None:
        return self.undo_stack[-1][0] if self.undo_stack else None

    def redo_label(self) -> str | None:
        return self.redo_stack[-1][0] if self.redo_stack else None


class FindBar(QWidget):
    def __init__(self, editor: "MapEditor"):
        super().__init__(editor)
        self.editor = editor
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.addWidget(QLabel("Find:"))
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Text, notes or tags…")
        self.edit.setClearButtonEnabled(True)
        lay.addWidget(self.edit, 1)
        self.prev_btn = QToolButton(text="▲")
        self.prev_btn.setToolTip("Previous match (Shift+F3)")
        self.next_btn = QToolButton(text="▼")
        self.next_btn.setToolTip("Next match (F3)")
        lay.addWidget(self.prev_btn)
        lay.addWidget(self.next_btn)
        self.case = QCheckBox("Match case")
        self.notes = QCheckBox("Search notes")
        self.notes.setChecked(True)
        lay.addWidget(self.case)
        lay.addWidget(self.notes)
        self.count = QLabel("")
        self.count.setMinimumWidth(70)
        lay.addWidget(self.count)
        close = QToolButton(text="✕")
        close.setToolTip("Close (Esc)")
        lay.addWidget(close)
        self.edit.textChanged.connect(self.run)
        self.case.toggled.connect(self.run)
        self.notes.toggled.connect(self.run)
        self.edit.returnPressed.connect(lambda: self.editor.find_next(False))
        self.next_btn.clicked.connect(lambda: self.editor.find_next(False))
        self.prev_btn.clicked.connect(lambda: self.editor.find_next(True))
        close.clicked.connect(self.close_bar)

    def run(self) -> None:
        n = self.editor.search(self.edit.text(), self.case.isChecked(), self.notes.isChecked())
        self.count.setText("" if not self.edit.text() else f"{n} match{'es' if n != 1 else ''}")

    def open_bar(self) -> None:
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()
        self.run()

    def close_bar(self) -> None:
        self.hide()
        self.editor.search("")
        self.editor.view.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_bar()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ShiftModifier:
            self.editor.find_next(True)
            return
        super().keyPressEvent(event)


class MapEditor(QWidget):
    selectionChanged = Signal()
    documentChanged = Signal()
    modifiedChanged = Signal(bool)
    statusMessage = Signal(str)
    zoomChanged = Signal(float)
    contextMenuRequested = Signal(QPoint, str)
    notesRequested = Signal()

    _untitled = 0
    PICK_SOURCE = "*"     # pending_relationship value while waiting for the first topic

    def __init__(self, doc: MapDocument, theme: str = DEFAULT_THEME, layout: str = "map", parent=None,
                 box_subtopics: bool = False, connector_style: str = "curved"):
        super().__init__(parent)
        self.doc = doc
        if doc.path is None:
            MapEditor._untitled += 1
            self.untitled_name = f"Untitled-{MapEditor._untitled}"
        self.history = History()
        self.theme = THEMES.get(theme, THEMES[DEFAULT_THEME])
        self.layout_mode = layout if layout in LAYOUTS else "map"
        self.box_subtopics = bool(box_subtopics)
        self.connector_style = connector_style if connector_style in CONNECTOR_STYLES else "curved"
        self.selection: list[str] = []
        self.current: str | None = None
        self.selected_rel: str | None = None
        self.focus_root: str | None = None
        self.hits: list[str] = []
        self.pending_relationship: str | None = None
        self.last_context_pos = QPointF(0, 0)
        self.layout = None
        self._drag = None
        self._image_cache: dict = {}

        self.scene = MapScene(self)
        self.view = MapView(self)
        self.find_bar = FindBar(self)
        self.find_bar.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.find_bar)

        self.rebuild()
        self.select([doc.root.oid])
        QTimer.singleShot(0, self.center_root)

    # ================================================================ basics
    @property
    def display_name(self) -> str:
        return os.path.basename(self.doc.path) if self.doc.path else self.untitled_name

    @property
    def modified(self) -> bool:
        return self.history.modified

    def mark_saved(self) -> None:
        self.history.mark_saved()
        self.modifiedChanged.emit(False)

    def _load_image(self, t):
        """The topic's picture as a pixmap (cached), or a placeholder when the data
        is missing or in a format Qt cannot read (EMF/WMF, say)."""
        uri = t.image_uri
        if uri is None:
            return None
        if uri not in self._image_cache:
            data = t.image_bytes()
            pm = QPixmap()
            if not (data and pm.loadFromData(data)):
                pm = icons.missing_image(t.image_size)
            self._image_cache[uri] = pm
        return self._image_cache[uri]

    def rebuild(self) -> None:
        if self.focus_root and self.doc.topic(self.focus_root) is None:
            self.focus_root = None
        engine = LayoutEngine(self.theme, self.layout_mode, self._load_image, self.box_subtopics)
        self.layout = engine.run(self.doc, self.focus_root)
        visible = self.layout.by_oid
        self.selection = [o for o in self.selection if o in visible]
        if self.current not in visible:
            self.current = self.selection[-1] if self.selection else None
        if self.selected_rel and self.doc.relationship(self.selected_rel) is None:
            self.selected_rel = None
        if self.pending_relationship not in (None, self.PICK_SOURCE) and self.pending_relationship not in visible:
            self.cancel_relationship()
        self.scene.build(self.layout, self.theme, self.selection, self.current, set(self.hits),
                         self.selected_rel, self.doc.relationships, self.connector_style)

    @contextmanager
    def change(self, label: str):
        """Group document edits into one undoable step."""
        self.finish_inline(True)
        before = self.doc.snapshot()
        sel = (list(self.selection), self.current)
        try:
            yield
        except Exception:
            self.doc.restore(before)
            self.rebuild()
            raise
        if self.doc.snapshot() != before:
            self.history.push(label, before, sel)
            self._changed()

    def _changed(self) -> None:
        self.rebuild()
        self.documentChanged.emit()
        self.modifiedChanged.emit(self.modified)
        self.selectionChanged.emit()

    def undo(self) -> None:
        self.finish_inline(True)
        if not self.history.undo_stack:
            return
        label, xml, sel = self.history.undo(self.doc.snapshot(), (list(self.selection), self.current))
        self.doc.restore(xml)
        self.selection, self.current = list(sel[0]), sel[1]
        self._changed()
        self.statusMessage.emit(f"Undo: {label}")

    def redo(self) -> None:
        self.finish_inline(True)
        if not self.history.redo_stack:
            return
        label, xml, sel = self.history.redo(self.doc.snapshot(), (list(self.selection), self.current))
        self.doc.restore(xml)
        self.selection, self.current = list(sel[0]), sel[1]
        self._changed()
        self.statusMessage.emit(f"Redo: {label}")

    # ================================================================ selection
    def select(self, oids, current: str | None = None) -> None:
        self.selected_rel = None
        visible = self.layout.by_oid if self.layout else {}
        self.selection = [o for o in dict.fromkeys(oids) if o in visible]
        self.current = current if current in self.selection else (self.selection[-1] if self.selection else None)
        self.scene.update_selection(self.selection, self.current, None)
        self.selectionChanged.emit()

    def set_current(self, oid: str) -> None:
        if oid in self.selection:
            self.current = oid
            self.scene.update_selection(self.selection, self.current, self.selected_rel)
            self.selectionChanged.emit()

    def toggle_in_selection(self, oid: str) -> None:
        sel = list(self.selection)
        if oid in sel:
            sel.remove(oid)
            self.select(sel)
        else:
            self.select(sel + [oid], oid)

    def add_to_selection(self, oid: str) -> None:
        self.select(self.selection + [oid], oid)

    def clear_selection(self) -> None:
        self.select([])

    def select_all(self) -> None:
        self.select(list(self.layout.by_oid))

    def select_relationship(self, oid: str) -> None:
        self.selection, self.current = [], None
        self.selected_rel = oid
        self.scene.update_selection([], None, oid)
        self.selectionChanged.emit()

    def current_topic(self):
        t = self.doc.topic(self.current)
        if t is None and self.selection:
            t = self.doc.topic(self.selection[-1])
        return t

    def selected_topics(self) -> list:
        return [t for t in (self.doc.topic(o) for o in self.selection) if t is not None]

    def ensure_visible(self, oid: str) -> None:
        item = self.scene.topic_items.get(oid)
        if item is not None:
            self.view.ensureVisible(item.sceneBoundingRect(), 80, 60)

    # ================================================================ inline editing
    def inline_active(self) -> bool:
        return self.scene.inline is not None

    def start_edit(self, oid: str | None = None, select_all: bool = True, initial: str | None = None) -> None:
        self.finish_inline(True)
        oid = oid or self.current
        if oid is None and self.selected_rel:       # F2 on a relationship edits its label
            self.edit_relationship_label(initial=initial)
            return
        item = self.scene.topic_items.get(oid) if oid else None
        if item is None:
            return
        node = item.node
        self.ensure_visible(oid)
        rect = QRectF(item.pos() + node.text_rect.topLeft(), node.text_rect.size())
        text = node.topic.text if initial is None else initial
        ed = InlineEditor(oid, text, node.style.font, node.style.text_color, rect, select_all and initial is None)
        ed.committed.connect(self._inline_committed)
        ed.cancelled.connect(self._inline_cancelled)
        self.scene.addItem(ed)
        self.scene.inline = ed
        self.view.setFocus()
        ed.setFocus()

    def _remove_inline(self) -> None:
        ed, self.scene.inline = self.scene.inline, None
        if ed is not None:
            ed._done = True
            if ed.scene() is not None:
                self.scene.removeItem(ed)
            ed.deleteLater()

    def _inline_committed(self, oid: str, text: str) -> None:
        self._remove_inline()
        self.set_text(oid, text.rstrip())
        self.view.setFocus()

    def _inline_cancelled(self, oid: str) -> None:
        self._remove_inline()
        self.view.setFocus()

    def finish_inline(self, commit: bool = True) -> None:
        ed = self.scene.inline
        if ed is not None:
            ed.finish(commit)
            self._remove_inline()

    # ================================================================ topic creation
    def _visual_main_lists(self, sides: dict):
        kids = self.doc.root.children
        right = [t for t in kids if sides.get(t.oid, 1) > 0]
        left = list(reversed([t for t in kids if sides.get(t.oid, 1) < 0]))
        return right, left

    def _balanced_map(self) -> bool:
        return self.layout_mode == "map" and not self.focus_root

    def _add_main_topic(self, ref=None, below: bool = True, side: int | None = None,
                        at_top: bool = False, text: str = "Main Topic") -> str:
        """Insert a main topic in the balanced map: next to ``ref``, or at the top or
        bottom of ``side`` (default: the side with fewer main topics)."""
        root = self.doc.root
        sides = assign_sides(root.children)
        if ref is not None:
            side = sides.get(ref.oid, 1)
        elif side is None:
            r = sum(1 for v in sides.values() if v > 0)
            side = 1 if r <= len(sides) - r else -1
        new = self.doc.insert_topic(root, text)
        nid = new.oid
        sides[nid] = side
        right, left = self._visual_main_lists(sides)
        group = right if side > 0 else left
        group[:] = [t for t in group if t.oid != nid]
        new = self.doc.topic(nid)
        if ref is None:
            group.insert(0 if at_top else len(group), new)
        else:
            idx = next((i for i, t in enumerate(group) if t.oid == ref.oid), len(group) - 1)
            group.insert(idx + 1 if below else idx, new)
        self.doc.arrange_main_topics(right, left)
        return nid

    def _new_child(self, parent, first: bool = False, text: str | None = None) -> str:
        """Create a subtopic of ``parent`` (inside an open change()) and return its id."""
        if parent.collapsed:
            parent.collapsed = False
        if parent.is_central and self._balanced_map():
            return self._add_main_topic(at_top=first, text=text if text is not None else "Main Topic")
        if text is None:
            text = "Main Topic" if parent.is_central else "Subtopic"
        return self.doc.insert_topic(parent, text, index=0 if first else None).oid

    def _finish_insert(self, oid: str) -> None:
        self.select([oid])
        self.ensure_visible(oid)
        self.start_edit(oid, select_all=True)

    def add_subtopic(self, first: bool = False) -> None:
        parent = self.current_topic() or self.doc.topic(self.focus_root) or self.doc.root
        with self.change("Insert subtopic"):
            oid = self._new_child(parent, first)
        self._finish_insert(oid)

    def add_subtopic_to(self, oid: str) -> None:
        """Add a subtopic under a specific topic."""
        if self.doc.topic(oid) is None:
            return
        self.finish_inline(True)
        self.select([oid])
        self.add_subtopic()

    def add_main_at(self, where: str) -> None:
        """Add a main topic around the central topic: 'left', 'right', 'top' or 'bottom'."""
        if not self._balanced_map():
            self.select([self.layout.root.oid])
            self.add_subtopic(first=(where == "top"))
            return
        with self.change("Insert topic"):
            if where in ("left", "right"):
                oid = self._add_main_topic(side=1 if where == "right" else -1)
            else:
                oid = self._add_main_topic(at_top=(where == "top"))
        self._finish_insert(oid)

    def plus_clicked(self, oid: str, side: str) -> None:
        """A hover '+' button was clicked: add a topic on that side of ``oid``."""
        item = self.scene.topic_items.get(oid)
        action = item.plus_map.get(side) if item is not None else None
        if action is None or self.doc.topic(oid) is None:
            return
        self.finish_inline(True)
        self.select([oid])
        if action == "child":
            self.add_subtopic()
        elif action == "child_first":
            self.add_subtopic(first=True)
        elif action == "parent":
            self.add_parent()
        elif action in ("before", "after"):
            self.add_sibling(below=(action == "after"))
        elif action.startswith("main_"):
            self.add_main_at(action[5:])

    def add_sibling(self, below: bool = True) -> None:
        t = self.current_topic()
        if t is None or t.is_central or t.oid == self.focus_root:
            self.add_subtopic()
            return
        with self.change("Insert topic"):
            if t.is_main and self._balanced_map():
                oid = self._add_main_topic(ref=t, below=below)
            elif t.kind == "floating":
                node = self.layout.by_oid.get(t.oid)
                off = t.offset or ((node.x + node.w / 2, node.y + node.h / 2) if node else (0.0, 0.0))
                h = node.sub if node else 40
                new = self.doc.insert_topic(t.parent, "Floating Topic", kind="floating", after=t)
                new.set_offset(off[0], off[1] + (h / 2 + 40) * (1 if below else -1))
                oid = new.oid
            else:
                text = "Main Topic" if t.is_main else ("Callout" if t.kind == "callout" else "Subtopic")
                new = self.doc.insert_topic(t.parent, text, kind=t.kind,
                                            after=t if below else None, before=None if below else t)
                oid = new.oid
        self._finish_insert(oid)

    def add_parent(self) -> None:
        t = self.current_topic()
        if t is None or t.is_central:
            return
        with self.change("Insert parent topic"):
            oid = self.doc.add_parent(t, "Topic").oid
        self._finish_insert(oid)

    def add_floating_at(self, pos: QPointF | None = None) -> None:
        if self.focus_root:
            self.statusMessage.emit("Floating topics are not available while showing a single branch.")
            return
        if pos is None:
            pos = self.view.mapToScene(self.view.viewport().rect().center())
        with self.change("Insert floating topic"):
            new = self.doc.insert_topic(self.doc.root, "Floating Topic", kind="floating")
            new.set_offset(pos.x(), pos.y())
            oid = new.oid
        self._finish_insert(oid)

    def add_callout(self) -> None:
        t = self.current_topic()
        if t is None:
            return
        with self.change("Insert callout"):
            oid = self.doc.insert_topic(t, "Callout", kind="callout").oid
        self._finish_insert(oid)

    def delete_selected(self) -> None:
        if self.selected_rel:
            oid = self.selected_rel
            with self.change("Delete relationship"):
                self.doc.remove_relationship(oid)
            self.selected_rel = None
            return
        topics = [t for t in self.selected_topics() if not t.is_central]
        if not topics:
            return

        def doomed(x) -> bool:
            return any(d is x or d.is_ancestor_of(x) for d in topics)

        t = topics[-1]
        sib = t.siblings()
        i = t.index_in_parent()
        candidates = sib[i + 1:] + list(reversed(sib[:i]))
        nxt = next((s for s in candidates if not doomed(s)), None)
        if nxt is None:
            nxt = next((a for a in t.ancestors() if not doomed(a)), self.doc.root)
        nxt_oid = nxt.oid
        with self.change("Delete topic" if len(topics) == 1 else f"Delete {len(topics)} topics"):
            self.doc.delete(topics)
        self.select([nxt_oid])

    def set_text(self, oid: str, text: str) -> None:
        t = self.doc.topic(oid)
        if t is None or t.text == text:
            return
        with self.change("Edit topic text"):
            t.text = text

    # ================================================================ structure
    def toggle_collapse(self, oids=None) -> None:
        topics = [t for t in (self.doc.topic(o) for o in (oids or self.selection))
                  if t is not None and t.children and not t.is_central]
        if not topics:
            return
        state = not topics[0].collapsed
        with self.change("Collapse" if state else "Expand"):
            for t in topics:
                t.collapsed = state
        if state:
            self.select([t.oid for t in topics])

    def show_levels(self, levels: int | None) -> None:
        with self.change("Show levels" if levels else "Expand all"):
            for t in self.doc.all_topics():
                if t.is_central or not t.children:
                    continue
                t.collapsed = levels is not None and t.depth >= levels
        if not self.selection:
            self.select([self.doc.root.oid])

    def expand_branch(self) -> None:
        t = self.current_topic()
        if t is None:
            return
        with self.change("Expand branch"):
            for x in t.iter_subtree():
                if x.children and x.collapsed:
                    x.collapsed = False

    def move_sibling(self, delta: int) -> None:
        t = self.current_topic()
        if t is None or t.is_central:
            return
        if t.is_main and self._balanced_map():
            sides = assign_sides(self.doc.root.children)
            right, left = self._visual_main_lists(sides)
            group = right if sides.get(t.oid, 1) > 0 else left
            i = next(k for k, x in enumerate(group) if x.oid == t.oid)
            j = i + delta
            if not 0 <= j < len(group):
                return
            group[i], group[j] = group[j], group[i]
            with self.change("Move topic"):
                self.doc.arrange_main_topics(right, left)
            return
        sib = t.siblings()
        i = t.index_in_parent()
        j = i + delta
        if not 0 <= j < len(sib):
            return
        with self.change("Move topic"):
            if delta < 0:
                self.doc.move(t, t.parent, kind=t.kind, before=sib[j])
            else:
                self.doc.move(t, t.parent, kind=t.kind, after=sib[j])

    def promote(self) -> None:
        t = self.current_topic()
        if t is None or t.parent is None or t.parent.is_central or t.kind != "child":
            return
        p = t.parent
        with self.change("Promote topic"):
            self.doc.move(t, p.parent, kind=p.kind, after=p)

    def demote(self) -> None:
        t = self.current_topic()
        if t is None or t.is_central:
            return
        sib = t.siblings()
        i = t.index_in_parent()
        if i == 0:
            return
        target = sib[i - 1]
        with self.change("Demote topic"):
            if target.collapsed:
                target.collapsed = False
            self.doc.move(t, target, kind="child")

    def sort_children(self, key: str = "text", reverse: bool = False) -> None:
        t = self.current_topic() or self.doc.root
        if len(t.children) < 2:
            return
        with self.change("Sort subtopics"):
            self.doc.sort_children(t, key, reverse)
            if t.is_central and self._balanced_map():
                sides = assign_sides(self.doc.root.children)
                ordered = list(self.doc.root.children)
                self.doc.arrange_main_topics([x for x in ordered if sides[x.oid] > 0],
                                             [x for x in ordered if sides[x.oid] < 0])

    # ================================================================ clipboard
    def copy(self) -> None:
        topics = self.selected_topics()
        if not topics:
            return
        md = QMimeData()
        md.setData(MIME_TOPICS, QByteArray(self.doc.export_topics(topics)))
        md.setText(converters.topics_to_text(topics))
        QApplication.clipboard().setMimeData(md)
        self.statusMessage.emit(f"Copied {len(topics)} topic(s)")

    def cut(self) -> None:
        if not [t for t in self.selected_topics() if not t.is_central]:
            return
        self.copy()
        self.delete_selected()

    def paste(self) -> None:
        target = self.current_topic() or self.doc.root
        md = QApplication.clipboard().mimeData()
        if md is None:
            return
        target_oid = target.oid
        ids: list = []
        if md.hasFormat(MIME_TOPICS):
            data = bytes(md.data(MIME_TOPICS))
            with self.change("Paste"):
                tgt = self.doc.topic(target_oid)
                if tgt.collapsed:
                    tgt.collapsed = False
                ids = self.doc.import_topics(tgt, data)
        elif md.hasImage():
            img = QImage(md.imageData())
            if img.isNull():
                return
            self.add_picture_topic(img, parent_oid=target_oid, label="Paste screenshot")
            return
        elif md.hasText() and md.text().strip():
            nodes = converters.parse_outline_text(md.text())
            with self.change("Paste text"):
                tgt = self.doc.topic(target_oid)
                if tgt.collapsed:
                    tgt.collapsed = False
                ids = self.doc.insert_outline(tgt, nodes)
        if ids:
            self.select(ids)
            self.ensure_visible(ids[-1])

    @staticmethod
    def _image_bytes(img: QImage, path: str | None = None) -> tuple[bytes, str]:
        """Bytes to store for an image: the original file when it is a common format, else PNG."""
        if path:
            ext = os.path.splitext(path)[1].lstrip(".").lower()
            if ext in ("png", "jpg", "jpeg", "gif", "bmp"):
                with open(path, "rb") as fh:
                    return fh.read(), ext
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data()), "png"

    @staticmethod
    def _fit(w: float, h: float, limit: float) -> tuple[float, float]:
        s = min(1.0, limit / max(w, h, 1))
        return w * s, h * s

    def add_picture_topic(self, img: QImage, parent_oid: str | None = None, path: str | None = None,
                          label: str = "Insert picture topic") -> str | None:
        """Add a subtopic that is just a picture (a screenshot, say), shown without a box."""
        if img.isNull():
            return None
        parent = self.doc.topic(parent_oid) if parent_oid else None
        parent = parent or self.current_topic() or self.doc.topic(self.focus_root) or self.doc.root
        data, ext = self._image_bytes(img, path)
        w, h = self._fit(img.width(), img.height(), PICTURE_MAX)
        parent_oid = parent.oid
        with self.change(label):
            oid = self._new_child(self.doc.topic(parent_oid), text="")
            self.doc.topic(oid).set_image(data, ext, w, h)
        self.select([oid])
        self.ensure_visible(oid)
        return oid

    def insert_picture_topic(self, path: str) -> str | None:
        img = QImage(path)
        if img.isNull():
            self.statusMessage.emit("Could not read the image file.")
            return None
        return self.add_picture_topic(img, path=path)

    def paste_image_into_topic(self) -> None:
        """Put the clipboard image inside the selected topic (next to its text)."""
        md = QApplication.clipboard().mimeData()
        img = QImage(md.imageData()) if md is not None and md.hasImage() else QImage()
        if img.isNull():
            self.statusMessage.emit("The clipboard does not contain an image.")
            return
        data, ext = self._image_bytes(img)
        w, h = self._fit(img.width(), img.height(), 240.0)
        self._apply("Paste image", lambda t: t.set_image(data, ext, w, h))

    def image_display_size(self, t) -> tuple[float, float] | None:
        node = self.layout.by_oid.get(t.oid) if self.layout else None
        if node is not None and node.image_rect is not None:
            return node.image_rect.width(), node.image_rect.height()
        return t.image_size

    def set_image_width(self, width: float) -> None:
        """Resize the images of the selected topics to ``width`` (keeping proportions)."""
        topics = [t for t in self.selected_topics() if t.image_uri]
        sizes = {}
        for t in topics:
            cur = self.image_display_size(t)
            pm = self._load_image(t)
            if cur and cur[0] > 0:
                ratio = cur[1] / cur[0]
            elif pm is not None and pm.width() > 0:
                ratio = pm.height() / pm.width()
            else:
                continue
            sizes[t.oid] = (float(width), float(width) * ratio)
        if sizes:
            self._apply("Image size", lambda t: t.set_image_size(*sizes[t.oid]),
                        [t for t in topics if t.oid in sizes])

    def scale_images(self, factor: float) -> None:
        """Make the images of the selected topics larger (factor > 1) or smaller."""
        sizes = {}
        for t in self.selected_topics():
            s = self.image_display_size(t) if t.image_uri else None
            if s and s[0] > 0:
                w = min(PICTURE_LIMIT, max(16.0, s[0] * factor))
                sizes[t.oid] = (w, w * s[1] / s[0])
        if sizes:
            self._apply("Image size", lambda t: t.set_image_size(*sizes[t.oid]),
                        [self.doc.topic(o) for o in sizes])

    # ================================================================ formatting & properties
    def _apply(self, label: str, fn, topics=None) -> None:
        topics = topics if topics is not None else self.selected_topics()
        if not topics:
            return
        oids = [t.oid for t in topics]
        with self.change(label):
            for oid in oids:
                t = self.doc.topic(oid)
                if t is not None:
                    fn(t)

    def effective_font(self, t):
        node = self.layout.by_oid.get(t.oid) if self.layout else None
        return node.style.font if node else None

    def toggle_font_flag(self, flag: str) -> None:
        topics = self.selected_topics()
        if not topics:
            return

        def current(t) -> bool:
            f = self.effective_font(t)
            if f is None:
                return bool(getattr(t, flag))
            return {"bold": f.bold(), "italic": f.italic(), "underline": f.underline(),
                    "strikethrough": f.strikeOut()}[flag]

        value = not all(current(t) for t in topics)
        self._apply(flag.capitalize(), lambda t: setattr(t, flag, value), topics)

    def set_attr(self, label: str, attr: str, value) -> None:
        self._apply(label, lambda t: setattr(t, attr, value))

    def clear_formatting(self) -> None:
        self._apply("Clear formatting", lambda t: t.clear_formatting())

    def toggle_icon(self, icon_type: str) -> None:
        topics = self.selected_topics()
        if not topics:
            return
        remove = all(t.has_icon(icon_type) for t in topics)
        group = icon_group(icon_type)

        def fn(t):
            if remove:
                t.remove_icon(icon_type)
                return
            if group and group[1]:
                from .icons import ICON_GROUPS
                members = next(items for name, _x, items in ICON_GROUPS if name == group[0])
                for urn, _ in members:
                    if urn != icon_type:
                        t.remove_icon(urn)
            t.add_icon(icon_type)

        self._apply("Icon", fn, topics)

    def set_notes(self, oid: str, html: str, plain: str) -> None:
        t = self.doc.topic(oid)
        if t is None:
            return
        if (t.notes_plain.strip() == plain.strip()) and not plain.strip():
            if not t.has_notes:
                return
        with self.change("Edit notes"):
            t.set_notes(html if plain.strip() or "<img" in html else "", plain)

    def toggle_boundary(self) -> None:
        """Add or remove a boundary.

        One topic gets a boundary around its branch. Several subtopics of the same
        topic get one boundary around all of them, together with any siblings
        between them. If every selected topic already has a boundary, the
        boundaries are removed (a shared one as a whole)."""
        topics = self.selected_topics()
        if not topics:
            return
        if all(t.has_boundary for t in topics):
            doomed = {}
            for t in topics:
                doomed[t.oid] = t
                gid = t.boundary_group
                if gid and t.parent is not None:
                    doomed.update((s.oid, s) for s in t.siblings() if s.boundary_group == gid)
            self._apply("Remove boundary", lambda t: setattr(t, "has_boundary", False), list(doomed.values()))
            return
        nodes = self.layout.by_oid if self.layout else {}
        by_branch: dict = {}
        for t in topics:
            node = nodes.get(t.oid)
            if t.kind == "child" and t.parent is not None and node is not None and node.depth > 0:
                key = (t.parent.oid, node.side)
            else:
                key = ("own", t.oid)
            by_branch.setdefault(key, []).append(t)
        plan: dict = {}      # oid -> boundary group id (None: the topic's own boundary)
        for key, group in by_branch.items():
            if len(group) == 1:
                plan[group[0].oid] = None
                continue
            siblings = group[0].parent.children
            idx = [siblings.index(t) for t in group]
            side = key[1]
            gid = new_oid()
            for s in siblings[min(idx):max(idx) + 1]:
                n = nodes.get(s.oid)
                if n is not None and n.side == side:
                    plan[s.oid] = gid
        with self.change("Boundary"):
            for oid, gid in plan.items():
                t = self.doc.topic(oid)
                t.has_boundary = False
                t.set_boundary(gid)

    def insert_image(self, path: str) -> None:
        img = QImage(path)
        if img.isNull():
            self.statusMessage.emit("Could not read the image file.")
            return
        ext = os.path.splitext(path)[1].lstrip(".").lower()
        if ext not in ("png", "jpg", "jpeg", "gif", "bmp"):
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            data, ext = bytes(buf.data()), "png"
        else:
            with open(path, "rb") as fh:
                data = fh.read()
        w, h = img.width(), img.height()
        scale = min(1.0, 240.0 / max(w, h, 1))
        self._apply("Insert image", lambda t: t.set_image(data, ext, w * scale, h * scale))

    def remove_image(self) -> None:
        self._apply("Remove image", lambda t: t.remove_image(),
                    [t for t in self.selected_topics() if t.image_uri])

    def add_attachment(self, path: str) -> None:
        with open(path, "rb") as fh:
            data = fh.read()
        self._apply("Add attachment", lambda t: t.add_attachment(os.path.basename(path), data),
                    [self.current_topic()] if self.current_topic() else [])

    def remove_attachment(self, index: int) -> None:
        t = self.current_topic()
        if t is not None:
            self._apply("Remove attachment", lambda x: x.remove_attachment(index), [t])

    def open_attachment(self, oid: str, index: int = 0) -> None:
        t = self.doc.topic(oid)
        if t is None or not t.attachments:
            return
        name, _uri = t.attachments[index]
        data = t.attachment_data(index)
        if data is None:
            self.statusMessage.emit("The attachment data is missing from the map file.")
            return
        folder = tempfile.mkdtemp(prefix="openmmap-")
        path = os.path.join(folder, os.path.basename(name) or "attachment")
        with open(path, "wb") as fh:
            fh.write(data)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_hyperlink(self, oid: str | None = None) -> None:
        t = self.doc.topic(oid or self.current)
        if t is None or not t.hyperlink:
            return
        url = t.hyperlink
        if url.startswith("#"):
            target = self.doc.topic(url[1:]) or next(
                (x for x in self.doc.all_topics() if x.text == url[1:]), None)
            if target is not None:
                self.reveal(target.oid)
                self.select([target.oid])
                self.ensure_visible(target.oid)
            return
        if "://" not in url and not url.lower().startswith(("mailto:", "file:")):
            if self.doc.path and not os.path.isabs(url) and not url.lower().startswith("www."):
                candidate = os.path.join(os.path.dirname(self.doc.path), url)
                if os.path.exists(candidate):
                    url = candidate
            if os.path.exists(url):
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(url)))
                return
        QDesktopServices.openUrl(QUrl.fromUserInput(url))

    def activate_indicator(self, oid: str, kind: str) -> None:
        if kind == "link":
            self.open_hyperlink(oid)
        elif kind == "notes":
            self.notesRequested.emit()
        elif kind == "attachment":
            self.open_attachment(oid, 0)

    # ================================================================ relationships
    def start_relationship(self) -> None:
        """Draw a relationship (dashed arrow). With two topics selected they are
        connected at once; with one, the next clicked topic is the target; with
        none, click the source topic and then the target."""
        self.finish_inline(True)
        sel = self.selected_topics()
        if len(sel) >= 2:
            a, b = sel[-2].oid, sel[-1].oid
            with self.change("Insert relationship"):
                self.doc.add_relationship(self.doc.topic(a), self.doc.topic(b))
            self.select_relationship(self.doc.relationships[-1].oid)
            return
        self.view.viewport().setCursor(Qt.CrossCursor)
        if len(sel) == 1:
            self.pending_relationship = sel[0].oid
            self.statusMessage.emit("Relationship: click the topic to connect to (Esc cancels).")
            self.view.update_rel_preview()
        else:
            self.pending_relationship = self.PICK_SOURCE
            self.statusMessage.emit("Relationship: click the topic to start from (Esc cancels).")
        self.scene.update()

    def complete_relationship(self, oid: str) -> None:
        if self.pending_relationship == self.PICK_SOURCE:
            if self.doc.topic(oid) is not None:
                self.pending_relationship = oid
                self.select([oid])
                self.statusMessage.emit("Relationship: now click the topic to connect to (Esc cancels).")
            return
        src = self.pending_relationship
        if src == oid:   # clicked the source again: keep waiting for a target
            return
        self.cancel_relationship()
        if src and self.doc.topic(src) and self.doc.topic(oid):
            with self.change("Insert relationship"):
                self.doc.add_relationship(self.doc.topic(src), self.doc.topic(oid))
            self.select_relationship(self.doc.relationships[-1].oid)
            self.statusMessage.emit("Relationship added. Select it and press Delete to remove it.")

    def cancel_relationship(self) -> None:
        self.pending_relationship = None
        self.view.viewport().unsetCursor()
        self.scene.hide_rel_preview()
        self.scene.update()
        self.statusMessage.emit("")

    def set_relationship_geometry(self, oid: str, controls=(None, None), ends=(None, None),
                                  label: str = "Reshape relationship") -> None:
        """Save a relationship's control points and pinned end points (pixel offsets
        from its topics' centres; None = automatic)."""
        if self.doc.relationship(oid) is None:
            return
        with self.change(label):
            rel = self.doc.relationship(oid)
            rel.set_controls(*controls)
            rel.set_end_points(*ends)
        self.select_relationship(oid)

    def reset_relationship_shape(self) -> None:
        """Let the selected relationship route itself again, ends included."""
        if self.selected_rel:
            self.set_relationship_geometry(self.selected_rel, label="Reset relationship shape")

    def relationship_line_shape(self) -> str | None:
        rel = self.doc.relationship(self.selected_rel) if self.selected_rel else None
        return rel.line_shape if rel is not None else None

    def set_relationship_line_shape(self, shape: str | None) -> None:
        """Give the selected relationship its own line shape, or None to follow the branch lines."""
        oid = self.selected_rel
        if not oid or self.doc.relationship(oid) is None:
            return
        with self.change("Relationship line shape"):
            self.doc.relationship(oid).line_shape = shape
        self.select_relationship(oid)

    def relationship_label(self) -> str:
        rel = self.doc.relationship(self.selected_rel) if self.selected_rel else None
        return rel.label if rel is not None else ""

    def set_relationship_label(self, oid: str, text: str) -> None:
        """Set (or, with empty text, remove) the label on a relationship."""
        if self.doc.relationship(oid) is None:
            return
        with self.change("Relationship label" if text.strip() else "Remove relationship label"):
            self.doc.relationship(oid).label = text
        self.select_relationship(oid)

    def edit_relationship_label(self, oid: str | None = None, initial: str | None = None) -> None:
        """Edit a relationship's label in place, on the middle of its line;
        ``initial`` replaces the text (typing over it)."""
        self.finish_inline(True)
        oid = oid or self.selected_rel
        rel = self.doc.relationship(oid) if oid else None
        if rel is None:
            return
        if self.selected_rel != oid:
            self.select_relationship(oid)
        item = self.scene.rel_items.get(oid)
        if item is None:
            return
        text = rel.label if initial is None else initial
        rect = item.label_box(text)
        self.view.ensureVisible(rect, 80, 60)
        ed = InlineEditor(oid, text, item.label_font, item.label_color, rect, initial is None)
        ed.committed.connect(self._label_committed)
        ed.cancelled.connect(self._inline_cancelled)
        self.scene.addItem(ed)
        self.scene.inline = ed
        self.view.setFocus()
        ed.setFocus()

    def _label_committed(self, oid: str, text: str) -> None:
        self._remove_inline()
        self.set_relationship_label(oid, text)
        self.view.setFocus()

    # ================================================================ drag & drop
    def begin_drag(self, oid: str, scene_pos: QPointF) -> bool:
        if oid not in self.selection:
            self.select([oid])
        topics = [t for t in self.selected_topics() if not t.is_central and t.oid != self.focus_root]
        topics = [t for t in topics if not any(o is not t and o.is_ancestor_of(t) for o in topics)]
        if not topics:
            return False
        item = self.scene.topic_items.get(oid) or self.scene.topic_items.get(topics[0].oid)
        excluded = set()
        for t in topics:
            excluded.update(x.oid for x in t.iter_subtree())
        self._drag = {"oids": [t.oid for t in topics], "start": QPointF(scene_pos), "excluded": excluded,
                      "target": None}
        self.scene.show_ghost(item.node.rect)
        return True

    def _drop_target(self, pos: QPointF):
        excluded = self._drag["excluded"]
        for it in self.scene.items(pos):
            node = getattr(it, "node", None)
            if node is None or not hasattr(it, "oid") or it.oid in excluded:
                continue
            if not node.rect.adjusted(-6, -6, 6, 6).contains(pos):
                continue
            if node.depth == 0:
                return ("topic", it.oid, "child")
            if node.link == "v":
                rel = (pos.x() - node.x) / max(node.w, 1)
            else:
                rel = (pos.y() - node.y) / max(node.h, 1)
            zone = "before" if rel < 0.25 else ("after" if rel > 0.75 else "child")
            return ("topic", it.oid, zone)
        topics = [self.doc.topic(o) for o in self._drag["oids"]]
        if self._balanced_map() and all(t is not None and t.is_main for t in topics):
            return ("side", 1 if pos.x() >= 0 else -1, pos.y())
        if self.focus_root:
            return None
        return ("float", None, None)

    def update_drag(self, pos: QPointF) -> None:
        if not self._drag:
            return
        delta = pos - self._drag["start"]
        self.scene.move_ghost(delta)
        target = self._drop_target(pos)
        self._drag["target"] = target
        if target and target[0] == "topic":
            self.scene.set_drop(target[1], target[2])
        else:
            self.scene.set_drop(None, None)

    def end_drag(self, pos: QPointF) -> None:
        drag, self._drag = self._drag, None
        self.scene.hide_ghost()
        self.scene.set_drop(None, None)
        if not drag:
            return
        target = self._drop_target_for(drag, pos)
        if target is None:
            return
        delta = pos - drag["start"]
        try:
            self._perform_drop(drag["oids"], target, pos, delta)
        except ValueError as exc:
            self.statusMessage.emit(str(exc))

    def _drop_target_for(self, drag, pos):
        self._drag = drag
        try:
            return self._drop_target(pos)
        finally:
            self._drag = None

    def _place_main(self, oids: list, side: int, y: float) -> None:
        root = self.doc.root
        sides = assign_sides(root.children)
        for o in oids:
            sides[o] = side
        right = [t for t in root.children if sides[t.oid] > 0 and t.oid not in oids]
        left = list(reversed([t for t in root.children if sides[t.oid] < 0 and t.oid not in oids]))
        group = right if side > 0 else left
        idx = len(group)
        for i, t in enumerate(group):
            n = self.layout.by_oid.get(t.oid)
            if n is not None and y < n.y + n.h / 2:
                idx = i
                break
        group[idx:idx] = [self.doc.topic(o) for o in oids]
        self.doc.arrange_main_topics(right, left)

    def _perform_drop(self, oids: list, target, pos: QPointF, delta: QPointF) -> None:
        kind = target[0]
        if kind == "topic" and target[1] in oids:
            return
        with self.change("Move topic"):
            root = self.doc.root
            if kind == "topic":
                tgt_oid, zone = target[1], target[2]
                tgt = self.doc.topic(tgt_oid)
                if zone == "child":
                    for o in oids:
                        self.doc.move(self.doc.topic(o), self.doc.topic(tgt_oid), "child")
                    tgt = self.doc.topic(tgt_oid)
                    if tgt.collapsed:
                        tgt.collapsed = False
                    if tgt.is_central and self._balanced_map():
                        self._place_main(oids, 1 if pos.x() >= 0 else -1, pos.y())
                elif tgt.is_main and self._balanced_map():
                    side = assign_sides(root.children).get(tgt_oid, 1)
                    for o in oids:
                        t = self.doc.topic(o)
                        if t.parent is not self.doc.root or t.kind != "child":
                            self.doc.move(t, self.doc.root, "child")
                    n = self.layout.by_oid.get(tgt_oid)
                    y = (n.y - 1) if zone == "before" else (n.y + n.h / 2 + 1)
                    self._place_main(oids, side, y)
                else:
                    anchor = tgt_oid
                    first = True
                    for o in oids:
                        tgt = self.doc.topic(tgt_oid)
                        if zone == "before":
                            self.doc.move(self.doc.topic(o), tgt.parent, tgt.kind, before=tgt)
                        else:
                            a = self.doc.topic(anchor)
                            self.doc.move(self.doc.topic(o), a.parent, a.kind, after=a)
                            anchor = o
                        first = False
            elif kind == "side":
                self._place_main(oids, target[1], target[2])
            elif kind == "float":
                for o in oids:
                    t = self.doc.topic(o)
                    n = self.layout.by_oid.get(o)
                    if n is None:
                        continue
                    cx, cy = n.x + n.w / 2 + delta.x(), n.y + n.h / 2 + delta.y()
                    if t.kind == "callout":
                        pn = self.layout.by_oid.get(t.parent.oid)
                        if pn is not None:
                            t.set_offset(cx - (pn.x + pn.w / 2), cy - (pn.y + pn.h / 2))
                    elif t.kind == "floating" and t.parent.is_central:
                        t.set_offset(cx, cy)
                    else:
                        self.doc.move(t, root, "floating")
                        self.doc.topic(o).set_offset(cx, cy)
                        root = self.doc.root

    # ================================================================ search
    def search(self, text: str, case: bool = False, notes: bool = True) -> int:
        if not text:
            self.hits = []
            self.scene.set_hits(set())
            return 0
        norm = (lambda s: s) if case else (lambda s: s.lower())
        q = norm(text)
        hits = []
        for t in self.doc.all_topics():
            if (q in norm(t.text) or any(q in norm(lbl) for lbl in t.labels)
                    or (notes and t.has_notes and q in norm(t.notes_plain))):
                hits.append(t.oid)
        self.hits = hits
        self.scene.set_hits(set(hits))
        return len(hits)

    def find_next(self, backwards: bool = False) -> None:
        if not self.hits:
            return
        idx = self.hits.index(self.current) if self.current in self.hits else -1
        nxt = self.hits[(idx + (-1 if backwards else 1)) % len(self.hits)]
        self.reveal(nxt)
        self.select([nxt])
        self.ensure_visible(nxt)

    def reveal(self, oid: str) -> None:
        t = self.doc.topic(oid)
        if t is None:
            return
        if self.focus_root:
            f = self.doc.topic(self.focus_root)
            if f is not None and not (f is t or f.is_ancestor_of(t)):
                self.focus_root = None
                self.rebuild()
        hidden = [a for a in t.ancestors() if a.collapsed]
        if hidden:
            with self.change("Expand"):
                for a in hidden:
                    a.collapsed = False
        self.scene.set_hits(set(self.hits))

    # ================================================================ keyboard
    def navigate(self, direction: str, extend: bool = False) -> None:
        if not self.layout:
            return
        cur = self.layout.by_oid.get(self.current or "")
        if cur is None:
            self.select([self.layout.root.oid])
            return
        cx, cy = cur.x + cur.w / 2, cur.y + cur.h / 2
        best, best_score = None, math.inf
        for n in self.layout.nodes:
            if n is cur:
                continue
            dx, dy = (n.x + n.w / 2) - cx, (n.y + n.h / 2) - cy
            if direction == "left" and dx > -1:
                continue
            if direction == "right" and dx < 1:
                continue
            if direction == "up" and dy > -1:
                continue
            if direction == "down" and dy < 1:
                continue
            if direction in ("left", "right"):
                score = abs(dx) + abs(dy) * 2.5
            else:
                score = abs(dy) + abs(dx) * 2.5
            if n.parent is cur or cur.parent is n:
                score *= 0.6
            if score < best_score:
                best, best_score = n, score
        if best is None:
            return
        if extend:
            self.add_to_selection(best.oid)
        else:
            self.select([best.oid])
        self.ensure_visible(best.oid)

    def handle_key(self, event) -> bool:
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key_Escape:
            if self.pending_relationship is not None:
                self.cancel_relationship()
            elif self.find_bar.isVisible():
                self.find_bar.close_bar()
            elif self.hits:
                self.search("")
            return True
        arrows = {Qt.Key_Left: "left", Qt.Key_Right: "right", Qt.Key_Up: "up", Qt.Key_Down: "down"}
        if key in arrows and not (mods & (Qt.ControlModifier | Qt.AltModifier)):
            self.navigate(arrows[key], extend=bool(mods & Qt.ShiftModifier))
            return True
        if key == Qt.Key_Tab:
            self.add_subtopic()
            return True
        if key == Qt.Key_Home:
            self.select([self.layout.root.oid])
            self.ensure_visible(self.layout.root.oid)
            return True
        text = event.text()
        if (text and text.isprintable() and text != " "
                and not (mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))):
            if self.current:
                self.start_edit(self.current, initial=text)
                return True
            if self.selected_rel:          # typing on a selected relationship labels it
                self.edit_relationship_label(initial=text)
                return True
        return False

    # ================================================================ view
    def set_layout_mode(self, mode: str) -> None:
        if mode in LAYOUTS and mode != self.layout_mode:
            self.layout_mode = mode
            self.scene.reset_rect()
            self.rebuild()
            self.center_root()

    def set_theme(self, name: str) -> None:
        if name in THEMES:
            self.theme = THEMES[name]
            self.rebuild()

    def set_box_subtopics(self, on: bool) -> None:
        """Draw subtopics as boxes instead of underlined text (display option)."""
        if bool(on) != self.box_subtopics:
            self.box_subtopics = bool(on)
            self.rebuild()

    def set_connector_style(self, style: str) -> None:
        """Branch lines: 'curved', 'angled' (sharp corners) or 'straight' (display option)."""
        if style in CONNECTOR_STYLES and style != self.connector_style:
            self.connector_style = style
            self.rebuild()

    def focus_branch(self) -> None:
        t = self.current_topic()
        if t is None:
            return
        self.focus_root = None if t.is_central else t.oid
        self.scene.reset_rect()
        self.rebuild()
        self.center_root()

    def show_whole_map(self) -> None:
        if self.focus_root:
            self.focus_root = None
            self.scene.reset_rect()
            self.rebuild()
            self.center_root()

    def center_root(self) -> None:
        if self.layout:
            self.view.centerOn(self.layout.root.rect.center())

    def zoom_by(self, factor: float) -> None:
        self.view.set_zoom(self.view.zoom() * factor)

    def zoom_reset(self) -> None:
        self.view.set_zoom(1.0)

    def fit(self) -> None:
        rect = self.scene.content_rect().adjusted(-30, -30, 30, 30)
        if rect.isEmpty():
            return
        self.view.fitInView(rect, Qt.KeepAspectRatio)
        if self.view.zoom() > 1.5:
            self.view.set_zoom(1.5)
        self.zoomChanged.emit(self.view.zoom())

    # ================================================================ rendering
    def _render(self, painter: QPainter, target: QRectF, source: QRectF) -> None:
        self.scene.set_export_mode(True)
        try:
            self.scene.render(painter, target, source)
        finally:
            self.scene.set_export_mode(False)

    def render_image(self, scale: float = 2.0, max_side: int = 16000) -> QImage:
        rect = self.scene.content_rect().adjusted(-30, -30, 30, 30)
        scale = min(scale, max_side / max(rect.width(), rect.height(), 1))
        img = QImage(max(1, int(rect.width() * scale)), max(1, int(rect.height() * scale)),
                     QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(self.theme.background))
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self._render(p, QRectF(img.rect()), rect)
        p.end()
        return img

    @staticmethod
    def _png(img: QImage) -> bytes:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    def preview_png(self) -> bytes:
        rect = self.scene.content_rect()
        return self._png(self.render_image(scale=min(1.0, 512 / max(rect.width(), rect.height(), 1))))

    def export_html(self, path: str) -> None:
        """A web page with the map as it looks here (sharp on high-DPI screens,
        click to zoom) and the collapsible outline below it."""
        rect = self.scene.content_rect().adjusted(-30, -30, 30, 30)
        img = self.render_image(scale=2.0, max_side=12000)
        html = converters.to_html(self.doc, self._png(img), (rect.width(), rect.height()))
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(html)

    def export_png(self, path: str, scale: float = 2.0) -> bool:
        return self.render_image(scale).save(path)

    def export_svg(self, path: str) -> None:
        from PySide6.QtSvg import QSvgGenerator
        rect = self.scene.content_rect().adjusted(-30, -30, 30, 30)
        gen = QSvgGenerator()
        gen.setFileName(path)
        gen.setSize(rect.size().toSize())
        gen.setViewBox(QRectF(0, 0, rect.width(), rect.height()))
        gen.setTitle(self.doc.root.text)
        gen.setDescription("Exported from OpenMMap")
        p = QPainter(gen)
        p.fillRect(QRectF(0, 0, rect.width(), rect.height()), QColor(self.theme.background))
        self._render(p, QRectF(0, 0, rect.width(), rect.height()), rect)
        p.end()

    def export_pdf(self, path: str) -> None:
        rect = self.scene.content_rect().adjusted(-30, -30, 30, 30)
        writer = QPdfWriter(path)
        writer.setTitle(self.doc.root.text)
        writer.setCreator("OpenMMap")
        writer.setPageSize(QPageSize(QSizeF(rect.width() * 0.75, rect.height() * 0.75), QPageSize.Point))
        from PySide6.QtCore import QMarginsF
        writer.setPageMargins(QMarginsF(0, 0, 0, 0))
        writer.setResolution(144)
        p = QPainter(writer)
        page = QRectF(0, 0, writer.width(), writer.height())
        p.fillRect(page, QColor(self.theme.background))
        self._render(p, page, rect)
        p.end()

    def print_map(self, printer) -> None:
        rect = self.scene.content_rect().adjusted(-20, -20, 20, 20)
        p = QPainter(printer)
        page = QRectF(printer.pageLayout().paintRectPixels(printer.resolution()))
        page.moveTo(0, 0)
        s = min(page.width() / rect.width(), page.height() / rect.height())
        target = QRectF(0, 0, rect.width() * s, rect.height() * s)
        target.moveCenter(page.center())
        self._render(p, target, rect)
        p.end()
