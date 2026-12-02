"""Headless smoke tests for the PySide6 GUI (runs with the offscreen platform)."""
import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from openmmap import MapDocument  # noqa: E402
from openmmap.gui.editor import MapEditor  # noqa: E402
from openmmap.gui.main_window import MainWindow  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "..", "examples", "Sample.mmap")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeClipboard:
    """Qt's headless 'offscreen' platform crashes at exit after clipboard use
    (a Qt bug, reproducible without this project), so tests use a stand-in."""

    def __init__(self):
        self.md = None

    def setMimeData(self, md):
        self.md = md

    def mimeData(self):
        return self.md


@pytest.fixture(autouse=True)
def fake_clipboard(monkeypatch):
    cb = FakeClipboard()
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: cb))
    return cb


@pytest.fixture
def sample_path(tmp_path):
    if not os.path.exists(SAMPLE):
        import runpy
        runpy.run_path(os.path.join(HERE, "..", "examples", "make_sample.py"), run_name="__main__")
    return SAMPLE


def test_editor_commands(app, sample_path, tmp_path):
    doc = MapDocument.load(sample_path)
    ed = MapEditor(doc)
    root = doc.root.oid
    n_before = len(list(doc.all_topics()))

    # add subtopic / sibling / parent / callout / floating
    ed.select([root])
    ed.add_subtopic()
    assert ed.inline_active()
    ed.scene.inline.setPlainText("New main")
    ed.finish_inline(True)
    new = ed.doc.topic(ed.current)
    assert new.text == "New main" and new.is_main
    ed.add_sibling(True)
    ed.finish_inline(False)
    ed.add_parent()
    ed.finish_inline(False)
    ed.add_callout()
    ed.finish_inline(False)
    ed.add_floating_at(QPointF(400, -300))
    ed.finish_inline(False)
    assert len(list(ed.doc.all_topics())) == n_before + 5

    # undo everything, redo once
    while ed.history.undo_stack:
        ed.undo()
    assert len(list(ed.doc.all_topics())) == n_before
    assert not ed.modified
    ed.redo()
    assert ed.modified

    # formatting on several topics
    mains = [t.oid for t in ed.doc.root.children[:2]]
    ed.select(mains)
    ed.toggle_font_flag("italic")
    assert all(ed.doc.topic(o).italic for o in mains)
    ed.set_attr("Priority", "priority", 3)
    ed.toggle_icon("urn:mindjet:GreenFlag")
    ed.toggle_icon("urn:mindjet:BlueFlag")      # exclusive group replaces the green flag
    t = ed.doc.topic(mains[0])
    assert t.priority == 3 and "urn:mindjet:BlueFlag" in t.icons and "urn:mindjet:GreenFlag" not in t.icons

    # move, collapse, sort, relationships, boundary
    sub = ed.doc.topic(mains[0]).children[0].oid
    ed.select([sub])
    ed.move_sibling(1)
    ed.toggle_collapse([mains[0]])
    assert ed.doc.topic(mains[0]).collapsed
    ed.show_levels(None)
    assert not ed.doc.topic(mains[0]).collapsed
    ed.select([mains[0], mains[1]])
    ed.start_relationship()
    ed.toggle_boundary()

    # drag & drop: subtopic onto another main topic, then onto empty canvas (floating)
    target = ed.doc.root.children[2].oid
    ed._perform_drop([sub], ("topic", target, "child"), QPointF(0, 0), QPointF(0, 0))
    assert ed.doc.topic(sub).parent.oid == target
    ed._perform_drop([sub], ("float", None, None), QPointF(500, 500), QPointF(100, 100))
    assert ed.doc.topic(sub).kind == "floating"
    # main topic to the other side
    m = ed.doc.root.children[0].oid
    ed._perform_drop([m], ("side", -1, 0.0), QPointF(-300, 0), QPointF(0, 0))
    assert ed.doc.main_sides()[m] == -1

    # clipboard
    ed.select([target])
    ed.copy()
    ed.select([root])
    ed.paste()
    assert len(ed.selection) == 1 and ed.doc.topic(ed.selection[0]).text == ed.doc.topic(target).text

    # search & navigation
    assert ed.search("mobile") >= 1
    ed.find_next()
    assert "mobile" in ed.doc.topic(ed.current).text.lower()
    ed.navigate("left")
    ed.navigate("right")

    # every layout and theme renders
    for mode in ("map", "right", "org", "tree"):
        ed.set_layout_mode(mode)
        assert not ed.render_image(0.5).isNull()
    for name in ("Classic", "Dark", "Monochrome", "Colorful"):
        ed.set_theme(name)
    ed.focus_branch()
    ed.show_whole_map()

    # exports
    ed.export_png(str(tmp_path / "m.png"))
    ed.export_svg(str(tmp_path / "m.svg"))
    ed.export_pdf(str(tmp_path / "m.pdf"))
    for f in ("m.png", "m.svg", "m.pdf"):
        assert (tmp_path / f).stat().st_size > 500

    # save & reload keeps the edits
    out = tmp_path / "saved.mmap"
    ed.doc.save(str(out), preview_png=ed.preview_png())
    with zipfile.ZipFile(out) as z:
        assert "Preview.png" in z.namelist()
    again = MapDocument.load(str(out))
    assert len(list(again.all_topics())) == len(list(ed.doc.all_topics()))
    assert len(again.relationships) == len(ed.doc.relationships)


