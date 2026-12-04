"""Headless smoke tests for the PySide6 GUI (runs with the offscreen platform)."""
import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QKeyEvent  # noqa: E402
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
def isolated_settings(tmp_path):
    """Keep the tests off the user's own OpenMMap settings (window layout, recent
    files), and start every test from the default window layout."""
    from PySide6.QtCore import QSettings
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path / "settings"))
    yield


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
    assert ed.selected_rel == ed.doc.relationships[-1].oid
    ed.select([mains[0], mains[1]])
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


def _open(layout="map", **kw):
    ed = MapEditor(MapDocument.load(SAMPLE), layout=layout, **kw)
    ed.resize(1600, 1000)
    ed.show()
    QApplication.processEvents()
    return ed


def _find(doc, text):
    return next(t for t in doc.all_topics() if t.text == text)


def _hover_click(ed, oid, side):
    from PySide6.QtCore import QEvent
    ed.ensure_visible(oid)
    QApplication.processEvents()
    item = ed.scene.topic_items[oid]
    _mouse(ed.view, QEvent.MouseMove, item.mapToScene(QPointF(item.node.w / 2, item.node.h / 2)), Qt.NoButton)
    assert item.plus_visible(), "hovering shows the + buttons"
    pos = item.mapToScene(item.plus_rect(side).center())
    _mouse(ed.view, QEvent.MouseMove, pos, Qt.NoButton)
    assert item.plus_hot == side
    _mouse(ed.view, QEvent.MouseButtonPress, pos, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, pos, Qt.NoButton)
    assert ed.inline_active()
    ed.finish_inline(False)
    return ed.doc.topic(ed.current)


def test_plus_on_four_sides_map(app, sample_path):
    ed = _open("map")
    doc = ed.doc
    t = _find(doc, "Prototype")                    # right-side subtopic of "Design"
    parent_oid, idx = t.parent.oid, t.index_in_parent()
    item = ed.scene.topic_items[t.oid]
    assert set(item.plus_sides()) == {"top", "right", "bottom", "left"}
    r = item.plus_rect("right")
    assert r.left() > item.node.w and item.plus_rect("left").right() < 0
    assert item.plus_rect("top").bottom() < item.node.h / 2 < item.plus_rect("bottom").top()

    new = _hover_click(ed, t.oid, "top")           # sibling above
    assert new.parent.oid == parent_oid and new.index_in_parent() == idx
    new = _hover_click(ed, t.oid, "bottom")        # sibling below
    assert new.parent.oid == parent_oid and new.index_in_parent() == doc.topic(t.oid).index_in_parent() + 1
    new = _hover_click(ed, t.oid, "right")         # subtopic
    assert new.parent.oid == t.oid
    new = _hover_click(ed, t.oid, "left")          # parent, between it and its old parent
    assert doc.topic(t.oid).parent.oid == new.oid and new.parent.oid == parent_oid

    # a left-side main topic: children grow to the left
    left_main = next(m for m in doc.root.children if doc.main_sides()[m.oid] < 0)
    new = _hover_click(ed, left_main.oid, "left")
    assert new.parent.oid == left_main.oid
    new = _hover_click(ed, left_main.oid, "right")
    assert doc.topic(left_main.oid).parent.oid == new.oid and new.is_main
    assert doc.main_sides()[new.oid] < 0, "the new parent stays on the left side"

    # central topic: left / right add a main topic on that side
    n_main = len(doc.root.children)
    new = _hover_click(ed, doc.root.oid, "left")
    assert new.is_main and doc.main_sides()[new.oid] < 0
    new = _hover_click(ed, doc.root.oid, "right")
    assert new.is_main and doc.main_sides()[new.oid] > 0
    new = _hover_click(ed, doc.root.oid, "top")
    assert new.is_main
    assert len(doc.root.children) == n_main + 3
    ed.close()


