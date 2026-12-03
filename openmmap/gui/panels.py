"""Dockable side panels: notes, topic properties and outline."""
from __future__ import annotations

import os

from PySide6.QtCore import QDate, QEvent, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QTextCharFormat, QTextListFormat
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDateEdit,
                               QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTextEdit, QToolBar,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..model import SHAPES
from . import icons


def _swatch(color: str | None, size: int = 14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if color:
        p.setBrush(QColor(color))
        p.setPen(QColor("#666666"))
        p.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    else:
        p.setBrush(Qt.white)
        p.setPen(QColor("#999999"))
        p.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
        p.setPen(QColor("#d33"))
        p.drawLine(2, size - 2, size - 2, 2)
    p.end()
    return QIcon(pm)


class ColorButton(QToolButton):
    """Button showing a colour swatch with a menu: choose / reset to default."""
    colorChosen = Signal(object)   # str or None

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        self.color: str | None = None
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setPopupMode(QToolButton.MenuButtonPopup)
        menu = QMenu(self)
        menu.addAction("Choose…", self._choose)
        menu.addAction("Default (theme)", lambda: self.colorChosen.emit(None))
        self.setMenu(menu)
        self.clicked.connect(self._choose)
        self.set_color(None)

    def set_color(self, color: str | None) -> None:
        self.color = color
        self.setIcon(_swatch(color))
        self.setText(color or "Default")

    def _choose(self) -> None:
        c = QColorDialog.getColor(QColor(self.color or "#ffffff"), self, self.title)
        if c.isValid():
            self.colorChosen.emit(c.name())


class CommitTextEdit(QPlainTextEdit):
    committed = Signal()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.committed.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            self.committed.emit()
            return
        super().keyPressEvent(event)


# =============================================================================== notes
class NotesPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.editor = None
        self.oid: str | None = None
        self._dirty = False
        self._loading = False
        self._committing = False
        self._loaded_html = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(3)
        self.title = QLabel("")
        self.title.setStyleSheet("font-weight:600; padding:2px;")
        lay.addWidget(self.title)
        tb = QToolBar()
        tb.setIconSize(tb.iconSize() * 0.8)
        lay.addWidget(tb)
        self.text = QTextEdit()
        self.text.setAcceptRichText(True)
        self.text.setPlaceholderText("Notes for the selected topic…")
        lay.addWidget(self.text, 1)

        def act(label, tip, slot, shortcut=None, checkable=False):
            a = QAction(label, self)
            a.setToolTip(tip)
            a.setCheckable(checkable)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(slot)
            tb.addAction(a)
            self.addAction(a)
            return a

        self.a_bold = act("B", "Bold (Ctrl+B)", self._bold, "Ctrl+B", True)
        self.a_italic = act("I", "Italic (Ctrl+I)", self._italic, "Ctrl+I", True)
        self.a_under = act("U", "Underline (Ctrl+U)", self._underline, "Ctrl+U", True)
        self.a_strike = act("S", "Strikethrough", self._strike, None, True)
        for a, style in ((self.a_bold, "bold"), (self.a_italic, "italic"), (self.a_under, "underline")):
            f = QFont()
            f.setBold(style == "bold")
            f.setItalic(style == "italic")
            f.setUnderline(style == "underline")
            a.setFont(f)
        tb.addSeparator()
        act("• List", "Bulleted list", lambda: self._list(QTextListFormat.ListDisc))
        act("1. List", "Numbered list", lambda: self._list(QTextListFormat.ListDecimal))
        tb.addSeparator()
        act("Color", "Text colour", self._color)
        act("Link", "Insert hyperlink", self._link)
        act("Clear", "Clear formatting", self._clear)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self.commit)
        self.text.textChanged.connect(self._on_changed)
        self.text.currentCharFormatChanged.connect(self._sync_format)
        self.text.installEventFilter(self)
        self.setEnabled(False)

    # ------------------------------------------------------------ editor binding
    def set_editor(self, editor) -> None:
        self.commit()
        if self.editor is not None:
            try:
                self.editor.selectionChanged.disconnect(self._on_selection)
                self.editor.documentChanged.disconnect(self._on_document)
            except (RuntimeError, TypeError):
                pass
        self.editor = editor
        if editor is not None:
            editor.selectionChanged.connect(self._on_selection)
            editor.documentChanged.connect(self._on_document)
        self.oid = None
        self._on_selection()

    def _on_selection(self) -> None:
        t = self.editor.current_topic() if self.editor else None
        oid = t.oid if t else None
        if oid != self.oid:
            self.commit()
            self._load(t)

    def _on_document(self) -> None:
        if self._committing or self._dirty or self.editor is None:
            return
        t = self.editor.doc.topic(self.oid)
        if t is None or t.notes_html != self._loaded_html:
            self._load(self.editor.current_topic())

    def _load(self, topic) -> None:
        self._loading = True
        self.oid = topic.oid if topic else None
        self._loaded_html = topic.notes_html if topic else ""
        self.text.setHtml(self._loaded_html)
        self._loading = False
        self._dirty = False
        self.setEnabled(topic is not None)
        name = (topic.text or "(untitled)").replace("\n", " ") if topic else ""
        self.title.setText(f"Notes — {name[:60]}" if topic else "Select a topic to edit its notes")

    def _on_changed(self) -> None:
        if self._loading:
            return
        self._dirty = True
        self.timer.start()

    def eventFilter(self, obj, event):
        if obj is self.text and event.type() == QEvent.FocusOut:
            self.commit()
        return super().eventFilter(obj, event)

    def commit(self) -> None:
        self.timer.stop()
        if not self._dirty or self.editor is None or self.oid is None:
            self._dirty = False
            return
        self._dirty = False
        html, plain = self.text.toHtml(), self.text.toPlainText()
        self._committing = True
        try:
            self.editor.set_notes(self.oid, html, plain)
            t = self.editor.doc.topic(self.oid)
            self._loaded_html = t.notes_html if t else ""
        finally:
            self._committing = False

    def focus_editor(self) -> None:
        self.text.setFocus()

    # ------------------------------------------------------------ formatting
    def _merge(self, fmt: QTextCharFormat) -> None:
        cursor = self.text.textCursor()
        if not cursor.hasSelection():
            cursor.select(cursor.SelectionType.WordUnderCursor)
        cursor.mergeCharFormat(fmt)
        self.text.mergeCurrentCharFormat(fmt)

    def _bold(self):
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Bold if self.a_bold.isChecked() else QFont.Normal)
        self._merge(fmt)

    def _italic(self):
        fmt = QTextCharFormat()
        fmt.setFontItalic(self.a_italic.isChecked())
        self._merge(fmt)

    def _underline(self):
        fmt = QTextCharFormat()
        fmt.setFontUnderline(self.a_under.isChecked())
        self._merge(fmt)

    def _strike(self):
        fmt = QTextCharFormat()
        fmt.setFontStrikeOut(self.a_strike.isChecked())
        self._merge(fmt)

    def _list(self, style) -> None:
        cursor = self.text.textCursor()
        current = cursor.currentList()
        if current is not None and current.format().style() == style:
            block_fmt = cursor.blockFormat()
            current.remove(cursor.block())
            block_fmt.setIndent(0)
            cursor.setBlockFormat(block_fmt)
        else:
            fmt = QTextListFormat()
            fmt.setStyle(style)
            cursor.createList(fmt)

    def _color(self) -> None:
        c = QColorDialog.getColor(self.text.textColor(), self, "Text colour")
        if c.isValid():
            fmt = QTextCharFormat()
            fmt.setForeground(c)
            self._merge(fmt)

    def _link(self) -> None:
        url, ok = QInputDialog.getText(self, "Insert link", "URL:")
        if ok and url:
            cursor = self.text.textCursor()
            label = cursor.selectedText() or url
            fmt = QTextCharFormat()
            fmt.setAnchor(True)
            fmt.setAnchorHref(url)
            fmt.setForeground(QColor("#1a56db"))
            fmt.setFontUnderline(True)
            cursor.insertText(label, fmt)

    def _clear(self) -> None:
        cursor = self.text.textCursor()
        cursor.setCharFormat(QTextCharFormat())
        self.text.setCurrentCharFormat(QTextCharFormat())

    def _sync_format(self, fmt: QTextCharFormat) -> None:
        self.a_bold.setChecked(fmt.fontWeight() >= QFont.Bold)
        self.a_italic.setChecked(fmt.fontItalic())
        self.a_under.setChecked(fmt.fontUnderline())
        self.a_strike.setChecked(fmt.fontStrikeOut())


