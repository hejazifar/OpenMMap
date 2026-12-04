"""Import / export of maps to other formats (Markdown, OPML, FreeMind, HTML, text)."""
from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET
from html import escape

from . import notes as _notes
from .model import MapDocument, Topic, assign_sides
from .ns import local


# ============================================================================ helpers
def _main_order(doc: MapDocument) -> list[tuple[Topic, int]]:
    sides = assign_sides(doc.root.children)
    return [(t, sides.get(t.oid, 1)) for t in doc.root.children]


def _strip_ns(el: ET.Element) -> ET.Element:
    """Copy an element tree removing namespaces (for FreeMind / OPML HTML)."""
    new = ET.Element(local(el.tag) or "span", {local(k): v for k, v in el.attrib.items()})
    new.text, new.tail = el.text, el.tail
    for c in el:
        if local(c.tag):
            new.append(_strip_ns(c))
    return new


# ============================================================================ export
def to_text(doc: MapDocument, indent: str = "\t") -> str:
    lines: list[str] = []

    def walk(t: Topic, level: int) -> None:
        for i, line in enumerate((t.text or "").split("\n")):
            lines.append(indent * level + line if i == 0 else indent * level + "  " + line)
        for c in t.children:
            walk(c, level + 1)

    walk(doc.root, 0)
    for f in doc.root.floating:
        walk(f, 0)
    return "\n".join(lines) + "\n"


def topics_to_text(topics: list[Topic]) -> str:
    lines: list[str] = []

    def walk(t: Topic, level: int) -> None:
        lines.append("\t" * level + (t.text or "").replace("\n", " "))
        for c in t.children:
            walk(c, level + 1)

    for t in topics:
        walk(t, 0)
    return "\n".join(lines)


def to_markdown(doc: MapDocument) -> str:
    out: list[str] = [f"# {doc.root.text.strip() or 'Map'}", ""]
    if doc.root.has_notes:
        out += [doc.root.notes_plain, ""]

    def decorate(t: Topic) -> str:
        text = (t.text or "").replace("\n", " ").strip() or "(empty)"
        if t.hyperlink:
            text = f"[{text}]({t.hyperlink})"
        extras = []
        if t.priority:
            extras.append(f"P{t.priority}")
        if t.progress is not None:
            extras.append(f"{t.progress}%")
        if t.due_date:
            extras.append(f"due {t.due_date}")
        if t.resources:
            extras.append(t.resources)
        extras += [f"#{lbl.replace(' ', '_')}" for lbl in t.labels]
        if t.progress == 100:
            text = f"~~{text}~~"
        return text + (f" _({', '.join(extras)})_" if extras else "")

    def walk(t: Topic, level: int) -> None:
        pad = "  " * level
        out.append(f"{pad}- {decorate(t)}")
        if t.has_notes:
            for line in t.notes_plain.split("\n"):
                out.append(f"{pad}  > {line}" if line else f"{pad}  >")
        for c in t.children:
            walk(c, level + 1)

    for main in doc.root.children:
        out += [f"## {decorate(main)}", ""]
        if main.has_notes:
            out += [main.notes_plain, ""]
        for c in main.children:
            walk(c, 0)
        out.append("")
    if doc.root.floating:
        out += ["## Floating topics", ""]
        for f in doc.root.floating:
            walk(f, 0)
    return "\n".join(out).rstrip() + "\n"


def to_opml(doc: MapDocument) -> str:
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = doc.root.text
    body = ET.SubElement(opml, "body")

    def walk(t: Topic, parent: ET.Element) -> None:
        attrs = {"text": t.text}
        if t.has_notes:
            attrs["_note"] = t.notes_plain
        if t.hyperlink:
            attrs["type"] = "link"
            attrs["url"] = t.hyperlink
        el = ET.SubElement(parent, "outline", attrs)
        for c in t.children:
            walk(c, el)

    walk(doc.root, body)
    for f in doc.root.floating:
        walk(f, body)
    ET.indent(opml)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(opml, encoding="unicode") + "\n"