def test_plus_on_four_sides_org(app, sample_path):
    ed = _open("org")
    doc = ed.doc
    t = _find(doc, "Design")                        # a main topic: siblings sit side by side
    idx = t.index_in_parent()
    new = _hover_click(ed, t.oid, "left")
    assert new.parent.is_central and new.index_in_parent() == idx
    new = _hover_click(ed, t.oid, "right")
    assert new.parent.is_central and new.index_in_parent() == doc.topic(t.oid).index_in_parent() + 1
    new = _hover_click(ed, t.oid, "bottom")
    assert new.parent.oid == t.oid
    new = _hover_click(ed, t.oid, "top")
    assert doc.topic(t.oid).parent.oid == new.oid
    ed.close()


def test_collapse_button_on_the_line(app, sample_path):
    from PySide6.QtCore import QEvent
    ed = _open("map")
    t = _find(ed.doc, "Design")
    item = ed.scene.topic_items[t.oid]
    tr = item.toggle_rect()
    assert tr is not None
    side = ed.doc.main_sides()[t.oid]
    # it sits on the branch line, outside the topic box, and is drawn without hovering
    assert (tr.left() > item.node.w) if side > 0 else (tr.right() < 0)
    assert abs(tr.center().y() - item.node.anchor_y) < 0.01
    assert not item.hover
    ed.ensure_visible(t.oid)
    QApplication.processEvents()
    pos = item.mapToScene(tr.center())
    _mouse(ed.view, QEvent.MouseButtonPress, pos, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, pos, Qt.NoButton)
    assert ed.doc.topic(t.oid).collapsed
    item = ed.scene.topic_items[t.oid]
    assert item.toggle_rect() is not None, "a collapsed topic keeps its button (showing the count)"
    ed.close()


def test_connector_styles_and_boxed_subtopics(app, sample_path):
    from PySide6.QtGui import QPainterPath
    from openmmap.gui.items import connector_path

    ed = _open("map")
    curved = {(p.oid, c.oid): connector_path(p, c, k, "curved") for p, c, k in ed.layout.connectors if k == "h"}
    assert any(any(path.elementAt(i).type == QPainterPath.CurveToElement for i in range(path.elementCount()))
               for path in curved.values())
    for mode in ("map", "org", "tree"):
        ed.set_layout_mode(mode)
        ed.set_connector_style("angled")
        for p, c, k in ed.layout.connectors:
            if k == "callout":
                continue
            path = connector_path(p, c, k, "angled")
            pts = [path.elementAt(i) for i in range(path.elementCount())]
            assert all(e.type in (QPainterPath.MoveToElement, QPainterPath.LineToElement) for e in pts)
            # every segment is horizontal or vertical: sharp right-angled corners
            for a, b in zip(pts, pts[1:]):
                assert abs(a.x - b.x) < 1e-6 or abs(a.y - b.y) < 1e-6, (mode, p.text, c.text)
        assert not ed.render_image(0.5).isNull()
    ed.set_layout_mode("map")
    ed.set_connector_style("straight")
    for p, c, k in ed.layout.connectors:
        if k == "h":
            assert connector_path(p, c, k, "straight").elementCount() == 2

    sub = _find(ed.doc, "Prototype")
    assert ed.layout.by_oid[sub.oid].style.shape == "Line"
    ed.set_box_subtopics(True)
    assert ed.layout.by_oid[sub.oid].style.shape == "RoundedRectangle"
    assert ed.layout.by_oid[sub.oid].style.fill is not None
    ed.set_box_subtopics(False)
    assert ed.layout.by_oid[sub.oid].style.shape == "Line"
    assert not ed.modified, "display options do not change the map"
    ed.close()


