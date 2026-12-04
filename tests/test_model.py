import io
import zipfile

import pytest

from openmmap import MapDocument, MapFormatError
from openmmap import converters
from openmmap.ns import AP_NS

SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<ap:Map xmlns:ap="http://schemas.mindjet.com/MindManager/Application/2003"
        xmlns:cor="http://schemas.mindjet.com/MindManager/Core/2003"
        xmlns:pri="http://schemas.mindjet.com/MindManager/Primitive/2003"
        xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
        xsi:schemaLocation="http://schemas.mindjet.com/MindManager/Application/2003 http://schemas.mindjet.com/MindManager/Application/2003"
        Gen="0000000000000000">
  <ap:OneTopic>
    <ap:Topic OId="CENTRAL==">
      <ap:SubTopics>
        <ap:Topic OId="A==">
          <ap:SubTopics>
            <ap:Topic OId="A1==">
              <ap:Text PlainText="Child A1"><ap:Font Bold="true" Color="ffff0000"/></ap:Text>
              <ap:Task TaskPriority="urn:mindjet:Prio2" TaskPercentage="50"
                       StartDate="2024-01-02T00:00:00" DueDate="2024-02-03T00:00:00" Resources="Ann, Bob"/>
            </ap:Topic>
          </ap:SubTopics>
          <ap:Text PlainText="Main A"><ap:Font/></ap:Text>
          <ap:Offset CX="150" CY="-20"/>
          <ap:NotesGroup>
            <ap:NotesXhtmlData PreviewPlainText="Hello notes">
              <xhtml:html xmlns:xhtml="http://www.w3.org/1999/xhtml"><xhtml:p>Hello <xhtml:b>notes</xhtml:b></xhtml:p></xhtml:html>
            </ap:NotesXhtmlData>
          </ap:NotesGroup>
          <ap:Hyperlink Url="https://example.org" Absolute="true"/>
          <ap:IconsGroup><ap:Icons><ap:Icon xsi:type="ap:StockIcon" IconType="urn:mindjet:SmileyHappy"/></ap:Icons></ap:IconsGroup>
          <ap:TextLabels><ap:TextLabel TextLabelName="Important"/></ap:TextLabels>
          <ap:TopicViewGroup ViewIndex="0"><ap:Collapsed Collapsed="true"/><ap:Color FillColor="ff00ff00" LineColor="ff0000ff"/>
            <ap:SubTopicShape SubTopicShape="urn:mindjet:Oval"/></ap:TopicViewGroup>
          <ap:SomethingUnknown Keep="me"><ap:Nested/></ap:SomethingUnknown>
        </ap:Topic>
        <ap:Topic OId="B==">
          <ap:Text PlainText="Main B"><ap:Font/></ap:Text>
          <ap:Offset CX="-150" CY="20"/>
        </ap:Topic>
      </ap:SubTopics>
      <ap:FloatingTopics>
        <ap:Topic OId="F==">
          <ap:Text PlainText="Floating"><ap:Font/></ap:Text>
          <ap:Offset CX="300" CY="200"/>
        </ap:Topic>
      </ap:FloatingTopics>
      <ap:Text PlainText="Central"><ap:Font/></ap:Text>
    </ap:Topic>
  </ap:OneTopic>
  <ap:Relationships>
    <ap:Relationship OId="R==">
      <ap:ConnectionGroup Index="0"><ap:Connection><ap:ObjectReference OIdRef="A1=="/></ap:Connection></ap:ConnectionGroup>
      <ap:ConnectionGroup Index="1"><ap:Connection><ap:ObjectReference OIdRef="B=="/></ap:Connection></ap:ConnectionGroup>
    </ap:Relationship>
  </ap:Relationships>
  <ap:StyleGroup Opaque="yes"/>