def test_keyboard(app, sample_path):
    ed = MapEditor(MapDocument.load(sample_path))
    ed.select([ed.doc.root.children[0].oid])
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_X, Qt.NoModifier, "X")
    assert ed.handle_key(ev)                 # typing starts editing with that character
    assert ed.scene.inline.toPlainText() == "X"
    ed.finish_inline(True)
    assert ed.doc.topic(ed.current).text == "X"
    ed.handle_key(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
    assert ed.doc.topic(ed.current).parent.text == "X"


def _mouse(view, kind, scene_pos, buttons):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    pos = QPointF(view.mapFromScene(scene_pos))
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    ev = QMouseEvent(kind, pos, QPointF(view.mapToGlobal(pos.toPoint())), button, buttons, Qt.NoModifier)
    QApplication.sendEvent(view.viewport(), ev)
    QApplication.processEvents()


def _click_plus(ed, oid, double=False):
    from PySide6.QtCore import QEvent
    item = ed.scene.topic_items[oid]
    assert not item.plus_visible()
    _mouse(ed.view, QEvent.MouseMove, item.mapToScene(item.node.rect.translated(-item.node.x, -item.node.y).center()),
           Qt.NoButton)
    assert item.hover and item.plus_visible(), "hovering a topic shows the + button"
    plus = item.mapToScene(item.plus_rect().center())
    _mouse(ed.view, QEvent.MouseMove, plus, Qt.NoButton)
    assert item.hover and item.plus_hot, "the + stays visible while moving onto it"
    _mouse(ed.view, QEvent.MouseButtonPress, plus, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, plus, Qt.NoButton)
    if double:
        _mouse(ed.view, QEvent.MouseButtonDblClick, plus, Qt.LeftButton)
        _mouse(ed.view, QEvent.MouseButtonRelease, plus, Qt.NoButton)


@pytest.mark.parametrize("layout", ["map", "right", "org", "tree"])
def test_hover_plus_adds_subtopic(app, sample_path, layout):
    ed = MapEditor(MapDocument.load(sample_path), layout=layout)
    ed.resize(1600, 1000)
    ed.show()
    QApplication.processEvents()
    doc = ed.doc
    floating_before = len(doc.root.floating)
    for text in ("Competitor scan", "Design", doc.root.text):
        target = next(t for t in doc.all_topics() if t.text == text)
        oid, n_children = target.oid, len(target.children)
        ed.center_root() if target.is_central else ed.ensure_visible(oid)
        QApplication.processEvents()
        _click_plus(ed, oid, double=(text == "Design"))
        parent = ed.doc.topic(oid)
        assert len(parent.children) == n_children + 1, f"+ on {text!r} adds one subtopic"
        new = ed.doc.topic(ed.current)
        assert new.parent.oid == oid
        assert ed.inline_active(), "the new subtopic opens for typing"
        ed.scene.inline.setPlainText(f"child of {text}")
        ed.finish_inline(True)
        assert ed.doc.topic(new.oid).text == f"child of {text}"
    assert len(ed.doc.root.floating) == floating_before, "double-clicking + must not create a floating topic"
    ed.close()


def test_main_window(app, sample_path, tmp_path):
    win = MainWindow()
    win.open_file(sample_path)
    assert win.tabs.count() == 1
    ed = win.editor()
    win.outline.rebuild()
    assert win.outline.topLevelItemCount() >= 1
    ed.select([ed.doc.root.children[0].oid])
    win.notes.text.setHtml("<p>Hello <b>notes</b></p>")
    win.notes.commit()
    assert "notes" in ed.doc.topic(ed.current).notes_plain
    win.props.refresh()
    win.acts["topic_after"].trigger()
    ed.finish_inline(False)
    win.acts["undo"].trigger()
    assert win._write(ed, str(tmp_path / "w.mmap"))
    assert not ed.modified
    win.new_map()
    assert win.tabs.count() == 2
    for i in range(win.tabs.count()):
        win.tabs.widget(i).history.mark_saved()
    win.close()