def test_screenshot_becomes_picture_topic(app, sample_path, tmp_path, fake_clipboard):
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QImage

    ed = _open("map")
    target = _find(ed.doc, "Design")
    shot = QImage(800, 450, QImage.Format_RGB32)
    shot.fill(QColor("#3366cc"))
    md = QMimeData()
    md.setImageData(shot)
    fake_clipboard.setMimeData(md)

    ed.select([target.oid])
    n = len(target.children)
    ed.paste()
    pic = ed.doc.topic(ed.current)
    assert pic.parent.oid == target.oid and len(ed.doc.topic(target.oid).children) == n + 1
    assert pic.text == "" and pic.image_uri
    node = ed.layout.by_oid[pic.oid]
    assert node.image_only and node.style.shape == "None", "shown as the picture itself, without a box"
    assert abs(node.image_rect.width() - 360) < 1 and abs(node.w - node.image_rect.width()) < 1
    assert not ed.inline_active()

    ed.set_image_width(500)
    node = ed.layout.by_oid[pic.oid]
    assert abs(node.image_rect.width() - 500) < 1 and abs(node.image_rect.height() - 281.25) < 1
    ed.scale_images(0.8)
    assert abs(ed.layout.by_oid[pic.oid].image_rect.width() - 400) < 1

    # Ctrl+Shift+V puts the image inside the selected topic instead
    ed.select([target.oid])
    ed.paste_image_into_topic()
    assert ed.doc.topic(target.oid).image_uri and not ed.layout.by_oid[target.oid].image_only

    out = tmp_path / "pic.mmap"
    ed.doc.save(str(out))
    again = MapDocument.load(str(out))
    p2 = again.topic(pic.oid)
    assert p2.image_uri and again.get_part(p2.image_uri) and p2.image_size == (400.0, 225.0)
    ed.close()