</ap:Map>
"""


def make_mmap(xml: str = SAMPLE, extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Document.xml", xml)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def doc():
    return MapDocument.from_bytes(make_mmap(extra={"bin/img.png": b"PNGDATA", "Preview.png": b"x"}))


def test_reads_structure(doc):
    assert doc.root.text == "Central"
    assert [t.text for t in doc.root.children] == ["Main A", "Main B"]
    assert [t.text for t in doc.root.floating] == ["Floating"]
    a = doc.topic("A==")
    assert a.collapsed is True
    assert a.fill_color == "#00ff00" and a.line_color == "#0000ff"
    assert a.shape == "Oval"
    assert a.hyperlink == "https://example.org"
    assert a.icons == ["urn:mindjet:SmileyHappy"]
    assert a.labels == ["Important"]
    assert a.has_notes and a.notes_plain == "Hello notes"
    assert "<b>notes</b>" in a.notes_html
    a1 = doc.topic("A1==")
    assert a1.bold is True and a1.text_color == "#ff0000"
    assert (a1.priority, a1.progress) == (2, 50)
    assert (a1.start_date, a1.due_date, a1.resources) == ("2024-01-02", "2024-02-03", "Ann, Bob")
    rel = doc.relationships[0]
    assert (rel.source, rel.target) == ("A1==", "B==")
    sides = doc.main_sides()
    assert sides["A=="] == 1 and sides["B=="] == -1


def test_round_trip_preserves_unknown(doc, tmp_path):
    path = tmp_path / "out.mmap"
    doc.save(str(path))
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        xml = z.read("Document.xml").decode("utf-8")
    assert "bin/img.png" in names and "Preview.png" in names
    assert "SomethingUnknown" in xml and 'Keep="me"' in xml and "StyleGroup" in xml
    assert 'xsi:type="ap:StockIcon"' in xml
    assert "xmlns:ap=" in xml and "xmlns:cor=" in xml
    again = MapDocument.load(str(path))
    assert again.topic("A==").notes_plain == "Hello notes"
    assert again.topic("A1==").priority == 2


def test_edit_and_reload(doc, tmp_path):
    a = doc.topic("A==")
    a.text = "Renamed"
    a.priority = 1
    a.progress = 100
    a.add_icon("urn:mindjet:RedFlag")
    a.labels = ["Important", "New"]
    a.set_notes("<p>Line <span style='font-weight:700; -qt-block-indent:0'>one</span></p><p>two</p>")
    a.collapsed = False
    a.fill_color = "#123456"
    a.shape = "Hexagon"
    a.start_date = "2025-05-06"
    new = doc.insert_topic(a, "Brand new")
    doc.add_relationship(new, doc.topic("B=="))
    path = tmp_path / "edit.mmap"
    doc.save(str(path))
    d2 = MapDocument.load(str(path))
    a2 = d2.topic("A==")
    assert a2.text == "Renamed" and a2.priority == 1 and a2.progress == 100
    assert "urn:mindjet:RedFlag" in a2.icons and a2.labels == ["Important", "New"]
    assert a2.notes_plain == "Line one\ntwo"
    assert "font-weight:700" in a2.notes_html and "qt-block" not in a2.notes_html
    assert a2.fill_color == "#123456" and a2.shape == "Hexagon" and not a2.collapsed
    assert a2.start_date == "2025-05-06"
    assert [c.text for c in a2.children] == ["Child A1", "Brand new"]
    assert len(d2.relationships) == 2


def test_structure_ops(doc):
    a, b = doc.topic("A=="), doc.topic("B==")
    a1 = doc.topic("A1==")
    doc.move(a1, b)
    assert [c.text for c in doc.topic("B==").children] == ["Child A1"]
    assert doc.topic("A==").children == []
    p = doc.add_parent(doc.topic("A1=="), "Parent")
    assert doc.topic("A1==").parent.oid == p.oid and p.parent.oid == "B=="
    with pytest.raises(ValueError):
        doc.move(doc.topic("B=="), doc.topic("A1=="))
    doc.delete([doc.topic("B==")])
    assert doc.topic("A1==") is None
    assert doc.relationships == []  # relationship to deleted topics removed


def test_snapshot_restore(doc):
    snap = doc.snapshot()
    doc.topic("A==").text = "Changed"
    doc.delete([doc.topic("B==")])
    doc.restore(snap)
    assert doc.topic("A==").text == "Main A" and doc.topic("B==") is not None


def test_clipboard_roundtrip(doc):
    data = doc.export_topics([doc.topic("A==")])
    ids = doc.import_topics(doc.topic("B=="), data)
    copy = doc.topic(ids[0])
    assert copy.text == "Main A" and copy.oid != "A=="
    assert copy.children[0].text == "Child A1" and copy.children[0].oid != "A1=="
    assert copy.offset is None  # offsets are dropped for non-main topics


def test_arrange_main(doc):
    a, b = doc.topic("A=="), doc.topic("B==")
    doc.arrange_main_topics([doc.topic("B=="), doc.topic("A==")], [])
    assert [t.text for t in doc.root.children] == ["Main B", "Main A"]
    assert all(v == 1 for v in doc.main_sides().values())


def test_new_and_images(tmp_path):
    doc = MapDocument.new("Hello")
    t = doc.insert_topic(doc.root, "Pic")
    t.set_image(b"\x89PNG....", "png", 40, 30)
    t.add_attachment("report.txt", b"data")
    path = tmp_path / "new.mmap"
    doc.save(str(path), preview_png=b"preview")
    d2 = MapDocument.load(str(path))
    t2 = d2.root.children[0]
    assert d2.get_part(t2.image_uri) == b"\x89PNG...."
    assert t2.image_size == (40.0, 30.0)
    name, uri = t2.attachments[0]
    assert name == "report.txt" and d2.get_part(uri) == b"data"
    # removed images are pruned from the archive on save
    t2.remove_image()
    d2._added_parts.add(t2.doc.parts and next(n for n in d2.parts if n.endswith(".png")))
    d2.save(str(path))
    with zipfile.ZipFile(path) as z:
        assert not any(n.endswith(".png") and n.startswith("bin/") for n in z.namelist())


def test_rejects_non_maps(tmp_path):
    with pytest.raises(MapFormatError):
        MapDocument.from_bytes(b"<html/>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("other.txt", "x")
    with pytest.raises(MapFormatError):
        MapDocument.from_bytes(buf.getvalue())


def test_converters(doc):
    md = converters.to_markdown(doc)
    assert "## [Main A](https://example.org)" in md and "Child A1" in md
    assert "<outline text=\"Main A\"" in converters.to_opml(doc)
    fm = converters.to_freemind(doc)
    assert 'POSITION="left"' in fm and "arrowlink" in fm
    assert "<details" in converters.to_html(doc)
    outline = "# Root\n- one\n  - one.a\n  > a note\n- two\n"
    d = converters.from_outline_text(outline)
    assert d.root.text == "Root"
    assert [t.text for t in d.root.children] == ["one", "two"]
    assert d.root.children[0].children[0].text == "one.a"
    assert d.root.children[0].children[0].notes_plain == "a note"


def test_freemind_roundtrip(doc, tmp_path):
    p = tmp_path / "m.mm"
    p.write_text(converters.to_freemind(doc), encoding="utf-8")
    d = converters.from_freemind(str(p))
    assert d.root.text == "Central"
    # FreeMind has no floating topics, so they come back as ordinary children
    assert {t.text for t in d.root.children} == {"Main A", "Main B", "Floating"}
    assert d.main_sides()[next(t.oid for t in d.root.children if t.text == "Main B")] == -1
    assert len(d.relationships) == 1


# A map laid out the way MindManager 20+ writes it: pictures in <ap:OneImage> with
# sizes in millimetres, boundaries in <ap:OneBoundary>, relationship control points
# as CX/CY (millimetres) on each <ap:Connection>.
MM_STYLE = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<ap:Map xmlns:ap="http://schemas.mindjet.com/MindManager/Application/2003"
        xmlns:cor="http://schemas.mindjet.com/MindManager/Core/2003"
        xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <ap:OneTopic><ap:Topic OId="C">
    <ap:SubTopics>
      <ap:Topic OId="P">
        <ap:OneImage><ap:Image OId="i1"><ap:ImageData ImageType="urn:mindjet:PngImage">
          <cor:Uri xsi:nil="false">mmarch://bin/6A1C.bin</cor:Uri></ap:ImageData>
          <ap:ImageSize Width="39.15833282470703125" Height="10.31874942779541015625"/></ap:Image></ap:OneImage>
        <ap:Text PlainText=""/>
      </ap:Topic>
      <ap:Topic OId="B"><ap:OneBoundary><ap:Boundary OId="b1"/></ap:OneBoundary><ap:Text PlainText="Boxed"/></ap:Topic>
      <ap:Topic OId="X">
        <ap:OneImage><ap:Image><ap:ImageData><cor:Base64>SU5MSU5F</cor:Base64></ap:ImageData></ap:Image></ap:OneImage>
        <ap:Text PlainText="Inline picture"/>
      </ap:Topic>
      <ap:Topic OId="L">
        <ap:Text PlainText="Old OpenMMap picture"/>
        <ap:Image><ap:ImageData><cor:Uri>mmarch://bin/old.png</cor:Uri></ap:ImageData>
          <ap:ImageSize Width="120.00" Height="80.00"/></ap:Image>
        <ap:Boundary/>
      </ap:Topic>
    </ap:SubTopics>
    <ap:Text PlainText="Root"/>
  </ap:Topic></ap:OneTopic>
  <ap:Relationships>
    <ap:Relationship OId="R">
      <ap:ConnectionGroup Index="0"><ap:Connection CX="10" CY="-5" EndPointCX="0." EndPointCY="0.">
        <ap:ObjectReference OIdRef="P"/></ap:Connection></ap:ConnectionGroup>
      <ap:ConnectionGroup Index="1"><ap:Connection><ap:ObjectReference OIdRef="B"/></ap:Connection></ap:ConnectionGroup>
      <ap:RelationshipViewGroup ViewIndex="0"/>
      <ap:RelationshipLineShape LineShape="urn:mindjet:RightAngle"/>
    </ap:Relationship>
  </ap:Relationships>
</ap:Map>
"""