def to_freemind(doc: MapDocument) -> str:
    fm = ET.Element("map", {"version": "1.0.1"})
    sides = assign_sides(doc.root.children)

    def walk(t: Topic, parent: ET.Element, position: str | None = None) -> None:
        attrs = {"TEXT": t.text, "ID": "ID_" + re.sub(r"[^A-Za-z0-9]", "", t.oid)[:20]}
        if position:
            attrs["POSITION"] = position
        if t.collapsed and t.children:
            attrs["FOLDED"] = "true"
        if t.hyperlink:
            attrs["LINK"] = t.hyperlink
        if t.text_color:
            attrs["COLOR"] = t.text_color
        if t.fill_color:
            attrs["BACKGROUND_COLOR"] = t.fill_color
        el = ET.SubElement(parent, "node", attrs)
        if t.bold or t.italic or t.font_size:
            f = ET.SubElement(el, "font", {"NAME": t.font_name or "SansSerif",
                                          "SIZE": str(int(t.font_size or 12))})
            if t.bold:
                f.set("BOLD", "true")
            if t.italic:
                f.set("ITALIC", "true")
        if t.priority:
            ET.SubElement(el, "icon", {"BUILTIN": f"full-{t.priority}"})
        if t.progress == 100:
            ET.SubElement(el, "icon", {"BUILTIN": "button_ok"})
        if t.has_notes:
            rc = ET.SubElement(el, "richcontent", {"TYPE": "NOTE"})
            html = ET.SubElement(rc, "html")
            ET.SubElement(html, "head")
            body = ET.SubElement(html, "body")
            for c in _strip_ns(_notes.html_to_xhtml(t.notes_html)):
                body.append(c)
        for c in t.children:
            walk(c, el)
        for f in t.floating:
            walk(f, el, "right")

    walk(doc.root, fm)
    root_node = fm.find("node")
    for i, child in enumerate(doc.root.children):
        node = root_node.findall("node")[i]
        node.set("POSITION", "left" if sides.get(child.oid, 1) < 0 else "right")
    for rel in doc.relationships:
        src = root_node.find(f".//node[@ID='ID_{re.sub(r'[^A-Za-z0-9]', '', rel.source or '')[:20]}']")
        if src is not None and rel.target:
            arrow = ET.SubElement(src, "arrowlink", {
                "DESTINATION": "ID_" + re.sub(r"[^A-Za-z0-9]", "", rel.target)[:20],
                "ENDARROW": "Default", "STARTARROW": "None"})
            if rel.label:                       # Freeplane's label in the middle of the arrow
                arrow.set("MIDDLE_LABEL", rel.label)
    ET.indent(fm)
    return ET.tostring(fm, encoding="unicode") + "\n"


def _image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:2] == b"BM":
        return "image/bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if b"<svg" in data[:512]:
        return "image/svg+xml"
    return None