def test_relationship_drawing(app, sample_path):
    from PySide6.QtCore import QEvent
    ed = _open("map")
    doc = ed.doc
    a, b = _find(doc, "Design"), _find(doc, "Marketing")
    n = len(doc.relationships)
    ed.clear_selection()
    ed.start_relationship()                         # nothing selected: pick the source first
    assert ed.pending_relationship == ed.PICK_SOURCE
    for oid in (a.oid, b.oid):
        ed.ensure_visible(oid)
        QApplication.processEvents()
        item = ed.scene.topic_items[oid]
        pos = item.mapToScene(QPointF(item.node.w / 2, item.node.h / 2))
        _mouse(ed.view, QEvent.MouseMove, pos, Qt.NoButton)
        if oid == b.oid:
            assert ed.scene._rel_preview is not None, "a dashed line follows the pointer"
            assert not item.plus_visible(), "no + buttons while drawing a relationship"
        _mouse(ed.view, QEvent.MouseButtonPress, pos, Qt.LeftButton)
        _mouse(ed.view, QEvent.MouseButtonRelease, pos, Qt.NoButton)
    assert len(doc.relationships) == n + 1
    rel = doc.relationships[-1]
    assert (rel.source, rel.target) == (a.oid, b.oid)
    assert ed.pending_relationship is None and ed.scene._rel_preview is None
    assert ed.selected_rel == rel.oid
    item = ed.scene.rel_items[rel.oid]
    from openmmap.gui.items import relationship_pen
    assert relationship_pen(item.color).style() == Qt.CustomDashLine

    ed.select([a.oid])                              # one selected: Esc cancels
    ed.start_relationship()
    assert ed.pending_relationship == a.oid
    ed.handle_key(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert ed.pending_relationship is None
    ed.close()


def test_mindmanager_pictures_are_drawn(app):
    """Pictures saved by MindManager (<ap:OneImage>, size in mm) used to show as empty boxes."""
    import io
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from openmmap.ns import MM

    img = QImage(148, 39, QImage.Format_RGB32)
    img.fill(QColor("#e05a47"))
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    pic = ('<ap:Topic OId="{oid}"><ap:OneImage><ap:Image><ap:ImageData ImageType="urn:mindjet:PngImage">'
           '<cor:Uri>mmarch://bin/{name}</cor:Uri></ap:ImageData><ap:ImageSize Width="{w}" Height="{h}"/>'
           '</ap:Image></ap:OneImage><ap:Text PlainText=""/></ap:Topic>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?><ap:Map '
           'xmlns:ap="http://schemas.mindjet.com/MindManager/Application/2003" '
           'xmlns:cor="http://schemas.mindjet.com/MindManager/Core/2003"><ap:OneTopic><ap:Topic OId="C">'
           '<ap:SubTopics>' + pic.format(oid="P", name="A.bin", w=39.158, h=10.319)
           + pic.format(oid="Q", name="B.bin", w=20, h=10)
           + '</ap:SubTopics><ap:Text PlainText="Root"/></ap:Topic></ap:OneTopic></ap:Map>')
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("Document.xml", xml)
        z.writestr("bin/A.bin", bytes(buf.data()))
        z.writestr("bin/B.bin", b"not a picture Qt can read")
    ed = MapEditor(MapDocument.from_bytes(raw.getvalue()))
    ed.resize(1200, 800)
    ed.show()
    QApplication.processEvents()
    good = ed.layout.by_oid["P"]
    assert good.pixmap is not None and good.image_only
    assert abs(good.image_rect.width() - 148) < 0.5 and abs(good.image_rect.height() - 39) < 0.5
    bad = ed.layout.by_oid["Q"]
    assert bad.pixmap is not None, "an unreadable picture gets a placeholder, not an empty box"
    assert abs(bad.image_rect.width() - 20 * MM) < 0.5
    ed.close()


def _rel_between(ed, a_text, b_text):
    a, b = _find(ed.doc, a_text), _find(ed.doc, b_text)
    with ed.change("Insert relationship"):
        ed.doc.add_relationship(a, b)
    oid = ed.doc.relationships[-1].oid
    ed.select_relationship(oid)
    return oid


def _free_point_on(ed, item):
    """A point on the relationship line that is not covered by a topic."""
    for i in range(20, 81, 5):
        p = item.path().pointAtPercent(i / 100)
        if ed.view._hit(ed.view.mapFromScene(p)) is None:
            return p
    raise AssertionError("no free point on the relationship line")


def test_relationship_line_style_and_reshaping(app, sample_path):
    from PySide6.QtCore import QEvent
    ed = _open("map")
    oid = _rel_between(ed, "Customer interviews", "Backend API")
    rel = lambda: ed.doc.relationship(oid)          # noqa: E731
    item = lambda: ed.scene.rel_items[oid]          # noqa: E731
    assert item().style == "curved" and item().path().elementCount() == 4

    # follows View > Branch lines unless the relationship has its own shape
    def right_angles(path):
        return all(abs(path.elementAt(i).x - path.elementAt(i + 1).x) < 0.01
                   or abs(path.elementAt(i).y - path.elementAt(i + 1).y) < 0.01
                   for i in range(path.elementCount() - 1))

    ed.set_connector_style("angled")
    assert item().style == "angled" and item().path().elementCount() >= 3
    assert right_angles(item().path()), "an angled relationship uses right angles only"
    with ed.change("odd control points"):            # also with control points made for a curve
        ed.doc.relationship(oid).set_controls((-300.0, 5.0), (-120.0, 400.0))
    assert right_angles(item().path())
    ed.undo()
    ed.set_connector_style("straight")
    assert item().style == "straight" and item().path().elementCount() == 2
    with ed.change("odd control points"):
        ed.doc.relationship(oid).set_controls((-300.0, 5.0), (-120.0, 400.0))
    it = item()
    for i in (0, 1):                               # the line runs between its end handles
        e, h = it.path().elementAt(i), it.handle_pos("end", i)
        assert abs(e.x - h.x()) < 0.01 and abs(e.y - h.y()) < 0.01
    assert it.handle_pos("ctrl", 0) is None, "a straight line has nothing to bend"
    ed.undo()
    ed.select_relationship(oid)
    ed.set_relationship_line_shape("curved")
    assert rel().line_shape == "curved" and item().style == "curved"
    ed.set_relationship_line_shape(None)
    assert item().style == "straight"
    ed.set_connector_style("curved")
    ed.select_relationship(oid)

    # drag the first handle
    assert rel().control(0) is None
    it = item()
    start, src_c = it.handle_pos("ctrl", 0), it.src.center()
    _mouse(ed.view, QEvent.MouseMove, start, Qt.NoButton)
    _mouse(ed.view, QEvent.MouseButtonPress, start, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, start + QPointF(10, 30), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, start + QPointF(0, 60), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, start + QPointF(0, 60), Qt.NoButton)
    c0 = rel().control(0)
    want = start + QPointF(0, 60) - src_c
    assert c0 is not None and abs(c0[0] - want.x()) < 2 and abs(c0[1] - want.y()) < 2
    assert ed.selected_rel == oid and item().selected, "still selected after reshaping"

    # drag the line itself: it bends, both control points move together
    it = item()
    before = it.control_offsets()
    p = _free_point_on(ed, it)
    _mouse(ed.view, QEvent.MouseButtonPress, p, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, p + QPointF(0, 20), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, p + QPointF(0, 45), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, p + QPointF(0, 45), Qt.NoButton)
    after = (rel().control(0), rel().control(1))
    for (bx, by), (ax, ay) in zip(before, after):
        assert abs(ax - bx) < 2 and abs((ay - by) - 60) < 3      # 45 * 4/3

    # drag the target end to another part of its topic: it stays on the outline
    it = item()
    dst = it.dst
    start = it.handle_pos("end", 1)
    goal = QPointF(dst.right() + 30, dst.center().y() + 3)     # right of the topic, near its middle
    _mouse(ed.view, QEvent.MouseButtonPress, start, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, start + QPointF(5, 5), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseMove, goal, Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, goal, Qt.NoButton)
    e1 = rel().end_point(1)
    assert e1 is not None and abs(e1[0] - (dst.width() / 2 + 4)) < 1 and abs(e1[1]) < 1,         "snapped to the middle of the right side"
    it = item()
    last = it.path().elementAt(it.path().elementCount() - 1)
    assert abs(last.x - (dst.right() + 4)) < 1 and abs(last.y - dst.center().y()) < 1
    assert rel().control(0) is not None, "moving an end keeps the shape"
    for style in ("angled", "straight"):           # a pinned end holds in every line style
        ed.set_connector_style(style)
        it = item()
        h = it.handle_pos("end", 1)
        assert abs(h.x() - (dst.right() + 4)) < 1 and abs(h.y() - dst.center().y()) < 1
    ed.set_connector_style("curved")
    ed.select_relationship(oid)

    ed.reset_relationship_shape()
    assert rel().control(0) is None and rel().control(1) is None and rel().end_point(1) is None
    ed.undo()
    assert ed.doc.relationship(oid).control(0) is not None and ed.doc.relationship(oid).end_point(1)
    ed.close()


def test_boundary_around_selected_subtopics(app, sample_path):
    from PySide6.QtWidgets import QGraphicsPathItem
    from openmmap.gui.canvas import boundary_groups

    ed = _open("map")
    design = _find(ed.doc, "Design")
    ux, visual, proto = (c.oid for c in design.children)
    ed.select([ux, proto])
    ed.toggle_boundary()
    kids = [ed.doc.topic(o) for o in (ux, visual, proto)]
    gid = kids[0].boundary_group
    assert gid and all(t.has_boundary and t.boundary_group == gid for t in kids), \
        "one boundary around the selected subtopics and the one between them"
    assert not ed.doc.topic(design.oid).has_boundary
    group = next(g for g in boundary_groups(ed.layout.nodes) if g[0].topic.boundary_group == gid)
    assert {n.oid for n in group} == {ux, visual, proto}
    frames = [it for it in ed.scene.items() if type(it) is QGraphicsPathItem and it.zValue() == -3]
    frame = next(f for f in frames if f.boundingRect().contains(ed.layout.by_oid[ux].rect))
    for o in (visual, proto):
        assert frame.boundingRect().contains(ed.layout.by_oid[o].rect)
    assert not frame.boundingRect().contains(ed.layout.by_oid[design.oid].rect)

    ed.select([visual])                     # removing it from one member removes the shared boundary
    ed.toggle_boundary()
    assert not any(ed.doc.topic(o).has_boundary for o in (ux, visual, proto))

    ed.select([_find(ed.doc, "Research").oid])   # a single topic keeps its own boundary
    ed.toggle_boundary()
    research = _find(ed.doc, "Research")
    assert research.has_boundary and research.boundary_group is None

    a, b = _find(ed.doc, "UX flows").oid, _find(ed.doc, "Launch event").oid
    ed.select([a, b])                       # different parents: a boundary each
    ed.toggle_boundary()
    assert all(ed.doc.topic(o).has_boundary and ed.doc.topic(o).boundary_group is None for o in (a, b))
    ed.close()


def test_pdf_text_keeps_its_size(app, sample_path, tmp_path):
    """PDF/print/SVG devices have their own DPI; text used to come out too big and was cut off."""
    from PySide6.QtGui import QFont, QImage, QPainter
    from openmmap.gui.items import _screen_dpi, device_font

    img = QImage(10, 10, QImage.Format_ARGB32)
    img.setDotsPerMeterX(round(144 / 0.0254))
    img.setDotsPerMeterY(round(144 / 0.0254))
    p = QPainter(img)
    f = QFont("Segoe UI")
    f.setPointSizeF(12)
    assert device_font(f, p).pointSizeF() == pytest.approx(12 * _screen_dpi() / 144, abs=0.01)
    p.end()

    # the whole map drawn on a 192-DPI device must look like it does at screen DPI
    from PySide6.QtCore import QRectF
    ed = _open("map")
    src = ed.scene.content_rect()

    def render(dpi):
        im = QImage(int(src.width()), int(src.height()), QImage.Format_ARGB32)
        im.setDotsPerMeterX(round(dpi / 0.0254))
        im.setDotsPerMeterY(round(dpi / 0.0254))
        im.fill(QColor("white"))
        painter = QPainter(im)
        ed._render(painter, QRectF(im.rect()), src)
        painter.end()
        gray = im.scaledToWidth(im.width() // 2).convertToFormat(QImage.Format_Grayscale8)
        return bytes(gray.constBits())          # copy while ``gray`` is alive

    screen, hi = render(_screen_dpi()), render(192)
    differing = sum(1 for a, b in zip(screen, hi) if abs(a - b) > 60) / len(screen)
    assert differing < 0.003, f"{differing:.2%} of the map looks different at 192 DPI"
    out = str(tmp_path / "map.pdf")
    ed.export_pdf(out)
    assert os.path.getsize(out) > 1000
    ed.close()


def test_html_export_shows_the_map(app, sample_path, tmp_path):
    import base64
    import re
    from PySide6.QtGui import QImage

    ed = _open("map")
    shot = QImage(300, 120, QImage.Format_RGB32)
    shot.fill(QColor("#3366cc"))
    ed.add_picture_topic(shot, parent_oid=_find(ed.doc, "Design").oid)
    out = tmp_path / "map.html"
    ed.export_html(str(out))
    html = out.read_text(encoding="utf-8")
    m = re.search(r'<figure class="map"><img src="data:image/png;base64,([^"]+)" width="(\d+)" height="(\d+)"', html)
    assert m, "the page starts with the map picture"
    img = QImage.fromData(base64.b64decode(m.group(1)))
    assert not img.isNull() and abs(img.width() - 2 * int(m.group(2))) <= 2, "drawn at 2x for sharp screens"
    assert "<h2>Outline</h2>" in html and "Customer interviews" in html
    assert '<img class="pic" src="data:image/png;base64,' in html, "pictures appear in the outline too"
    ed.close()


def test_relationship_label(app, sample_path):
    from PySide6.QtCore import QEvent
    ed = _open("map")
    doc = ed.doc
    a, b = _find(doc, "Research"), _find(doc, "Risks")
    with ed.change("Add relationship"):
        oid = doc.add_relationship(a, b).oid
    item = ed.scene.rel_items[oid]
    mid = item.path().pointAtPercent(0.5)
    ed.view.centerOn(mid)
    QApplication.processEvents()

    _mouse(ed.view, QEvent.MouseButtonDblClick, mid, Qt.LeftButton)     # double-click the line
    assert ed.inline_active() and ed.selected_rel == oid
    ed.scene.inline.setPlainText("depends on")
    ed.finish_inline(True)
    assert doc.relationship(oid).label == "depends on"
    item = ed.scene.rel_items[oid]
    assert item.label == "depends on" and item.label_rect.contains(item.path().pointAtPercent(0.5))
    assert item.boundingRect().contains(item.label_rect)

    # drawn on the line: the label's text shows on screen
    ed.view.centerOn(item.label_rect.center())
    QApplication.processEvents()
    shot = ed.view.viewport().grab().toImage()
    box = ed.view.mapFromScene(item.label_rect).boundingRect()
    dark = sum(1 for x in range(box.left(), box.right()) for y in range(box.top(), box.bottom())
               if QColor(shot.pixel(x, y)).lightness() < 110)
    assert dark > 20, "the label text is drawn"

    # the label takes the click, even where it lies over a topic
    ed.clear_selection()
    _mouse(ed.view, QEvent.MouseButtonPress, item.label_rect.center(), Qt.LeftButton)
    _mouse(ed.view, QEvent.MouseButtonRelease, item.label_rect.center(), Qt.NoButton)
    assert ed.selected_rel == oid and not ed.selection

    ed.handle_key(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_B, Qt.NoModifier, "b"))   # typing replaces it
    assert ed.inline_active() and ed.scene.inline.toPlainText() == "b"
    ed.finish_inline(False)                                                     # Esc keeps the old one
    assert doc.relationship(oid).label == "depends on"
    ed.start_edit()                                                             # F2
    assert ed.inline_active() and ed.scene.inline.toPlainText() == "depends on"
    ed.finish_inline(False)

    ed.undo()
    assert doc.relationship(oid).label == ""
    ed.redo()
    assert doc.relationship(oid).label == "depends on"
    ed.set_relationship_label(oid, "")
    assert doc.relationship(oid).label == "" and ed.scene.rel_items[oid].label == ""
    ed.close()


def test_hover_and_scroll_leave_nothing_behind(app, sample_path):
    """After hovering topics and scrolling, the canvas on screen must match a full
    repaint: partial repaints used to leave lines behind (dashed outlines broke
    where two repaints met, and faint lines stayed with 125 %/150 % scaling)."""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent
    from openmmap.gui.items import TopicItem

    win = MainWindow()
    win.resize(1600, 1000)      # default layout (see isolated_settings): ~11 topics in view
    win.show()
    win.open_file(sample_path)
    ed = win.editor()
    view, vp = ed.view, ed.view.viewport()

    def settle():
        for _ in range(3):
            app.processEvents()

    def on_screen() -> QImage:
        settle()
        return win.screen().grabWindow(win.winId()).toImage().convertToFormat(QImage.Format_RGB32)

    def move(pt):
        QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseMove, QPointF(pt), QPointF(vp.mapToGlobal(pt)),
                                               Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        settle()

    def wheel(dy, at):
        QApplication.sendEvent(vp, QWheelEvent(QPointF(at), QPointF(vp.mapToGlobal(at)), QPoint(), QPoint(0, dy),
                                               Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        settle()

    settle()
    inside = vp.rect().adjusted(20, 20, -20, -20)
    spots = [view.mapFromScene(it.sceneBoundingRect().center())
             for it in ed.scene.items() if isinstance(it, TopicItem)]
    spots = [c for c in spots if inside.contains(c)][:15]
    assert len(spots) >= 5
    for c in spots:
        move(c)
        move(c + QPoint(4, 3))
    for c in spots[:4]:
        move(c)
        wheel(-120, c)
    wheel(120, QPoint(10, 10))
    move(QPoint(3, 3))
    shown = on_screen()
    vp.update()
    assert shown == on_screen(), "the canvas differs from a full repaint after hovering and scrolling"
    ed.history.mark_saved()
    win.close()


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
