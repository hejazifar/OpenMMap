"""Main application window: tabs, menus, toolbar, dock panels and file handling."""
from __future__ import annotations

import os
import sys
import traceback

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import (QApplication, QColorDialog, QDockWidget, QFileDialog, QFontDialog,
                               QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox, QStyle,
                               QTabWidget, QTextBrowser, QDialog, QVBoxLayout, QDialogButtonBox)

from .. import __version__, converters
from ..model import SHAPES, MapDocument
from . import icons
from .editor import MapEditor
from .layout import CONNECTOR_STYLES, LAYOUTS
from .panels import NotesPanel, OutlinePanel, PropertiesPanel
from .style import DEFAULT_THEME, THEMES

APP = "OpenMMap"
OPEN_FILTER = ("All supported (*.mmap *.xml *.mm *.opml *.md *.txt);;MindManager maps (*.mmap);;"
               "FreeMind / Freeplane (*.mm);;OPML (*.opml);;Markdown / text outline (*.md *.txt);;All files (*)")

SHORTCUTS_HTML = """
<h3>Keyboard shortcuts</h3>
<table cellpadding="3">
<tr><td><b>Enter</b></td><td>New topic after the selected one</td></tr>
<tr><td><b>Shift+Enter</b></td><td>New topic before</td></tr>
<tr><td><b>Insert / Tab</b></td><td>New subtopic</td></tr>
<tr><td><b>Hover a topic, click a blue +</b></td><td>New topic on that side: toward the subtopics = subtopic,
toward the parent = parent topic, across = topic before / after</td></tr>
<tr><td><b>Click the − / number on a branch</b></td><td>Collapse / expand that branch</td></tr>
<tr><td><b>Ctrl+Shift+Insert</b></td><td>New parent topic</td></tr>
<tr><td><b>Ctrl+Shift+Enter</b></td><td>New callout</td></tr>
<tr><td><b>Double-click canvas</b></td><td>New floating topic</td></tr>
<tr><td><b>F2 / double-click / start typing</b></td><td>Edit topic text (Shift+Enter = line break)</td></tr>
<tr><td><b>Delete</b></td><td>Delete selected topics / relationship</td></tr>
<tr><td><b>Arrow keys</b></td><td>Move between topics (Shift extends selection)</td></tr>
<tr><td><b>Ctrl+Up / Ctrl+Down</b></td><td>Move topic among its siblings</td></tr>
<tr><td><b>Alt+Shift+Left / Right</b></td><td>Promote / demote topic</td></tr>
<tr><td><b>Space</b></td><td>Collapse / expand topic</td></tr>
<tr><td><b>Ctrl+1 … Ctrl+9</b></td><td>Set task priority</td></tr>
<tr><td><b>Ctrl+B / I / U</b></td><td>Bold / italic / underline</td></tr>
<tr><td><b>Ctrl+K</b></td><td>Hyperlink</td></tr>
<tr><td><b>Ctrl+T</b></td><td>Edit notes</td></tr>
<tr><td><b>Ctrl+Shift+R</b></td><td>Relationship (dashed arrow): click the first topic, then the second
(or select two topics first). Click a relationship to show its handles: drag a round handle
around its topic to change where the line meets it, a diamond or the line itself to reshape it;
double-click it, press F2 or just start typing to give it a label;
right-click it for its label, line shape or to reset it</td></tr>
<tr><td><b>Ctrl+Shift+B</b></td><td>Boundary around the selected topic; with several subtopics selected,
one boundary around all of them</td></tr>
<tr><td><b>Ctrl+X / C / V</b></td><td>Cut / copy / paste topics (text outlines paste as topics;
a screenshot pastes as a picture topic)</td></tr>
<tr><td><b>Ctrl+Shift+V</b></td><td>Paste the clipboard image inside the selected topic</td></tr>
<tr><td><b>Ctrl+F, F3, Shift+F3</b></td><td>Find, next, previous</td></tr>
<tr><td><b>Ctrl+Wheel, Ctrl+= / Ctrl+-</b></td><td>Zoom; <b>Ctrl+0</b> 100%, <b>Ctrl+Shift+F</b> fit map</td></tr>
<tr><td><b>Drag background / middle button</b></td><td>Pan; <b>Shift+drag</b> selects with a rectangle</td></tr>
<tr><td><b>Drag a topic</b></td><td>Drop on a topic (centre = child, top/bottom = sibling); on empty space = floating topic</td></tr>
<tr><td><b>F4</b></td><td>Show selected branch only / whole map</td></tr>
</table>
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings(APP, APP)
        self.theme_name = self.settings.value("theme", DEFAULT_THEME)
        if self.theme_name not in THEMES:
            self.theme_name = DEFAULT_THEME
        self.layout_mode = self.settings.value("layout", "map")
        if self.layout_mode not in LAYOUTS:
            self.layout_mode = "map"
        self.box_subtopics = self.settings.value("boxSubtopics", False, type=bool)
        self.connector_style = self.settings.value("connectorStyle", "curved")
        if self.connector_style not in CONNECTOR_STYLES:
            self.connector_style = "curved"
        self.setWindowIcon(icons.app_icon())
        self.resize(1360, 860)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.setCentralWidget(self.tabs)

        self.notes = NotesPanel()
        self.props = PropertiesPanel()
        self.outline = OutlinePanel()
        self.dock_outline = self._dock("Outline", self.outline, Qt.LeftDockWidgetArea)
        self.dock_props = self._dock("Topic properties", self.props, Qt.RightDockWidgetArea)
        self.dock_notes = self._dock("Notes", self.notes, Qt.RightDockWidgetArea)

        self.acts: dict[str, QAction] = {}
        self._map_actions: list[QAction] = []
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self.zoom_label = QLabel("100%")
        self.statusBar().addPermanentWidget(self.zoom_label)
        self.statusBar().showMessage("Ready", 3000)
        self.setAcceptDrops(True)

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("windowState")
        if state is not None:
            self.restoreState(state)
        else:
            self.resizeDocks([self.dock_outline, self.dock_props], [230, 330], Qt.Horizontal)
            self.resizeDocks([self.dock_props, self.dock_notes], [520, 260], Qt.Vertical)
        self._update_title()

    # ================================================================ helpers
    def _dock(self, title: str, widget, area) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(title.replace(" ", "_"))
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def editor(self) -> MapEditor | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, MapEditor) else None

    def _ed(self, fn):
        def run(*_args):
            ed = self.editor()
            if ed is not None:
                try:
                    fn(ed)
                except Exception as exc:  # keep the app alive, report the problem
                    traceback.print_exc()
                    self.statusBar().showMessage(f"Error: {exc}", 8000)
        return run

    def _act(self, name, text, slot, shortcut=None, map_scoped=False, tip=None, icon=None, checkable=False):
        a = QAction(text, self)
        if shortcut:
            seqs = shortcut if isinstance(shortcut, (list, tuple)) else [shortcut]
            a.setShortcuts([QKeySequence(s) for s in seqs])
        if map_scoped:
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self._map_actions.append(a)
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        if icon is not None:
            a.setIcon(icon)
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        self.acts[name] = a
        return a

    def _std(self, sp):
        return self.style().standardIcon(sp)

    # ================================================================ actions
    def _build_actions(self) -> None:
        E = self._ed
        A = self._act
        # file
        A("new", "&New map", self.new_map, "Ctrl+N", icon=self._std(QStyle.SP_FileIcon), tip="Create a new map")
        A("open", "&Open…", lambda: self.open_file(), "Ctrl+O", icon=self._std(QStyle.SP_DialogOpenButton))
        A("save", "&Save", lambda: self.save(), "Ctrl+S", icon=self._std(QStyle.SP_DialogSaveButton))
        A("save_as", "Save &as…", lambda: self.save_as(), "Ctrl+Shift+S")
        A("export_png", "Image (PNG)…", lambda: self.export("png"))
        A("export_svg", "Vector image (SVG)…", lambda: self.export("svg"))
        A("export_pdf", "PDF…", lambda: self.export("pdf"))
        for key, (label, _fn) in converters.EXPORTERS.items():
            A(f"export_{key}", label.split(" (")[0] + "…", lambda _c=False, k=key: self.export(k))
        A("print", "&Print…", self.print_map, "Ctrl+P")
        A("close", "&Close map", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        A("quit", "E&xit", self.close, "Ctrl+Q")
        # edit
        A("undo", "&Undo", E(lambda e: e.undo()), "Ctrl+Z", icon=self._std(QStyle.SP_ArrowBack))
        A("redo", "&Redo", E(lambda e: e.redo()), ["Ctrl+Y", "Ctrl+Shift+Z"], icon=self._std(QStyle.SP_ArrowForward))
        A("cut", "Cu&t", E(lambda e: e.cut()), "Ctrl+X", True)
        A("copy", "&Copy", E(lambda e: e.copy()), "Ctrl+C", True)
        A("paste", "&Paste", E(lambda e: e.paste()), "Ctrl+V", True,
          "Paste topics, a text outline, or a screenshot (becomes a picture topic)")
        A("paste_into", "Paste image &into topic", E(lambda e: e.paste_image_into_topic()), "Ctrl+Shift+V", True,
          "Put the clipboard image inside the selected topic, next to its text")
        A("delete", "&Delete", E(lambda e: e.delete_selected()), "Delete", True)
        A("select_all", "Select &all", E(lambda e: e.select_all()), "Ctrl+A", True)
        A("edit_text", "&Edit topic text", E(lambda e: e.start_edit()), "F2", True)
        A("find", "&Find…", E(lambda e: e.find_bar.open_bar()), "Ctrl+F")
        A("find_next", "Find &next", E(lambda e: e.find_next(False)), "F3")
        A("find_prev", "Find pre&vious", E(lambda e: e.find_next(True)), "Shift+F3")
        A("move_up", "Move topic &up", E(lambda e: e.move_sibling(-1)), "Ctrl+Up", True)
        A("move_down", "Move topic do&wn", E(lambda e: e.move_sibling(1)), "Ctrl+Down", True)
        A("promote", "Promote topic", E(lambda e: e.promote()), "Alt+Shift+Left", True)
        A("demote", "Demote topic", E(lambda e: e.demote()), "Alt+Shift+Right", True)
        A("sort_az", "Sort subtopics A → Z", E(lambda e: e.sort_children("text")))
        A("sort_za", "Sort subtopics Z → A", E(lambda e: e.sort_children("text", True)))
        A("sort_prio", "Sort subtopics by priority", E(lambda e: e.sort_children("priority")))
        A("sort_due", "Sort subtopics by due date", E(lambda e: e.sort_children("due")))
        # insert
        A("subtopic", "&Subtopic", E(lambda e: e.add_subtopic()), ["Insert"], True, "Insert a subtopic (Insert / Tab)")
        A("topic_after", "&Topic after", E(lambda e: e.add_sibling(True)), ["Return", "Enter"], True,
          "Insert a topic after the selected one (Enter)")
        A("topic_before", "Topic &before", E(lambda e: e.add_sibling(False)), ["Shift+Return", "Shift+Enter"], True)
        A("parent", "&Parent topic", E(lambda e: e.add_parent()), "Ctrl+Shift+Insert", True)
        A("floating", "&Floating topic", E(lambda e: e.add_floating_at(None)), None, True,
          "Insert a floating topic (or double-click the canvas)")
        A("callout", "&Callout", E(lambda e: e.add_callout()), ["Ctrl+Shift+Return", "Ctrl+Shift+Enter"], True)
        A("relationship", "&Relationship", E(lambda e: e.start_relationship()), "Ctrl+Shift+R", True,
          "Connect two topics with a dashed relationship arrow: click the first topic, then the second",
          icon=icons.qicon("relationship"))
        A("boundary", "Bo&undary", E(lambda e: e.toggle_boundary()), "Ctrl+Shift+B", True,
          "Draw a boundary around the selected topic, or one boundary around several selected subtopics")
        A("hyperlink", "&Hyperlink…", self.edit_hyperlink, "Ctrl+K", True)
        A("notes", "&Notes", self._focus_notes, "Ctrl+T", True)
        A("image", "&Image in topic…", self.insert_image)
        A("picture_topic", "Picture &topic…", self.insert_picture_topic, None, False,
          "Add a subtopic that is just a picture or screenshot (or paste one with Ctrl+V)",
          icon=icons.qicon("picture"))
        A("img_larger", "Larger picture", E(lambda e: e.scale_images(1.25)))
        A("img_smaller", "Smaller picture", E(lambda e: e.scale_images(0.8)))
        A("attachment", "&Attachment…", self.add_attachment)
        A("tags", "Ta&gs…", self.edit_tags)
        # format
        A("bold", "&Bold", E(lambda e: e.toggle_font_flag("bold")), "Ctrl+B", True)
        A("italic", "&Italic", E(lambda e: e.toggle_font_flag("italic")), "Ctrl+I", True)
        A("underline", "&Underline", E(lambda e: e.toggle_font_flag("underline")), "Ctrl+U", True)
        A("strike", "&Strikethrough", E(lambda e: e.toggle_font_flag("strikethrough")), None, True)
        A("font", "&Font…", self.choose_font)
        A("fill", "Fill colour…", lambda: self.choose_color("fill_color", "Fill colour"))
        A("line", "Line colour…", lambda: self.choose_color("line_color", "Line colour"))
        A("textcolor", "Text colour…", lambda: self.choose_color("text_color", "Text colour"))
        A("clear_format", "&Clear formatting", E(lambda e: e.clear_formatting()))
        # task
        A("prio_none", "No priority", E(lambda e: e.set_attr("Priority", "priority", None)), None, True)
        for i in range(1, 10):
            A(f"prio_{i}", f"Priority {i}", E(lambda e, n=i: e.set_attr("Priority", "priority", n)),
              f"Ctrl+{i}", True, icon=icons.qicon("priority", i))
        A("prog_none", "No progress", E(lambda e: e.set_attr("Progress", "progress", None)))
        for v in (0, 25, 50, 75, 100):
            A(f"prog_{v}", f"{v}% complete", E(lambda e, p=v: e.set_attr("Progress", "progress", p)),
              icon=icons.qicon("progress", v))
        A("clear_icons", "Remove all icons", E(lambda e: e._apply("Remove icons", lambda t: t.clear_icons())))
        # view
        A("zoom_in", "Zoom &in", E(lambda e: e.zoom_by(1.2)), ["Ctrl+=", "Ctrl++"])
        A("zoom_out", "Zoom &out", E(lambda e: e.zoom_by(1 / 1.2)), "Ctrl+-")
        A("zoom_100", "Actual size (100%)", E(lambda e: e.zoom_reset()), "Ctrl+0")
        A("fit", "&Fit map to window", E(lambda e: e.fit()), "Ctrl+Shift+F")
        A("center", "&Center on central topic", E(lambda e: e.center_root()))
        A("toggle", "Collapse / expand topic", E(lambda e: e.toggle_collapse()), "Space", True)
        A("expand_branch", "Expand whole branch", E(lambda e: e.expand_branch()), None, True)
        A("expand_all", "Expand all", E(lambda e: e.show_levels(None)))
        A("collapse_all", "Collapse to main topics", E(lambda e: e.show_levels(1)))
        A("focus_branch", "Show selected branch only", E(lambda e: e.show_whole_map() if e.focus_root else e.focus_branch()),
          "F4", True)
        A("whole_map", "Show whole map", E(lambda e: e.show_whole_map()))
        A("shortcuts", "&Keyboard shortcuts", self.show_shortcuts, "F1")
        A("about", "&About OpenMMap", self.show_about)

        self.layout_group = QActionGroup(self)
        for key, label in LAYOUTS.items():
            a = A(f"layout_{key}", label, lambda _c=False, k=key: self.set_layout(k), checkable=True)
            self.layout_group.addAction(a)
        self.theme_group = QActionGroup(self)
        for name in THEMES:
            a = A(f"theme_{name}", name, lambda _c=False, n=name: self.set_theme(n), checkable=True)
            self.theme_group.addAction(a)
        self.conn_group = QActionGroup(self)
        for key, label in CONNECTOR_STYLES.items():
            a = A(f"conn_{key}", label, lambda _c=False, k=key: self.set_connector_style(k), checkable=True)
            self.conn_group.addAction(a)
        self.acts[f"conn_{self.connector_style}"].setChecked(True)
        A("box_subtopics", "Subtopics as &boxes", lambda on: self.set_box_subtopics(on), checkable=True,
          tip="Draw every subtopic in a box instead of on a line")
        self.acts["box_subtopics"].setChecked(self.box_subtopics)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        a = self.acts
        m = mb.addMenu("&File")
        m.addActions([a["new"], a["open"]])
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([a["save"], a["save_as"]])
        exp = m.addMenu("&Export")
        exp.addActions([a["export_png"], a["export_svg"], a["export_pdf"]])
        exp.addSeparator()
        for key in converters.EXPORTERS:
            exp.addAction(a[f"export_{key}"])
        m.addAction(a["print"])
        m.addSeparator()
        m.addActions([a["close"], a["quit"]])

        m = mb.addMenu("&Edit")
        m.addActions([a["undo"], a["redo"]])
        m.addSeparator()
        m.addActions([a["cut"], a["copy"], a["paste"], a["paste_into"], a["delete"], a["select_all"]])
        m.addSeparator()
        m.addActions([a["edit_text"], a["find"], a["find_next"], a["find_prev"]])
        m.addSeparator()
        m.addActions([a["move_up"], a["move_down"], a["promote"], a["demote"]])
        s = m.addMenu("Sort subtopics")
        s.addActions([a["sort_az"], a["sort_za"], a["sort_prio"], a["sort_due"]])

        m = mb.addMenu("&Insert")
        m.addActions([a["subtopic"], a["topic_after"], a["topic_before"], a["parent"], a["floating"], a["callout"]])
        m.addSeparator()
        m.addActions([a["relationship"], a["boundary"]])
        m.addSeparator()
        m.addActions([a["picture_topic"], a["image"]])
        m.addSeparator()
        m.addActions([a["hyperlink"], a["notes"], a["attachment"], a["tags"]])

        m = mb.addMenu("F&ormat")
        m.addActions([a["bold"], a["italic"], a["underline"], a["strike"], a["font"]])
        m.addSeparator()
        m.addActions([a["fill"], a["line"], a["textcolor"]])
        self._shape_menu(m.addMenu("&Shape"))
        m.addActions([a["img_larger"], a["img_smaller"]])
        m.addSeparator()
        m.addAction(a["clear_format"])

        m = mb.addMenu("&Task")
        self._priority_menu(m.addMenu("&Priority"))
        self._progress_menu(m.addMenu("P&rogress"))
        self._icons_menu(m.addMenu("&Icons"))

        m = mb.addMenu("&View")
        lm = m.addMenu("&Layout")
        for key in LAYOUTS:
            lm.addAction(a[f"layout_{key}"])
        tm = m.addMenu("&Theme")
        for name in THEMES:
            tm.addAction(a[f"theme_{name}"])
        self._lines_menu(m.addMenu("Branch &lines"))
        m.addAction(a["box_subtopics"])
        m.addSeparator()
        m.addActions([a["zoom_in"], a["zoom_out"], a["zoom_100"], a["fit"], a["center"]])
        m.addSeparator()
        m.addActions([a["toggle"], a["expand_branch"], a["expand_all"], a["collapse_all"]])
        lv = m.addMenu("Show &levels")
        for i in range(1, 6):
            lv.addAction(f"{i} level{'s' if i > 1 else ''}", self._ed(lambda e, n=i: e.show_levels(n)))
        m.addActions([a["focus_branch"], a["whole_map"]])
        m.addSeparator()
        panels = m.addMenu("&Panels")
        for d in (self.dock_outline, self.dock_props, self.dock_notes):
            panels.addAction(d.toggleViewAction())

        m = mb.addMenu("&Help")
        m.addActions([a["shortcuts"], a["about"]])

    def _shape_menu(self, menu: QMenu) -> None:
        menu.addAction("Default", self._ed(lambda e: e.set_attr("Shape", "shape", None)))
        for s in SHAPES:
            label = {"RoundedRectangle": "Rounded rectangle", "None": "No shape", "Line": "Underline"}.get(s, s)
            menu.addAction(label, self._ed(lambda e, v=s: e.set_attr("Shape", "shape", v)))

    def _lines_menu(self, menu: QMenu) -> None:
        for key in CONNECTOR_STYLES:
            menu.addAction(self.acts[f"conn_{key}"])

    def _rel_shape_menu(self, menu: QMenu) -> None:
        """Line shape of the selected relationship: its own, or the same as the branch lines."""
        ed = self.editor()
        current = ed.relationship_line_shape() if ed is not None else None
        group = QActionGroup(menu)
        choices = [(None, "Same as branch lines")] + list(CONNECTOR_STYLES.items())
        for key, label in choices:
            act = menu.addAction(label, self._ed(lambda e, k=key: e.set_relationship_line_shape(k)))
            act.setCheckable(True)
            act.setChecked(key == current)
            group.addAction(act)
            if key is None:
                menu.addSeparator()

    def _priority_menu(self, menu: QMenu) -> None:
        menu.addAction(self.acts["prio_none"])
        for i in range(1, 10):
            menu.addAction(self.acts[f"prio_{i}"])

    def _progress_menu(self, menu: QMenu) -> None:
        menu.addAction(self.acts["prog_none"])
        for v in (0, 25, 50, 75, 100):
            menu.addAction(self.acts[f"prog_{v}"])

    def _icons_menu(self, menu: QMenu) -> None:
        for name, _excl, items in icons.ICON_GROUPS:
            sub = menu.addMenu(name)
            for urn, label in items:
                sub.addAction(icons.qicon("icon", urn), label, self._ed(lambda e, u=urn: e.toggle_icon(u)))
        menu.addSeparator()
        menu.addAction(self.acts["clear_icons"])

    def _build_toolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setObjectName("MainToolbar")
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        a = self.acts
        tb.addActions([a["new"], a["open"], a["save"]])
        tb.addSeparator()
        tb.addActions([a["undo"], a["redo"]])
        tb.addSeparator()
        for key in ("subtopic", "topic_after", "floating", "callout", "relationship", "boundary", "picture_topic"):
            tb.addAction(a[key])
        tb.addSeparator()
        for key in ("notes", "hyperlink"):
            tb.addAction(a[key])
        tb.addSeparator()
        tb.addAction(a["fit"])

    # ================================================================ editors / tabs
    def _add_editor(self, doc: MapDocument, untitled_name: str | None = None) -> MapEditor:
        ed = MapEditor(doc, self.theme_name, self.layout_mode,
                       box_subtopics=self.box_subtopics, connector_style=self.connector_style)
        if untitled_name:
            ed.untitled_name = untitled_name
        for act in self._map_actions:
            ed.addAction(act)
        ed.modifiedChanged.connect(lambda _m, e=ed: self._update_tab(e))
        ed.statusMessage.connect(lambda msg: self.statusBar().showMessage(msg, 6000))
        ed.zoomChanged.connect(lambda z: self.zoom_label.setText(f"{round(z * 100)}%"))
        ed.contextMenuRequested.connect(self._context_menu)
        ed.notesRequested.connect(self._focus_notes)
        ed.selectionChanged.connect(self._update_undo_text)
        i = self.tabs.addTab(ed, ed.display_name)
        self.tabs.setCurrentIndex(i)
        self._update_tab(ed)
        ed.view.setFocus()
        return ed

    def _pristine_tab(self) -> MapEditor | None:
        if self.tabs.count() != 1:
            return None
        ed = self.editor()
        if ed is not None and ed.doc.path is None and not ed.modified and not ed.history.undo_stack:
            return ed
        return None

    def _on_tab_changed(self, _index: int) -> None:
        ed = self.editor()
        self.notes.set_editor(ed)
        self.props.set_editor(ed)
        self.outline.set_editor(ed)
        if ed is not None:
            self.acts[f"layout_{ed.layout_mode}"].setChecked(True)
            self.acts[f"theme_{ed.theme.name}"].setChecked(True)
            self.acts[f"conn_{ed.connector_style}"].setChecked(True)
            self.acts["box_subtopics"].setChecked(ed.box_subtopics)
            self.zoom_label.setText(f"{round(ed.view.zoom() * 100)}%")
        self._update_title()
        self._update_undo_text()

    def _update_tab(self, ed: MapEditor) -> None:
        i = self.tabs.indexOf(ed)
        if i >= 0:
            self.tabs.setTabText(i, ed.display_name + (" *" if ed.modified else ""))
            self.tabs.setTabToolTip(i, ed.doc.path or "Not saved yet")
        self._update_title()
        self._update_undo_text()

    def _update_title(self) -> None:
        ed = self.editor()
        if ed is None:
            self.setWindowTitle(APP)
        else:
            self.setWindowTitle(f"{ed.display_name}{' *' if ed.modified else ''} — {APP}")

    def _update_undo_text(self) -> None:
        ed = self.editor()
        u = ed.history.undo_label() if ed else None
        r = ed.history.redo_label() if ed else None
        self.acts["undo"].setText(f"&Undo {u}" if u else "&Undo")
        self.acts["redo"].setText(f"&Redo {r}" if r else "&Redo")
        self.acts["undo"].setEnabled(bool(u))
        self.acts["redo"].setEnabled(bool(r))

    # ================================================================ file operations
    def new_map(self) -> None:
        self._add_editor(MapDocument.new("Central Topic"))

    def open_file(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open map", self.settings.value("lastDir", ""), OPEN_FILTER)
            if not path:
                return
        path = os.path.abspath(path)
        for i in range(self.tabs.count()):
            ed = self.tabs.widget(i)
            if isinstance(ed, MapEditor) and ed.doc.path and os.path.normcase(ed.doc.path) == os.path.normcase(path):
                self.tabs.setCurrentIndex(i)
                return
        ext = os.path.splitext(path)[1].lower()
        imported = None
        try:
            if ext == ".mm":
                doc = converters.from_freemind(path)
                imported = path
            elif ext == ".opml":
                doc = converters.from_opml(path)
                imported = path
            elif ext in (".md", ".txt", ".markdown"):
                with open(path, encoding="utf-8-sig") as fh:
                    doc = converters.from_outline_text(fh.read(), os.path.splitext(os.path.basename(path))[0])
                imported = path
            else:
                doc = MapDocument.load(path)
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.critical(self, APP, f"Could not open\n{path}\n\n{exc}")
            return
        self.settings.setValue("lastDir", os.path.dirname(path))
        pristine = self._pristine_tab()
        name = os.path.splitext(os.path.basename(imported))[0] + ".mmap" if imported else None
        self._add_editor(doc, untitled_name=name)
        if pristine is not None:
            self.tabs.removeTab(self.tabs.indexOf(pristine))
            pristine.deleteLater()
        if imported:
            self.statusBar().showMessage("Imported — use Save to store it as a MindManager map.", 8000)
        else:
            self._add_recent(path)

    def save(self, ed: MapEditor | None = None) -> bool:
        ed = ed or self.editor()
        if ed is None:
            return False
        self.notes.commit()
        ed.finish_inline(True)
        if not ed.doc.path:
            return self.save_as(ed)
        return self._write(ed, ed.doc.path)

    def save_as(self, ed: MapEditor | None = None) -> bool:
        ed = ed or self.editor()
        if ed is None:
            return False
        self.notes.commit()
        ed.finish_inline(True)
        start = ed.doc.path or os.path.join(self.settings.value("lastDir", ""), ed.display_name)
        path, _ = QFileDialog.getSaveFileName(self, "Save map as", start, "MindManager map (*.mmap)")
        if not path:
            return False
        if not path.lower().endswith(".mmap"):
            path += ".mmap"
        return self._write(ed, path)

    def _write(self, ed: MapEditor, path: str) -> bool:
        try:
            ed.doc.save(path, preview_png=ed.preview_png())
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.critical(self, APP, f"Could not save\n{path}\n\n{exc}")
            return False
        ed.mark_saved()
        self._update_tab(ed)
        self._add_recent(path)
        self.settings.setValue("lastDir", os.path.dirname(path))
        self.statusBar().showMessage(f"Saved {path}", 5000)
        return True

    def _maybe_save(self, ed: MapEditor) -> bool:
        if ed is self.editor():
            self.notes.commit()
        ed.finish_inline(True)
        if not ed.modified:
            return True
        self.tabs.setCurrentWidget(ed)
        r = QMessageBox.question(self, APP, f"Save changes to “{ed.display_name}”?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save(ed)
        return r == QMessageBox.Discard

    def close_tab(self, index: int) -> None:
        ed = self.tabs.widget(index)
        if not isinstance(ed, MapEditor) or not self._maybe_save(ed):
            return
        self.tabs.removeTab(self.tabs.indexOf(ed))
        ed.deleteLater()
        if self.tabs.count() == 0:
            self._on_tab_changed(-1)

    def closeEvent(self, event) -> None:
        for i in range(self.tabs.count()):
            ed = self.tabs.widget(i)
            if isinstance(ed, MapEditor) and not self._maybe_save(ed):
                event.ignore()
                return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        event.accept()

    def _add_recent(self, path: str) -> None:
        recent = [p for p in (self.settings.value("recent") or []) if isinstance(p, str)]
        recent = [path] + [p for p in recent if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.setValue("recent", recent[:12])

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        recent = [p for p in (self.settings.value("recent") or []) if isinstance(p, str)]
        for p in recent:
            act = self.recent_menu.addAction(p, lambda _c=False, path=p: self.open_file(path))
            act.setEnabled(os.path.exists(p))
        if not recent:
            self.recent_menu.addAction("(empty)").setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear list", lambda: self.settings.setValue("recent", []))

    # ================================================================ import / export
    def export(self, kind: str) -> None:
        ed = self.editor()
        if ed is None:
            return
        self.notes.commit()
        ed.finish_inline(True)
        filters = {"png": "PNG image (*.png)", "svg": "SVG image (*.svg)", "pdf": "PDF document (*.pdf)"}
        flt = filters.get(kind) or converters.EXPORTERS[kind][0]
        base = os.path.splitext(ed.doc.path or ed.display_name)[0]
        path, _ = QFileDialog.getSaveFileName(self, "Export", f"{base}.{kind}", flt)
        if not path:
            return
        try:
            if kind == "png":
                if not ed.export_png(path):
                    raise OSError("the image could not be written")
            elif kind == "svg":
                ed.export_svg(path)
            elif kind == "pdf":
                ed.export_pdf(path)
            elif kind == "html":
                ed.export_html(path)
            else:
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(converters.EXPORTERS[kind][1](ed.doc))
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.critical(self, APP, f"Export failed:\n{exc}")
            return
        self.statusBar().showMessage(f"Exported {path}", 6000)

    def print_map(self) -> None:
        ed = self.editor()
        if ed is None:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() == QPrintDialog.Accepted:
            ed.print_map(printer)

    # ================================================================ dialogs
    def edit_hyperlink(self) -> None:
        ed = self.editor()
        t = ed.current_topic() if ed else None
        if t is None:
            return
        url, ok = QInputDialog.getText(self, "Hyperlink", "URL, file path or #topic (empty removes the link):",
                                       text=t.hyperlink or "")
        if ok:
            ed.set_attr("Hyperlink", "hyperlink", url.strip() or None)

    def edit_tags(self) -> None:
        ed = self.editor()
        t = ed.current_topic() if ed else None
        if t is None:
            return
        text, ok = QInputDialog.getText(self, "Tags", "Comma separated tags:", text=", ".join(t.labels))
        if ok:
            ed.set_attr("Tags", "labels", [x.strip() for x in text.split(",") if x.strip()])

    def insert_image(self) -> None:
        ed = self.editor()
        if ed is None or not ed.selection:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "", "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if path:
            ed.insert_image(path)

    def insert_picture_topic(self) -> None:
        ed = self.editor()
        if ed is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Picture topic", self.settings.value("lastImageDir", ""),
                                              "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if path:
            self.settings.setValue("lastImageDir", os.path.dirname(path))
            ed.insert_picture_topic(path)

    def add_attachment(self) -> None:
        ed = self.editor()
        if ed is None or not ed.selection:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Attach file")
        if path:
            ed.add_attachment(path)

    def choose_color(self, attr: str, title: str) -> None:
        ed = self.editor()
        t = ed.current_topic() if ed else None
        if t is None:
            return
        c = QColorDialog.getColor(QColor(getattr(t, attr) or "#ffffff"), self, title)
        if c.isValid():
            ed.set_attr(title, attr, c.name())

    def choose_font(self) -> None:
        ed = self.editor()
        t = ed.current_topic() if ed else None
        if t is None:
            return
        from PySide6.QtGui import QFont
        ok, font = QFontDialog.getFont(ed.effective_font(t) or QFont(), self, "Topic font")
        if isinstance(ok, type(font)) and not isinstance(font, bool):  # PySide signature variants
            ok, font = font, ok
        if not ok:
            return

        def fn(x):
            x.font_name = font.family()
            x.font_size = font.pointSizeF()
            x.bold = font.bold()
            x.italic = font.italic()
            x.underline = font.underline()
            x.strikethrough = font.strikeOut()

        ed._apply("Font", fn)

    def _focus_notes(self) -> None:
        self.dock_notes.show()
        self.dock_notes.raise_()
        self.notes.focus_editor()

    def show_shortcuts(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard shortcuts")
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setHtml(SHORTCUTS_HTML)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(620, 640)
        dlg.exec()

    def show_about(self) -> None:
        QMessageBox.about(self, f"About {APP}", (
            f"<h3>{APP} {__version__}</h3>"
            "<p>An open-source mind map editor that reads and writes MindManager "
            "<code>.mmap</code> files.</p>"
            "<p>Released under the MIT License.</p>"
            "<p>MindManager is a trademark of its respective owner. This project is "
            "independent and not affiliated with or endorsed by it.</p>"))

    # ================================================================ view settings
    def set_layout(self, mode: str) -> None:
        self.layout_mode = mode
        self.settings.setValue("layout", mode)
        ed = self.editor()
        if ed is not None:
            ed.set_layout_mode(mode)

    def set_theme(self, name: str) -> None:
        self.theme_name = name
        self.settings.setValue("theme", name)
        ed = self.editor()
        if ed is not None:
            ed.set_theme(name)

    def set_connector_style(self, style: str) -> None:
        self.connector_style = style
        self.settings.setValue("connectorStyle", style)
        ed = self.editor()
        if ed is not None:
            ed.set_connector_style(style)

    def set_box_subtopics(self, on: bool) -> None:
        self.box_subtopics = bool(on)
        self.settings.setValue("boxSubtopics", self.box_subtopics)
        ed = self.editor()
        if ed is not None:
            ed.set_box_subtopics(self.box_subtopics)

    # ================================================================ context menu
    def _context_menu(self, pos, kind: str) -> None:
        a = self.acts
        m = QMenu(self)
        if kind == "topic":
            m.addActions([a["subtopic"], a["topic_after"], a["topic_before"], a["parent"], a["callout"]])
            m.addSeparator()
            m.addActions([a["edit_text"], a["notes"], a["hyperlink"], a["picture_topic"], a["image"],
                          a["attachment"], a["tags"]])
            m.addSeparator()
            self._priority_menu(m.addMenu("Priority"))
            self._progress_menu(m.addMenu("Progress"))
            self._icons_menu(m.addMenu("Icons"))
            fm = m.addMenu("Format")
            fm.addActions([a["bold"], a["italic"], a["underline"], a["strike"], a["font"]])
            fm.addSeparator()
            fm.addActions([a["fill"], a["line"], a["textcolor"]])
            self._shape_menu(fm.addMenu("Shape"))
            fm.addAction(a["clear_format"])
            ed = self.editor()
            t = ed.current_topic() if ed else None
            if t is not None and t.image_uri:
                fm.addActions([a["img_larger"], a["img_smaller"]])
            m.addSeparator()
            m.addActions([a["cut"], a["copy"], a["paste"], a["paste_into"], a["delete"]])
            m.addSeparator()
            m.addActions([a["toggle"], a["expand_branch"], a["focus_branch"], a["boundary"], a["relationship"]])
            s = m.addMenu("Sort subtopics")
            s.addActions([a["sort_az"], a["sort_za"], a["sort_prio"], a["sort_due"]])
        elif kind == "relationship":
            ed = self.editor()
            has_label = bool(ed.relationship_label()) if ed is not None else False
            m.addAction("Edit label" if has_label else "Add label",
                        self._ed(lambda e: e.edit_relationship_label()))
            if has_label:
                m.addAction("Remove label",
                            self._ed(lambda e: e.set_relationship_label(e.selected_rel, "")))
            m.addSeparator()
            self._rel_shape_menu(m.addMenu("Line shape"))
            m.addAction("Reset shape", self._ed(lambda e: e.reset_relationship_shape()))
            m.addSeparator()
            m.addAction(a["delete"])
        else:
            ed = self.editor()
            m.addAction("New floating topic here", self._ed(lambda e: e.add_floating_at(e.last_context_pos)))
            m.addAction(a["paste"])
            m.addSeparator()
            m.addActions([a["fit"], a["center"], a["expand_all"], a["collapse_all"]])
            if ed is not None and ed.focus_root:
                m.addAction(a["whole_map"])
            m.addSeparator()
            m.addAction(a["relationship"])
            lm = m.addMenu("Layout")
            for key in LAYOUTS:
                lm.addAction(a[f"layout_{key}"])
            self._lines_menu(m.addMenu("Branch lines"))
            m.addAction(a["box_subtopics"])
        m.exec(pos)

    # ================================================================ drag & drop files
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if not path:
                continue
            ext = os.path.splitext(path)[1].lower()
            if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp") and self.editor():
                self.editor().insert_picture_topic(path)   # an image file becomes a picture topic
            else:
                self.open_file(path)
        event.acceptProposedAction()


def run(argv: list[str]) -> int:
    if sys.platform == "win32":
        try:  # give the app its own taskbar identity (and icon) on Windows
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OpenMMap.Editor")
        except Exception:
            pass
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    app.setOrganizationName(APP)
    app.setStyle("Fusion")
    app.setWindowIcon(icons.app_icon())
    win = MainWindow()
    for arg in argv[1:]:
        if os.path.exists(arg):
            win.open_file(arg)
    if win.tabs.count() == 0:
        win.new_map()
    win.show()
    return app.exec()