# =============================================================================== properties
class PropertiesPanel(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.editor = None
        self._loading = False
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(6, 6, 6, 6)

        # ---- topic
        g = QGroupBox("Topic")
        f = QFormLayout(g)
        self.text_edit = CommitTextEdit()
        self.text_edit.setFixedHeight(54)
        self.text_edit.setToolTip("Enter applies, Shift+Enter inserts a line break")
        self.text_edit.committed.connect(self._commit_text)
        f.addRow("Text", self.text_edit)
        row = QHBoxLayout()
        self.link_edit = QLineEdit()
        self.link_edit.setPlaceholderText("https://…, file path, or #topic")
        self.link_edit.editingFinished.connect(self._commit_link)
        browse = QToolButton(text="…")
        browse.setToolTip("Link to a file")
        browse.clicked.connect(self._browse_link)
        opener = QToolButton(text="Open")
        opener.clicked.connect(lambda: self.editor and self.editor.open_hyperlink())
        row.addWidget(self.link_edit, 1)
        row.addWidget(browse)
        row.addWidget(opener)
        f.addRow("Link", row)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("Comma separated tags")
        self.tags_edit.editingFinished.connect(self._commit_tags)
        f.addRow("Tags", self.tags_edit)
        lay.addWidget(g)

        # ---- task
        g = QGroupBox("Task")
        f = QFormLayout(g)
        self.prio = QComboBox()
        self.prio.addItem("None", None)
        for i in range(1, 10):
            self.prio.addItem(icons.qicon("priority", i, 16), f"Priority {i}", i)
        self.prio.currentIndexChanged.connect(self._commit_prio)
        f.addRow("Priority", self.prio)
        self.prog = QComboBox()
        self.prog.addItem("None", None)
        for v in (0, 25, 50, 75, 100):
            self.prog.addItem(icons.qicon("progress", v, 16), f"{v}%", v)
        self.prog.currentIndexChanged.connect(self._commit_prog)
        f.addRow("Progress", self.prog)
        self.start_chk, self.start = QCheckBox(), QDateEdit(calendarPopup=True)
        self.due_chk, self.due = QCheckBox(), QDateEdit(calendarPopup=True)
        for chk, de, label in ((self.start_chk, self.start, "Start"), (self.due_chk, self.due, "Due")):
            de.setDisplayFormat("yyyy-MM-dd")
            de.setDate(QDate.currentDate())
            row = QHBoxLayout()
            row.addWidget(chk)
            row.addWidget(de, 1)
            f.addRow(label, row)
            chk.toggled.connect(self._commit_dates)
            de.dateChanged.connect(self._commit_dates)
        self.resources = QLineEdit()
        self.resources.setPlaceholderText("People or teams")
        self.resources.editingFinished.connect(self._commit_resources)
        f.addRow("Resources", self.resources)
        lay.addWidget(g)

        # ---- icons
        g = QGroupBox("Icons")
        grid = QGridLayout(g)
        grid.setSpacing(2)
        self.icon_buttons: dict[str, QToolButton] = {}
        col = row_i = 0
        for _name, _excl, items in icons.ICON_GROUPS:
            for urn, label in items:
                b = QToolButton()
                b.setIcon(icons.qicon("icon", urn, 18))
                b.setToolTip(label)
                b.setCheckable(True)
                b.setAutoRaise(True)
                b.clicked.connect(lambda _c=False, u=urn: self.editor and self.editor.toggle_icon(u))
                grid.addWidget(b, row_i, col)
                self.icon_buttons[urn] = b
                col += 1
                if col == 8:
                    col, row_i = 0, row_i + 1
            if col:
                col, row_i = 0, row_i + 1
        self.other_icons = QLabel("")
        self.other_icons.setWordWrap(True)
        grid.addWidget(self.other_icons, row_i, 0, 1, 8)
        lay.addWidget(g)

        # ---- format
        g = QGroupBox("Format")
        f = QFormLayout(g)
        self.shape = QComboBox()
        self.shape.addItem("Default", None)
        for s in SHAPES:
            self.shape.addItem({"RoundedRectangle": "Rounded rectangle", "None": "No shape",
                                "Line": "Underline"}.get(s, s), s)
        self.shape.currentIndexChanged.connect(self._commit_shape)
        f.addRow("Shape", self.shape)
        self.fill_btn = ColorButton("Fill colour")
        self.fill_btn.colorChosen.connect(lambda c: self.editor and self.editor.set_attr("Fill colour", "fill_color", c))
        f.addRow("Fill", self.fill_btn)
        self.line_btn = ColorButton("Line colour")
        self.line_btn.colorChosen.connect(lambda c: self.editor and self.editor.set_attr("Line colour", "line_color", c))
        f.addRow("Line", self.line_btn)
        self.textc_btn = ColorButton("Text colour")
        self.textc_btn.colorChosen.connect(lambda c: self.editor and self.editor.set_attr("Text colour", "text_color", c))
        f.addRow("Text colour", self.textc_btn)
        self.font_box = QFontComboBox()
        self.font_box.currentFontChanged.connect(self._commit_font)
        f.addRow("Font", self.font_box)
        self.size_box = QDoubleSpinBox()
        self.size_box.setRange(0, 96)
        self.size_box.setDecimals(1)
        self.size_box.setSpecialValueText("Default")
        self.size_box.editingFinished.connect(self._commit_size)
        f.addRow("Size", self.size_box)
        row = QHBoxLayout()
        self.style_buttons = {}
        for flag, label in (("bold", "B"), ("italic", "I"), ("underline", "U"), ("strikethrough", "S")):
            b = QToolButton(text=label)
            b.setCheckable(True)
            fnt = b.font()
            fnt.setBold(flag == "bold")
            fnt.setItalic(flag == "italic")
            fnt.setUnderline(flag == "underline")
            fnt.setStrikeOut(flag == "strikethrough")
            b.setFont(fnt)
            b.clicked.connect(lambda _c=False, fl=flag: self.editor and self.editor.toggle_font_flag(fl))
            row.addWidget(b)
            self.style_buttons[flag] = b
        clear = QPushButton("Clear")
        clear.setToolTip("Remove all formatting from the selected topics")
        clear.clicked.connect(lambda: self.editor and self.editor.clear_formatting())
        row.addStretch(1)
        row.addWidget(clear)
        f.addRow("Style", row)
        lay.addWidget(g)

        # ---- image & attachments
        g = QGroupBox("Image && attachments")
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        b1 = QPushButton("Insert image…")
        b1.clicked.connect(self._insert_image)
        b2 = QPushButton("Remove image")
        b2.clicked.connect(lambda: self.editor and self.editor.remove_image())
        row.addWidget(b1)
        row.addWidget(b2)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Picture width"))
        self.img_width = QSpinBox()
        self.img_width.setRange(16, 1600)
        self.img_width.setSingleStep(20)
        self.img_width.setSuffix(" px")
        self.img_width.setKeyboardTracking(False)
        self.img_width.valueChanged.connect(self._commit_img_width)
        row.addWidget(self.img_width, 1)
        v.addLayout(row)
        self.attach_list = QListWidget()
        self.attach_list.setFixedHeight(70)
        self.attach_list.itemDoubleClicked.connect(self._open_attachment)
        v.addWidget(self.attach_list)
        row = QHBoxLayout()
        b3 = QPushButton("Attach file…")
        b3.clicked.connect(self._add_attachment)
        b4 = QPushButton("Open")
        b4.clicked.connect(self._open_attachment)
        b5 = QPushButton("Remove")
        b5.clicked.connect(self._remove_attachment)
        for b in (b3, b4, b5):
            row.addWidget(b)
        v.addLayout(row)
        lay.addWidget(g)
        lay.addStretch(1)
        self.setEnabled(False)

    # ------------------------------------------------------------ binding
    def set_editor(self, editor) -> None:
        if self.editor is not None:
            try:
                self.editor.selectionChanged.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.editor = editor
        if editor is not None:
            editor.selectionChanged.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        t = self.editor.current_topic() if self.editor else None
        self.setEnabled(t is not None)
        if t is None:
            return
        self._loading = True
        blockers = [QSignalBlocker(w) for w in (self.prio, self.prog, self.start_chk, self.start, self.due_chk,
                                                self.due, self.shape, self.font_box, self.size_box,
                                                self.img_width)]
        try:
            if not self.text_edit.hasFocus():
                self.text_edit.setPlainText(t.text)
            if not self.link_edit.hasFocus():
                self.link_edit.setText(t.hyperlink or "")
            if not self.tags_edit.hasFocus():
                self.tags_edit.setText(", ".join(t.labels))
            if not self.resources.hasFocus():
                self.resources.setText(t.resources or "")
            self.prio.setCurrentIndex(t.priority or 0)
            prog = t.progress
            idx = self.prog.findData(prog)
            if idx < 0:
                self.prog.addItem(f"{prog}%", prog)
                idx = self.prog.count() - 1
            self.prog.setCurrentIndex(idx)
            for chk, de, value in ((self.start_chk, self.start, t.start_date), (self.due_chk, self.due, t.due_date)):
                chk.setChecked(bool(value))
                de.setEnabled(bool(value))
                if value:
                    de.setDate(QDate.fromString(value, "yyyy-MM-dd"))
            current_icons = t.icons
            for urn, b in self.icon_buttons.items():
                b.setChecked(urn in current_icons)
            others = [icons.icon_label(i) for i in current_icons if i not in self.icon_buttons]
            self.other_icons.setText(("Other icons: " + ", ".join(others)) if others else "")
            self.shape.setCurrentIndex(max(0, self.shape.findData(t.shape)))
            self.fill_btn.set_color(t.fill_color)
            self.line_btn.set_color(t.line_color)
            self.textc_btn.set_color(t.text_color)
            font = self.editor.effective_font(t)
            if font is not None:
                self.font_box.setCurrentFont(QFont(t.font_name or font.family()))
                for flag, b in self.style_buttons.items():
                    b.setChecked({"bold": font.bold(), "italic": font.italic(), "underline": font.underline(),
                                  "strikethrough": font.strikeOut()}[flag])
            self.size_box.setValue(t.font_size or 0)
            size = self.editor.image_display_size(t) if t.image_uri else None
            self.img_width.setEnabled(bool(size))
            if size:
                self.img_width.setValue(round(size[0]))
            self.attach_list.clear()
            for name, _uri in t.attachments:
                self.attach_list.addItem(name)
        finally:
            del blockers
            self._loading = False

    # ------------------------------------------------------------ commits
    def _topic(self):
        return self.editor.current_topic() if self.editor else None

    def _commit_text(self) -> None:
        t = self._topic()
        if t is not None and self.text_edit.toPlainText() != t.text:
            self.editor.set_text(t.oid, self.text_edit.toPlainText())

    def _commit_link(self) -> None:
        t = self._topic()
        url = self.link_edit.text().strip() or None
        if t is not None and url != t.hyperlink:
            self.editor.set_attr("Hyperlink", "hyperlink", url)

    def _browse_link(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Link to file")
        if path:
            self.link_edit.setText(path)
            self._commit_link()

    def _commit_tags(self) -> None:
        t = self._topic()
        tags = [x.strip() for x in self.tags_edit.text().split(",") if x.strip()]
        if t is not None and tags != t.labels:
            self.editor.set_attr("Tags", "labels", tags)

    def _commit_resources(self) -> None:
        t = self._topic()
        value = self.resources.text().strip() or None
        if t is not None and value != t.resources:
            self.editor.set_attr("Resources", "resources", value)

    def _commit_prio(self) -> None:
        if not self._loading and self.editor:
            self.editor.set_attr("Priority", "priority", self.prio.currentData())

    def _commit_prog(self) -> None:
        if not self._loading and self.editor:
            self.editor.set_attr("Progress", "progress", self.prog.currentData())

    def _commit_dates(self) -> None:
        if self._loading or not self.editor:
            return
        self.start.setEnabled(self.start_chk.isChecked())
        self.due.setEnabled(self.due_chk.isChecked())
        start = self.start.date().toString("yyyy-MM-dd") if self.start_chk.isChecked() else None
        due = self.due.date().toString("yyyy-MM-dd") if self.due_chk.isChecked() else None

        def fn(t):
            t.start_date = start
            t.due_date = due

        self.editor._apply("Task dates", fn)

    def _commit_shape(self) -> None:
        if not self._loading and self.editor:
            self.editor.set_attr("Shape", "shape", self.shape.currentData())

    def _commit_font(self, font) -> None:
        if not self._loading and self.editor:
            self.editor.set_attr("Font", "font_name", font.family())

    def _commit_size(self) -> None:
        if not self._loading and self.editor:
            t = self._topic()
            value = self.size_box.value() or None
            if t is not None and value != t.font_size:
                self.editor.set_attr("Font size", "font_size", value)

    def _commit_img_width(self, value: int) -> None:
        if self._loading or not self.editor:
            return
        t = self._topic()
        cur = self.editor.image_display_size(t) if t is not None and t.image_uri else None
        if cur and abs(cur[0] - value) >= 1:
            self.editor.set_image_width(value)

    def _insert_image(self) -> None:
        if not self.editor:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "",
                                              "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if path:
            self.editor.insert_image(path)

    def _add_attachment(self) -> None:
        if not self.editor:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Attach file")
        if path:
            self.editor.add_attachment(path)

    def _open_attachment(self, *_args) -> None:
        t = self._topic()
        row = self.attach_list.currentRow()
        if t is not None and row >= 0:
            self.editor.open_attachment(t.oid, row)

    def _remove_attachment(self) -> None:
        row = self.attach_list.currentRow()
        if self.editor and row >= 0:
            self.editor.remove_attachment(row)


# =============================================================================== outline
class OutlinePanel(QTreeWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.editor = None
        self._syncing = False
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditKeyPressed | QAbstractItemView.SelectedClicked)
        self.items: dict[str, QTreeWidgetItem] = {}
        self.itemSelectionChanged.connect(self._on_select)
        self.itemChanged.connect(self._on_rename)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.rebuild)

    def set_editor(self, editor) -> None:
        if self.editor is not None:
            try:
                self.editor.documentChanged.disconnect(self._timer.start)
                self.editor.selectionChanged.disconnect(self.sync_selection)
            except (RuntimeError, TypeError):
                pass
        self.editor = editor
        if editor is not None:
            editor.documentChanged.connect(self._timer.start)
            editor.selectionChanged.connect(self.sync_selection)
        self.rebuild()

    def rebuild(self) -> None:
        self._syncing = True
        self.clear()
        self.items = {}
        if self.editor is None:
            self._syncing = False
            return
        doc = self.editor.doc

        def label(t) -> str:
            bits = []
            if t.priority:
                bits.append(f"[P{t.priority}]")
            if t.progress is not None:
                bits.append(f"[{t.progress}%]")
            return " ".join(bits + [(t.text or "(empty)").replace("\n", " ")])

        def add(t, parent_item):
            it = QTreeWidgetItem([label(t)])
            it.setData(0, Qt.UserRole, t.oid)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            if t.has_notes:
                it.setToolTip(0, t.notes_plain[:300])
            if t.kind == "floating":
                fnt = it.font(0)
                fnt.setItalic(True)
                it.setFont(0, fnt)
            if parent_item is None:
                self.addTopLevelItem(it)
            else:
                parent_item.addChild(it)
            self.items[t.oid] = it
            for c in t.children:
                add(c, it)
            for c in t.callouts:
                add(c, it)
            return it

        root_item = add(doc.root, None)
        for f in doc.root.floating:
            add(f, None)
        self.expandAll()
        for oid, it in self.items.items():
            t = doc.topic(oid)
            if t is not None and t.collapsed:
                it.setExpanded(False)
        root_item.setExpanded(True)
        self._syncing = False
        self.sync_selection()

    def sync_selection(self) -> None:
        if self.editor is None:
            return
        self._syncing = True
        self.clearSelection()
        for oid in self.editor.selection:
            it = self.items.get(oid)
            if it is not None:
                it.setSelected(True)
        cur = self.items.get(self.editor.current or "")
        if cur is not None:
            self.scrollToItem(cur)
        self._syncing = False

    def _on_select(self) -> None:
        if self._syncing or self.editor is None:
            return
        oids = [it.data(0, Qt.UserRole) for it in self.selectedItems()]
        for oid in oids:
            self.editor.reveal(oid)
        self.editor.select(oids, self.currentItem().data(0, Qt.UserRole) if self.currentItem() else None)
        if oids:
            self.editor.ensure_visible(oids[-1])

    def _on_rename(self, item, _col) -> None:
        if self._syncing or self.editor is None:
            return
        oid = item.data(0, Qt.UserRole)
        t = self.editor.doc.topic(oid)
        text = item.text(0)
        if t is not None and text.strip() and text != t.text:
            import re
            text = re.sub(r"^(\[P\d\]\s*)?(\[\d+%\]\s*)?", "", text)
            self.editor.set_text(oid, text)