@pytest.fixture
def mm_doc():
    return MapDocument.from_bytes(make_mmap(MM_STYLE, {"bin/6A1C.bin": b"PIC", "bin/old.png": b"OLD"}))


def _names(el):
    return [c.tag.rsplit("}", 1)[-1] for c in el]


def test_mindmanager_pictures(mm_doc):
    from openmmap.ns import MM
    p = mm_doc.topic("P")
    assert p.image_uri == "mmarch://bin/6A1C.bin" and p.image_bytes() == b"PIC"
    w, h = p.image_size                      # millimetres -> pixels
    assert abs(w - 148.0) < 0.05 and abs(h - 39.0) < 0.05
    x = mm_doc.topic("X")
    assert x.image_uri.startswith("inline:") and x.image_bytes() == b"INLINE"
    old = mm_doc.topic("L")                  # written by earlier OpenMMap builds: pixels
    assert old.image_bytes() == b"OLD" and old.image_size == (120.0, 80.0)
    old.set_image_size(60, 40)               # ... moved to where MindManager expects it
    assert "Image" not in _names(old.el) and "OneImage" in _names(old.el)
    assert old.image_size == (60.0, 40.0) and old.image_bytes() == b"OLD"

    t = mm_doc.insert_topic(mm_doc.root, "New")
    t.set_image(b"NEWPIC", "png", 40, 30)
    t.has_boundary = True
    assert _names(t.el) == ["OneBoundary", "OneImage", "Text"], "schema order"
    size = t.el.find(f"{{{AP_NS}}}OneImage/{{{AP_NS}}}Image/{{{AP_NS}}}ImageSize")
    assert abs(float(size.get("Width")) - 40 / MM) < 1e-3
    assert t.image_size == (40.0, 30.0)
    t.remove_image()
    assert t.image_uri is None and "OneImage" not in _names(t.el)