def _data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def to_html(doc: MapDocument, map_png: bytes | None = None, map_size: tuple | None = None) -> str:
    """A self-contained web page: the map picture (``map_png``, drawn by the GUI;
    ``map_size`` is its size in CSS pixels) followed by a collapsible outline with
    notes, links, tags and pictures."""
    def picture(t: Topic) -> str:
        data = t.image_bytes() if t.image_uri else None
        mime = _image_mime(data) if data else None
        if not mime:
            return ""
        size = t.image_size
        dims = f' width="{round(size[0])}" height="{round(size[1])}"' if size else ""
        return f'<img class="pic" src="{_data_uri(data, mime)}"{dims} alt="">'

    def render(t: Topic) -> str:
        bits = []
        if t.priority:
            bits.append(f'<span class="prio p{t.priority}">{t.priority}</span>')
        if t.progress is not None:
            bits.append(f'<span class="prog">{t.progress}%</span>')
        text = escape(t.text or "").replace("\n", "<br>")
        if t.hyperlink:
            text = f'<a href="{escape(t.hyperlink, quote=True)}">{text}</a>'
        pic = picture(t)
        if pic:
            bits.append(pic)
        bits.append(f'<span class="t">{text}</span>')
        for lbl in t.labels:
            bits.append(f'<span class="tag">{escape(lbl)}</span>')
        head = " ".join(bits)
        note = f'<div class="note">{t.notes_html}</div>' if t.has_notes else ""
        if t.children:
            kids = "".join(f"<li>{render(c)}</li>" for c in t.children)
            return f"<details open><summary>{head}</summary>{note}<ul>{kids}</ul></details>"
        return f"{head}{note}"

    title = escape(doc.root.text or "Map")
    floats = "".join(f"<li>{render(f)}</li>" for f in doc.root.floating)
    root_pic = picture(doc.root)
    map_block = script = ""
    if map_png:
        dims = f' width="{round(map_size[0])}" height="{round(map_size[1])}"' if map_size else ""
        map_block = (f'<figure class="map"><img src="{_data_uri(map_png, "image/png")}"{dims} '
                     f'alt="Map: {title}" title="Click to zoom in or out"></figure>\n<h2>Outline</h2>')
        script = ("<script>document.querySelectorAll('.map img').forEach(function(i){"
                  "i.addEventListener('click',function(){i.parentNode.classList.toggle('zoom')})})</script>")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{font-family:system-ui,Segoe UI,sans-serif;margin:24px;color:#1f2933;background:#fff;line-height:1.45}}
ul{{list-style:none;padding-left:22px;border-left:1px solid #d9e2ec;margin:4px 0}}
summary{{cursor:pointer}} .t{{font-weight:500}} .note{{color:#52606d;font-size:.92em;margin:2px 0 6px 18px}}
.tag{{background:#e4e7eb;border-radius:8px;padding:0 6px;font-size:.8em;margin-left:4px}}
.prio{{display:inline-block;width:1.3em;height:1.3em;border-radius:50%;background:#d64545;color:#fff;
text-align:center;font-size:.75em;line-height:1.3em}} .prog{{color:#2f8132;font-size:.8em}}
.pic{{display:block;max-width:min(240px,100%);height:auto;margin:4px 0;border-radius:3px}}
summary .pic{{display:inline-block;vertical-align:middle;margin:2px 4px}}
.map{{margin:0 0 28px;overflow:auto;border:1px solid #d9e2ec;border-radius:8px}}
.map img{{display:block;max-width:100%;height:auto;cursor:zoom-in}}
.map.zoom img{{max-width:none;cursor:zoom-out}}
h1{{font-size:1.5em}} h2{{font-size:1.15em;color:#52606d}}
</style></head><body><h1>{title}</h1>
{map_block}
{root_pic}
<ul>{''.join(f'<li>{render(c)}</li>' for c in doc.root.children)}</ul>
{f'<h2>Floating topics</h2><ul>{floats}</ul>' if floats else ''}
{script}
</body></html>
"""


# ============================================================================ import
def parse_outline_text(text: str) -> list:
    """Parse an indented text / Markdown outline into ``[(text, note, children)]``."""
    root: list = []
    stack: list = [(-1, root)]  # (level, children list)
    heading_base = 0
    indent_stack: list[int] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        line = raw.rstrip().replace("\t", "    ")
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1)) - 1
            heading_base = level + 1
            indent_stack = []
            content = m.group(2)
        else:
            if stripped.startswith(">"):  # quoted note line -> attach to last node
                parent_list = stack[-1][1]
                if stack[-1][0] >= 0 and len(stack) > 1:
                    node = stack[-1][2]
                    note = stripped.lstrip("> ").rstrip()
                    node[1] = (node[1] + "\n" + note) if node[1] else note
                continue
            while indent_stack and indent_stack[-1] > indent:
                indent_stack.pop()
            if not indent_stack or indent_stack[-1] < indent:
                indent_stack.append(indent)
            level = heading_base + len(indent_stack) - 1
            content = re.sub(r"^([-*+]|\d+[.)])\s+", "", stripped)
            content = re.sub(r"^\[[ xX]\]\s+", "", content)
        content = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", content).strip()
        while stack[-1][0] >= level:
            stack.pop()
        node = [content, "", []]
        stack[-1][1].append(node)
        stack.append((level, node[2], node))
    def freeze(nodes):
        return [(n[0], n[1], freeze(n[2])) for n in nodes]
    return freeze(root)


def _doc_from_outline(nodes: list, title: str) -> MapDocument:
    if len(nodes) == 1:
        doc = MapDocument.new(nodes[0][0] or title)
        if nodes[0][1]:
            doc.root.set_notes(_notes.plain_to_html(nodes[0][1]))
        doc.insert_outline(doc.root, nodes[0][2])
    else:
        doc = MapDocument.new(title)
        doc.insert_outline(doc.root, nodes)
    return doc


def from_outline_text(text: str, title: str = "Central Topic") -> MapDocument:
    return _doc_from_outline(parse_outline_text(text), title)


def from_opml(path: str) -> MapDocument:
    tree = ET.parse(path)
    body = tree.getroot().find("body")
    if body is None:
        raise ValueError("Not an OPML file")
    title_el = tree.getroot().find("head/title")

    def conv(el) -> tuple:
        return (el.get("text") or el.get("title") or "", el.get("_note") or "",
                [conv(c) for c in el.findall("outline")])

    nodes = [conv(o) for o in body.findall("outline")]
    doc = _doc_from_outline(nodes, title_el.text if title_el is not None and title_el.text else "Central Topic")
    # restore hyperlinks
    links = {}
    for o in body.iter("outline"):
        if o.get("url"):
            links.setdefault(o.get("text") or "", o.get("url"))
    for t in doc.all_topics():
        if t.text in links:
            t.hyperlink = links[t.text]
    return doc


def from_freemind(path: str) -> MapDocument:
    tree = ET.parse(path)
    root_node = tree.getroot().find("node")
    if root_node is None:
        raise ValueError("Not a FreeMind / Freeplane map")

    def node_text(n) -> str:
        if n.get("TEXT") is not None:
            return n.get("TEXT")
        for rc in n.findall("richcontent"):
            if rc.get("TYPE") == "NODE":
                return _notes.xhtml_to_plain(rc)
        return ""

    doc = MapDocument.new(node_text(root_node))
    id_map: dict = {}
    arrows: list = []

    def apply(n, t: Topic) -> None:
        id_map[n.get("ID")] = t.oid
        if n.get("LINK"):
            t.hyperlink = n.get("LINK")
        if n.get("FOLDED") == "true":
            t.collapsed = True
        if n.get("COLOR"):
            t.text_color = n.get("COLOR")
        if n.get("BACKGROUND_COLOR"):
            t.fill_color = n.get("BACKGROUND_COLOR")
        f = n.find("font")
        if f is not None:
            if f.get("BOLD") == "true":
                t.bold = True
            if f.get("ITALIC") == "true":
                t.italic = True
        for icon in n.findall("icon"):
            m = re.match(r"full-(\d)", icon.get("BUILTIN", ""))
            if m:
                t.priority = int(m.group(1))
            elif icon.get("BUILTIN") == "button_ok":
                t.progress = 100
        for rc in n.findall("richcontent"):
            if rc.get("TYPE") == "NOTE":
                body = rc.find(".//body")
                src = body if body is not None else rc
                html = "".join(ET.tostring(c, encoding="unicode") for c in src)
                t.set_notes(html)
        for a in n.findall("arrowlink"):
            arrows.append((n.get("ID"), a.get("DESTINATION"), a.get("MIDDLE_LABEL") or ""))
        for hook in n.findall("hook"):
            txt = hook.find("text")
            if txt is not None and txt.text:
                t.set_notes(_notes.plain_to_html(txt.text))

    pending = [(root_node, doc.root.oid)]
    apply(root_node, doc.root)
    sides: dict = {}
    while pending:
        n, oid = pending.pop(0)
        for c in n.findall("node"):
            parent = doc.topic(oid)
            t = doc.insert_topic(parent, node_text(c))
            if parent.is_central:
                sides[t.oid] = -1 if c.get("POSITION") == "left" else 1
            apply(c, t)
            pending.append((c, t.oid))
    if sides:
        right = [t for t in doc.root.children if sides.get(t.oid, 1) > 0]
        left = [t for t in doc.root.children if sides.get(t.oid, 1) < 0]
        doc.arrange_main_topics(right, left)
    for src, dst, label in arrows:
        a, b = doc.topic(id_map.get(src)), doc.topic(id_map.get(dst))
        if a is not None and b is not None:
            doc.add_relationship(a, b).label = label
    return doc


EXPORTERS = {
    "md": ("Markdown (*.md)", to_markdown),
    "txt": ("Text outline (*.txt)", to_text),
    "opml": ("OPML (*.opml)", to_opml),
    "mm": ("FreeMind / Freeplane (*.mm)", to_freemind),
    "html": ("Web page (*.html)", to_html),
}