def test_boundaries_and_groups(mm_doc, tmp_path):
    b, old = mm_doc.topic("B"), mm_doc.topic("L")
    assert b.has_boundary and old.has_boundary and b.boundary_group is None
    old.has_boundary = False
    assert not old.has_boundary and "Boundary" not in _names(old.el)
    p, x = mm_doc.topic("P"), mm_doc.topic("X")
    for t in (p, x):
        t.set_boundary("grp")
    assert p.boundary_group == x.boundary_group == "grp"
    # stored in MindManager's extension element, which its schema allows on every object
    from openmmap.ns import COR_NS
    tag = p.el.find(f"{{{AP_NS}}}OneBoundary/{{{AP_NS}}}Boundary")[0]
    assert tag.tag == f"{{{COR_NS}}}Custom" and tag.get("Index") == "0" and tag.get("Group") == "grp"
    p.set_boundary(None)
    assert p.has_boundary and p.boundary_group is None
    p.set_boundary("grp")
    path = tmp_path / "groups.mmap"
    mm_doc.save(str(path))
    again = MapDocument.load(str(path))
    assert again.topic("P").boundary_group == "grp"
    # pasted copies form their own group
    data = again.export_topics([again.topic("P"), again.topic("X")])
    ids = again.import_topics(again.root, data)
    pasted = [again.topic(i).boundary_group for i in ids]
    assert pasted[0] == pasted[1] and pasted[0] != "grp"


def test_relationship_shape(mm_doc):
    from openmmap.ns import MM
    rel = mm_doc.relationship("R")
    c0 = rel.control(0)
    assert abs(c0[0] - 10 * MM) < 1e-6 and abs(c0[1] + 5 * MM) < 1e-6
    assert rel.control(1) is None
    assert rel.line_shape == "angled"         # RightAngle
    rel.set_controls((20.0, 0.0), (0.0, -38.0))
    con = rel.el.find(f"{{{AP_NS}}}ConnectionGroup/{{{AP_NS}}}Connection")
    assert abs(float(con.get("CX")) - 20 / MM) < 1e-3
    assert rel.control(1) == pytest.approx((0.0, -38.0), abs=1e-3)
    assert rel.el.find(f"{{{AP_NS}}}AutoRoute").get("AutoRouting") == "false"
    assert _names(rel.el)[-2:] == ["AutoRoute", "RelationshipLineShape"], "schema order"
    rel.set_controls(None, None)
    assert rel.control(0) is None and rel.control(1) is None
    rel.line_shape = "curved"
    assert rel.el.find(f"{{{AP_NS}}}RelationshipLineShape").get("LineShape") == "urn:mindjet:Bezier"
    rel.line_shape = None
    assert rel.line_shape is None and "RelationshipLineShape" not in _names(rel.el)


OLD_OPENMMAP = """<?xml version="1.0" encoding="UTF-8"?>
<ap:Map xmlns:ap="http://schemas.mindjet.com/MindManager/Application/2003"
        xmlns:cor="http://schemas.mindjet.com/MindManager/Core/2003">
  <ap:OneTopic><ap:Topic OId="C">
    <ap:SubTopics>
      <ap:Topic OId="M"><ap:Text PlainText="From MindManager"/>
        <ap:Offset CX="-24.5" CY="150."/>
        <ap:AttachmentGroup><ap:AttachmentData FileName="spec.txt" AttachmentId="x1">
          <cor:Uri>mmarch://bin/spec.bin</cor:Uri></ap:AttachmentData>
          <ap:AttachmentData FileName="inline.txt"><cor:Base64>SU5MSU5F</cor:Base64></ap:AttachmentData>
        </ap:AttachmentGroup>
      </ap:Topic>
      <ap:Topic OId="O"><ap:Text PlainText="Saved by an earlier OpenMMap"/>
        <ap:Offset CX="160.00" CY="-35.00"/>
        <ap:Image><ap:ImageData><cor:Uri>mmarch://bin/old.png</cor:Uri></ap:ImageData>
          <ap:ImageSize Width="120.00" Height="80.00"/></ap:Image>
        <ap:Attachments><ap:Attachment OId="a" FileName="notes.txt"><ap:AttachmentData AttachmentId="z">
          <cor:Uri>mmarch://bin/notes.txt</cor:Uri></ap:AttachmentData></ap:Attachment></ap:Attachments>
        <ap:Boundary/>
      </ap:Topic>
    </ap:SubTopics>
    <ap:FloatingTopics>
      <ap:Topic OId="F"><ap:Text PlainText="Legend"/><ap:Offset CX="-816.35" CY="1238.18"/></ap:Topic>
      <ap:Topic OId="Q"><ap:Text PlainText="Quarter"/><ap:Offset CX="12.25" CY="-3.75"/></ap:Topic>
    </ap:FloatingTopics>
    <ap:Text PlainText="Root"/>
  </ap:Topic></ap:OneTopic>
</ap:Map>
"""


def test_units_attachments_and_old_files(tmp_path):
    from openmmap.ns import MM
    d = MapDocument.from_bytes(make_mmap(OLD_OPENMMAP, {"bin/spec.bin": b"SPEC", "bin/old.png": b"OLD",
                                                        "bin/notes.txt": b"NOTES"}))
    m, o, f, q = (d.topic(x) for x in "MOFQ")
    # MindManager offsets are millimetres; earlier OpenMMap builds wrote pixels with two decimals
    assert m.offset == pytest.approx((-24.5 * MM, 150 * MM))
    assert f.offset == pytest.approx((-816.35, 1238.18), abs=0.01), "the Legend stays where it was"
    assert q.offset == pytest.approx((12.25 * MM, -3.75 * MM)), ".25/.75 can be MindManager's"
    assert o.offset == pytest.approx((160.0, -35.0), abs=0.01)
    # ... and are stored in millimetres from now on
    off = f.el.find(f"{{{AP_NS}}}Offset")
    assert float(off.get("CX")) == pytest.approx(-816.35 / MM, abs=1e-3)
    m.set_offset(100.0, -50.0)
    assert float(m.el.find(f"{{{AP_NS}}}Offset").get("CX")) == pytest.approx(100 / MM, abs=1e-3)
    assert m.offset == pytest.approx((100.0, -50.0), abs=1e-3)

    # attachments as MindManager stores them, archive and inline
    assert m.attachments == [("spec.txt", "mmarch://bin/spec.bin"), ("inline.txt", None)]
    assert m.attachment_data(0) == b"SPEC" and m.attachment_data(1) == b"INLINE"
    m.add_attachment("plan.pdf", b"PDF")
    assert [n for n, _ in m.attachments] == ["spec.txt", "inline.txt", "plan.pdf"]
    assert m.el.find(f"{{{AP_NS}}}AttachmentGroup/{{{AP_NS}}}AttachmentData[@FileName='plan.pdf']") is not None
    m.remove_attachment(0)
    assert [n for n, _ in m.attachments] == ["inline.txt", "plan.pdf"]

    # what an earlier OpenMMap build wrote was moved to where MindManager looks
    names = _names(o.el)
    assert "Image" not in names and "Boundary" not in names and "Attachments" not in names
    assert {"OneImage", "OneBoundary", "AttachmentGroup"} <= set(names)
    assert o.image_size == pytest.approx((120.0, 80.0), abs=0.01) and o.image_bytes() == b"OLD"
    assert o.has_boundary
    assert o.attachments == [("notes.txt", "mmarch://bin/notes.txt")] and o.attachment_data(0) == b"NOTES"
    assert names.index("OneImage") < names.index("Text") < names.index("AttachmentGroup"), "schema order"

    path = tmp_path / "upgraded.mmap"
    d.save(str(path))
    again = MapDocument.load(str(path))
    assert again.topic("F").offset == pytest.approx((-816.35, 1238.18), abs=0.01)
    assert again.topic("O").attachment_data(0) == b"NOTES"


def test_relationship_end_points(mm_doc):
    from openmmap.ns import MM
    rel = mm_doc.relationship("R")
    assert rel.end_point(0) is None and rel.end_point(1) is None    # EndPointCX="0." means automatic
    rel.set_end_points(None, (0.0, -30.0))
    assert rel.end_point(1) == pytest.approx((0.0, -30.0), abs=1e-3)
    con = rel.el.findall(f"{{{AP_NS}}}ConnectionGroup")[1].find(f"{{{AP_NS}}}Connection")
    assert float(con.get("EndPointCY")) == pytest.approx(-30 / MM, abs=1e-3)
    assert rel.el.find(f"{{{AP_NS}}}AutoRoute").get("AutoRouting") == "false"
    rel.set_controls(None, None)
    assert rel.el.find(f"{{{AP_NS}}}AutoRoute").get("AutoRouting") == "false", "an end is still pinned"
    rel.set_end_points(None, None)
    assert rel.end_point(1) is None and con.get("EndPointCX") == "0."
    assert rel.el.find(f"{{{AP_NS}}}AutoRoute").get("AutoRouting") == "true"


def test_relationship_label(mm_doc, tmp_path):
    rel = mm_doc.relationship("R")
    n_topics = len(list(mm_doc.all_topics()))
    assert rel.label == ""
    rel.label = "  depends on  "
    assert rel.label == "depends on"
    names = _names(rel.el)
    assert names.index("FloatingTopics") == names.index("ConnectionGroup") + 2, "after both ConnectionGroups"
    topic = rel.el.find(f"{{{AP_NS}}}FloatingTopics/{{{AP_NS}}}Topic")
    assert topic.get("OId") and topic.find(f"{{{AP_NS}}}Text").get("PlainText") == "depends on"
    rel.label = "blocks"                          # edits the same label topic
    assert len(rel.el.find(f"{{{AP_NS}}}FloatingTopics")) == 1 and rel.label == "blocks"

    out = tmp_path / "label.mmap"
    mm_doc.save(str(out))
    d = MapDocument.load(str(out))
    assert d.relationship("R").label == "blocks"
    assert len(list(d.all_topics())) == n_topics, "the label is not a topic of the map"
    assert d.topic(topic.get("OId")) is None

    fm = tmp_path / "label.mm"
    fm.write_text(converters.to_freemind(d), encoding="utf-8")
    assert 'MIDDLE_LABEL="blocks"' in fm.read_text(encoding="utf-8")
    assert converters.from_freemind(str(fm)).relationships[0].label == "blocks"

    rel = d.relationship("R")
    rel.label = ""
    assert rel.label == "" and "FloatingTopics" not in _names(rel.el)
