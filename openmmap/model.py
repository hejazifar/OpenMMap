"""Object model for MindManager (.mmap) documents.

The model is a thin wrapper around the original XML tree: every :class:`Topic`
points at its ``<ap:Topic>`` element and reads/writes that element directly.
Anything this editor does not understand (map styles, spreadsheets, custom
properties, ...) stays in the tree untouched, so maps round-trip losslessly.

An .mmap file is a ZIP archive.  ``Document.xml`` holds the map; other entries
(``bin/*`` images and attachments, ``Preview.png``, ...) are kept as raw bytes.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import math
import os
import re
import tempfile
import uuid
import zipfile
import xml.etree.ElementTree as ET
from html import escape as _escape
from typing import Iterator

from . import notes as _notes
from .ns import (
    AP_NS, COR_NS, DLT_NS, MM, PRI_NS, RELATIONSHIP_ORDER, TOPIC_ORDER, XHTML_NS, XSI_NS,
    XSI_TYPE, DEFAULT_PREFIXES, ap, argb_to_rgb, cor, ensure_child, fmt_bool, insert_ordered, local,
    new_oid, parse_bool, register_prefixes, rgb_to_argb, scan_namespaces, xh,
)


class MapFormatError(Exception):
    """Raised when a file is not a readable MindManager map."""


DOCUMENT_XML = "Document.xml"
CLIP_NS = "urn:openmmap:clipboard"
MMARCH = "mmarch://"
INLINE = "inline:"          # key prefix for pictures stored as base64 inside the XML
# OpenMMap data kept in MindManager's extension element <cor:Custom Uri=... Index=...>,
# which the schema allows on every object and which MindManager leaves alone.
BOUNDARY_GROUP_URI = "urn:openmmap:boundary-group"
LINE_SHAPES = {"curved": "urn:mindjet:Bezier", "angled": "urn:mindjet:Angled",
               "straight": "urn:mindjet:Straight"}
_IMAGE_ORDER = ["ImageViewGroup", "ImageData", "ImageSize", "AlternateImageData"]


def _num(value: float) -> str:
    return f"{value:.4f}"


_TWO_DECIMALS = re.compile(r"^-?\d+\.(\d\d)$")


def _legacy_pixels(values) -> bool:
    """Whether offset numbers were written in pixels by an earlier OpenMMap build.

    Those builds always wrote two decimals ('-816.35', '150.00'). MindManager
    writes millimetres as exact binary fractions ('150.', '-24.5',
    '-16.265972137451171875'), so two decimals ending in anything but .25 or
    .75 can only come from OpenMMap."""
    for v in values:
        m = _TWO_DECIMALS.match((v or "").strip())
        if m and m.group(1) not in ("25", "75"):
            return True
    return False

SHAPES = ("RoundedRectangle", "Rectangle", "Oval", "Capsule", "Hexagon", "Line", "None")
IMAGE_TYPES = {
    "png": "urn:mindjet:PngImage", "jpg": "urn:mindjet:JpegImage", "jpeg": "urn:mindjet:JpegImage",
    "gif": "urn:mindjet:GifImage", "bmp": "urn:mindjet:BmpImage",
}
_VIEW_ORDER = ["Collapsed", "Color", "SubTopicShape"]

_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
    '<ap:Map xmlns:ap="{ap}" xmlns:cor="{cor}" xmlns:pri="{pri}" xmlns:xsi="{xsi}" '
    'xsi:schemaLocation="{ap} {ap} {cor} {cor} {dlt} {dlt} {pri} {pri}">'
    '<ap:OneTopic><ap:Topic OId="{oid}">'
    '<ap:Text PlainText="{text}" ReadOnly="false"><ap:Font/></ap:Text>'
    "</ap:Topic></ap:OneTopic></ap:Map>"
)


def normalize_shape(value: str | None) -> str | None:
    if not value:
        return None
    v = value.rsplit(":", 1)[-1].lower()
    if "round" in v:
        return "RoundedRectangle"
    if "oval" in v or "ellipse" in v or "circle" in v:
        return "Oval"
    if "capsule" in v or "pill" in v:
        return "Capsule"
    if "hex" in v:
        return "Hexagon"
    if "line" in v:
        return "Line"
    if "none" in v or "nobox" in v:
        return "None"
    if "rect" in v:
        return "Rectangle"
    return "RoundedRectangle"


def _parse_date(value: str | None) -> str | None:
    if not value:
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def assign_sides(topics: list) -> dict:
    """Decide left/right placement of main topics in a balanced map.

    Uses the sign of each topic's stored Offset when present; otherwise the
    first half goes to the right and the rest to the left (clockwise order).
    """
    sides: dict = {}
    if not topics:
        return sides
    if not any(t.offset is not None for t in topics):
        k = math.ceil(len(topics) / 2)
        for i, t in enumerate(topics):
            sides[t.oid] = 1 if i < k else -1
        return sides
    right = left = 0
    for t in topics:
        off = t.offset
        if off is not None:
            s = -1 if off[0] < 0 else 1
            sides[t.oid] = s
            if s > 0:
                right += 1
            else:
                left += 1
    for t in topics:
        if t.oid not in sides:
            s = 1 if right <= left else -1
            sides[t.oid] = s
            if s > 0:
                right += 1
            else:
                left += 1
    return sides


# =============================================================================
class Topic:
    """A topic of the map.  ``kind`` is one of central/child/floating/callout."""

    def __init__(self, doc: "MapDocument", el: ET.Element, parent: "Topic | None",
                 kind: str, container: ET.Element | None):
        self.doc = doc
        self.el = el
        self.parent = parent
        self.kind = kind
        self.container = container
        self.children: list[Topic] = []
        self.floating: list[Topic] = []
        self.callouts: list[Topic] = []

    def __repr__(self) -> str:
        return f"<Topic {self.text!r} {self.kind}>"

    # ------------------------------------------------------------ structure
    @property
    def oid(self) -> str:
        return self.el.get("OId", "")

    @property
    def is_central(self) -> bool:
        return self.kind == "central"

    @property
    def is_main(self) -> bool:
        return self.kind == "child" and self.parent is not None and self.parent.is_central

    @property
    def depth(self) -> int:
        d, t = 0, self
        while t.parent is not None:
            d, t = d + 1, t.parent
        return d

    def ancestors(self) -> Iterator["Topic"]:
        t = self.parent
        while t is not None:
            yield t
            t = t.parent

    def is_ancestor_of(self, other: "Topic") -> bool:
        return any(a is self for a in other.ancestors())

    def iter_subtree(self, floating: bool = True, callouts: bool = True) -> Iterator["Topic"]:
        yield self
        for c in self.children:
            yield from c.iter_subtree(floating, callouts)
        if callouts:
            for c in self.callouts:
                yield from c.iter_subtree(floating, callouts)
        if floating:
            for f in self.floating:
                yield from f.iter_subtree(floating, callouts)

    def siblings(self) -> list["Topic"]:
        if self.parent is None:
            return [self]
        return {"child": self.parent.children, "floating": self.parent.floating,
                "callout": self.parent.callouts}[self.kind]

    def index_in_parent(self) -> int:
        sib = self.siblings()
        return next(i for i, t in enumerate(sib) if t is self)

    # ------------------------------------------------------------ helpers
    def _ensure(self, name: str) -> ET.Element:
        return ensure_child(self.el, name, TOPIC_ORDER)

    def _remove(self, name: str) -> None:
        for e in self.el.findall(ap(name)):
            self.el.remove(e)

    def _view_el(self, name: str, create: bool = False) -> ET.Element | None:
        vg = self.el.find(ap("TopicViewGroup"))
        if vg is not None:
            e = vg.find(ap(name))
            if e is not None:
                return e
        e = self.el.find(ap(name))
        if e is not None or not create:
            return e
        if vg is None:
            vg = self._ensure("TopicViewGroup")
            vg.set("ViewIndex", "0")
        return ensure_child(vg, name, _VIEW_ORDER)

    # ------------------------------------------------------------ text & font
    @property
    def text(self) -> str:
        t = self.el.find(ap("Text"))
        return t.get("PlainText", "") if t is not None else ""

    @text.setter
    def text(self, value: str) -> None:
        t = self._ensure("Text")
        t.set("PlainText", value)
        for c in list(t):
            if local(c.tag) != "Font":  # stale rich-text runs would override PlainText
                t.remove(c)
        if t.find(ap("Font")) is None:
            ET.SubElement(t, ap("Font"))

    def _font(self, create: bool = False) -> ET.Element | None:
        t = self.el.find(ap("Text"))
        if t is None:
            if not create:
                return None
            t = self._ensure("Text")
            t.set("PlainText", "")
        f = t.find(ap("Font"))
        if f is None and create:
            f = ET.SubElement(t, ap("Font"))
        return f

    def _font_get(self, attr: str) -> str | None:
        f = self._font()
        return None if f is None else f.get(attr)

    def _font_set(self, attr: str, value: str | None) -> None:
        if value is None:
            f = self._font()
            if f is not None:
                f.attrib.pop(attr, None)
        else:
            self._font(create=True).set(attr, value)

    def _font_bool(self, attr):
        return parse_bool(self._font_get(attr))

    def _set_font_bool(self, attr, value):
        self._font_set(attr, None if value is None else fmt_bool(value))

    bold = property(lambda s: s._font_bool("Bold"), lambda s, v: s._set_font_bool("Bold", v))
    italic = property(lambda s: s._font_bool("Italic"), lambda s, v: s._set_font_bool("Italic", v))
    underline = property(lambda s: s._font_bool("Underline"), lambda s, v: s._set_font_bool("Underline", v))
    strikethrough = property(lambda s: s._font_bool("Strikethrough"),
                             lambda s, v: s._set_font_bool("Strikethrough", v))

    @property
    def font_name(self) -> str | None:
        return self._font_get("Name") or None

    @font_name.setter
    def font_name(self, value: str | None) -> None:
        self._font_set("Name", value or None)

    @property
    def font_size(self) -> float | None:
        v = self._font_get("Size")
        try:
            return float(v) if v else None
        except ValueError:
            return None

    @font_size.setter
    def font_size(self, value: float | None) -> None:
        self._font_set("Size", None if not value else f"{value:g}")

    @property
    def text_color(self) -> str | None:
        return argb_to_rgb(self._font_get("Color"))

    @text_color.setter
    def text_color(self, value: str | None) -> None:
        self._font_set("Color", None if value is None else rgb_to_argb(value))

    # ------------------------------------------------------------ view properties
    def _color_get(self, attr: str) -> str | None:
        e = self._view_el("Color")
        return argb_to_rgb(e.get(attr)) if e is not None else None

    def _color_set(self, attr: str, value: str | None) -> None:
        if value is None:
            e = self._view_el("Color")
            if e is not None:
                e.attrib.pop(attr, None)
        else:
            self._view_el("Color", create=True).set(attr, rgb_to_argb(value))

    fill_color = property(lambda s: s._color_get("FillColor"), lambda s, v: s._color_set("FillColor", v))
    line_color = property(lambda s: s._color_get("LineColor"), lambda s, v: s._color_set("LineColor", v))

    @property
    def collapsed(self) -> bool:
        e = self._view_el("Collapsed")
        return bool(e is not None and parse_bool(e.get("Collapsed")))

    @collapsed.setter
    def collapsed(self, value: bool) -> None:
        if not value and self._view_el("Collapsed") is None:
            return
        self._view_el("Collapsed", create=True).set("Collapsed", fmt_bool(bool(value)))

    @property
    def shape(self) -> str | None:
        e = self._view_el("SubTopicShape")
        return normalize_shape(e.get("SubTopicShape")) if e is not None else None

    @shape.setter
    def shape(self, value: str | None) -> None:
        if value is None:
            e = self._view_el("SubTopicShape")
            if e is not None:
                e.attrib.pop("SubTopicShape", None)
        else:
            self._view_el("SubTopicShape", create=True).set("SubTopicShape", "urn:mindjet:" + value)

    def clear_formatting(self) -> None:
        f = self._font()
        if f is not None:
            for a in ("Bold", "Italic", "Underline", "Strikethrough", "Name", "Size", "Color"):
                f.attrib.pop(a, None)
        self.fill_color = None
        self.line_color = None
        self.shape = None

    # ------------------------------------------------------------ position
    @property
    def offset(self) -> tuple[float, float] | None:
        """Position relative to the parent topic, in pixels (MindManager stores millimetres)."""
        e = self.el.find(ap("Offset"))
        if e is None:
            return None
        raw = (e.get("CX", "0"), e.get("CY", "0"))
        try:
            x, y = float(raw[0]), float(raw[1])
        except ValueError:
            return None
        if _legacy_pixels(raw):
            return x, y
        return x * MM, y * MM

    def set_offset(self, cx: float, cy: float) -> None:
        """Set the position relative to the parent topic (pixels)."""
        e = self._ensure("Offset")
        e.set("CX", _num(cx / MM))
        e.set("CY", _num(cy / MM))

    def clear_offset(self) -> None:
        self._remove("Offset")

    # ------------------------------------------------------------ notes
    def _notes_data(self) -> ET.Element | None:
        g = self.el.find(ap("NotesGroup"))
        return None if g is None else g.find(ap("NotesXhtmlData"))

    @property
    def has_notes(self) -> bool:
        g = self.el.find(ap("NotesGroup"))
        if g is None:
            return False
        return bool(self.notes_plain.strip()) or any(e.tag == xh("img") for e in g.iter())

    @property
    def notes_html(self) -> str:
        d = self._notes_data()
        if d is None:
            g = self.el.find(ap("NotesGroup"))
            if g is not None:
                for e in g.iter():
                    if e.get("PreviewPlainText"):
                        return _notes.plain_to_html(e.get("PreviewPlainText"))
            return ""
        html_el = d.find(xh("html"))
        if html_el is None:
            return _notes.plain_to_html(d.get("PreviewPlainText", ""))
        return _notes.xhtml_to_html(html_el)

    @property
    def notes_plain(self) -> str:
        d = self._notes_data()
        if d is None:
            g = self.el.find(ap("NotesGroup"))
            if g is not None:
                for e in g.iter():
                    if e.get("PreviewPlainText"):
                        return e.get("PreviewPlainText")
            return ""
        html_el = d.find(xh("html"))
        if html_el is not None:
            return _notes.xhtml_to_plain(html_el)
        return d.get("PreviewPlainText", "")

    def set_notes(self, html: str | None, plain: str | None = None) -> None:
        if not html:
            self._remove("NotesGroup")
            return
        xhtml_el = _notes.html_to_xhtml(html)
        if plain is None:
            plain = _notes.xhtml_to_plain(xhtml_el)
        if not plain.strip() and not any(e.tag == xh("img") for e in xhtml_el.iter()):
            self._remove("NotesGroup")
            return
        g = self._ensure("NotesGroup")
        for c in list(g):
            g.remove(c)
        d = ET.SubElement(g, ap("NotesXhtmlData"), {"PreviewPlainText": plain})
        d.append(xhtml_el)

    # ------------------------------------------------------------ hyperlink
    @property
    def hyperlink(self) -> str | None:
        e = self.el.find(ap("Hyperlink"))
        return (e.get("Url") or None) if e is not None else None

    @hyperlink.setter
    def hyperlink(self, url: str | None) -> None:
        if not url:
            self._remove("Hyperlink")
            return
        e = self._ensure("Hyperlink")
        e.set("Url", url)
        if "Absolute" not in e.attrib:
            e.set("Absolute", "true")

    # ------------------------------------------------------------ icons
    def _icons_container(self, create: bool = False) -> ET.Element | None:
        g = self.el.find(ap("IconsGroup"))
        if g is None:
            if not create:
                return None
            g = self._ensure("IconsGroup")
        c = g.find(ap("Icons"))
        if c is None and create:
            c = ET.SubElement(g, ap("Icons"))
        return c

    @property
    def icons(self) -> list[str]:
        c = self._icons_container()
        if c is None:
            return []
        return [e.get("IconType") or "custom" for e in c.findall(ap("Icon"))]

    def has_icon(self, icon_type: str) -> bool:
        return icon_type in self.icons

    def add_icon(self, icon_type: str) -> None:
        if self.has_icon(icon_type):
            return
        c = self._icons_container(create=True)
        ET.SubElement(c, ap("Icon"), {XSI_TYPE: "ap:StockIcon", "IconType": icon_type})

    def remove_icon(self, icon_type: str) -> None:
        c = self._icons_container()
        if c is None:
            return
        for e in c.findall(ap("Icon")):
            if e.get("IconType") == icon_type:
                c.remove(e)
        if not c.findall(ap("Icon")):
            self._remove("IconsGroup")

    def clear_icons(self) -> None:
        self._remove("IconsGroup")

    # ------------------------------------------------------------ task info
    def _task(self, create: bool = False) -> ET.Element | None:
        e = self.el.find(ap("Task"))
        if e is None and create:
            e = self._ensure("Task")
        return e

    def _task_set(self, attr: str, value: str | None) -> None:
        if value is None or value == "":
            e = self._task()
            if e is None:
                return
            e.attrib.pop(attr, None)
            if not e.attrib and len(e) == 0:
                self.el.remove(e)
        else:
            self._task(create=True).set(attr, value)

    def _task_get(self, attr: str) -> str | None:
        e = self._task()
        return None if e is None else e.get(attr)

    @property
    def priority(self) -> int | None:
        m = re.search(r"Prio(\d)", self._task_get("TaskPriority") or "")
        return int(m.group(1)) if m else None

    @priority.setter
    def priority(self, value: int | None) -> None:
        self._task_set("TaskPriority", f"urn:mindjet:Prio{int(value)}" if value else None)

    @property
    def progress(self) -> int | None:
        v = self._task_get("TaskPercentage")
        try:
            return int(float(v)) if v not in (None, "") else None
        except ValueError:
            return None

    @progress.setter
    def progress(self, value: int | None) -> None:
        self._task_set("TaskPercentage", None if value is None else str(max(0, min(100, int(value)))))

    @property
    def start_date(self) -> str | None:
        return _parse_date(self._task_get("StartDate"))

    @start_date.setter
    def start_date(self, value: str | None) -> None:
        self._task_set("StartDate", f"{value}T00:00:00" if value else None)

    @property
    def due_date(self) -> str | None:
        return _parse_date(self._task_get("DueDate"))

    @due_date.setter
    def due_date(self, value: str | None) -> None:
        self._task_set("DueDate", f"{value}T00:00:00" if value else None)

    @property
    def resources(self) -> str | None:
        return self._task_get("Resources") or None

    @resources.setter
    def resources(self, value: str | None) -> None:
        self._task_set("Resources", value.strip() if value else None)

    # ------------------------------------------------------------ tags / text labels
    @property
    def labels(self) -> list[str]:
        g = self.el.find(ap("TextLabels"))
        if g is None:
            return []
        return [e.get("TextLabelName", "") for e in g.findall(ap("TextLabel")) if e.get("TextLabelName")]

    @labels.setter
    def labels(self, names: list[str]) -> None:
        wanted: list[str] = []
        for n in names:
            n = n.strip()
            if n and n not in wanted:
                wanted.append(n)
        g = self.el.find(ap("TextLabels"))
        if not wanted:
            if g is not None:
                self.el.remove(g)
            return
        if g is None:
            g = self._ensure("TextLabels")
        existing = {}
        for e in g.findall(ap("TextLabel")):
            name = e.get("TextLabelName", "")
            if name in wanted and name not in existing:
                existing[name] = e
            else:
                g.remove(e)
        for name in wanted:
            if name not in existing:
                ET.SubElement(g, ap("TextLabel"), {"TextLabelName": name})

    # ------------------------------------------------------------ image
    def _image_el(self) -> ET.Element | None:
        """The topic's <ap:Image>. MindManager keeps it in <ap:OneImage>; earlier
        OpenMMap builds wrote it directly under the topic."""
        one = self.el.find(ap("OneImage"))
        if one is not None:
            img = one.find(ap("Image"))
            if img is not None:
                return img
        return self.el.find(ap("Image"))

    def _image_in_mm(self, img: ET.Element) -> bool:
        """MindManager stores picture sizes in millimetres; old OpenMMap files used pixels."""
        return all(c is not img for c in self.el)

    @property
    def image_uri(self) -> str | None:
        """Key that identifies the topic's picture: its archive URI (mmarch://bin/...),
        or 'inline:<hash>' for base64 data kept inside the XML."""
        img = self._image_el()
        if img is None:
            return None
        for e in img.iter(cor("Uri")):
            if e.text and e.text.strip():
                return e.text.strip()
        b = img.find(".//" + cor("Base64"))
        if b is not None and (b.text or "").strip():
            return INLINE + hashlib.sha1(b.text.strip().encode("ascii", "ignore")).hexdigest()
        return None

    def image_bytes(self) -> bytes | None:
        """The picture's file data (PNG, JPEG, ...), or None if it is missing."""
        uri = self.image_uri
        if uri is None:
            return None
        if not uri.startswith(INLINE):
            return self.doc.get_part(uri)
        b = self._image_el().find(".//" + cor("Base64"))
        try:
            return base64.b64decode("".join((b.text or "").split()))
        except (ValueError, TypeError):
            return None

    @property
    def image_size(self) -> tuple[float, float] | None:
        """Displayed size of the picture in pixels, if the file stores one."""
        img = self._image_el()
        if img is None:
            return None
        sz = img.find(".//" + ap("ImageSize"))
        if sz is None:
            return None
        try:
            w, h = float(sz.get("Width", "0")), float(sz.get("Height", "0"))
        except ValueError:
            return None
        if self._image_in_mm(img):
            w, h = round(w * MM, 2), round(h * MM, 2)
        return w, h

    def set_image(self, data: bytes, ext: str, width: float | None = None,
                  height: float | None = None) -> None:
        """Replace the topic's picture. ``width``/``height`` are pixels."""
        ext = ext.lower().lstrip(".")
        uri = self.doc.add_part(data, ext)
        self.remove_image()
        one = self._ensure("OneImage")
        img = ET.SubElement(one, ap("Image"), {"OId": new_oid()})
        d = ET.SubElement(img, ap("ImageData"), {"ImageType": IMAGE_TYPES.get(ext, "urn:mindjet:PngImage")})
        u = ET.SubElement(d, cor("Uri"))
        u.text = uri
        if width and height:
            self.set_image_size(width, height)

    def set_image_size(self, width: float, height: float) -> None:
        """Change the displayed size (pixels) of the topic's picture; the picture data is unchanged."""
        img = self._image_el()
        if img is None:
            return
        if not self._image_in_mm(img):   # move an old-style image to where MindManager looks for it
            self.el.remove(img)
            self._ensure("OneImage").append(img)
        sz = img.find(ap("ImageSize"))
        if sz is None:
            sz = ET.Element(ap("ImageSize"))
            insert_ordered(img, sz, _IMAGE_ORDER)
        sz.set("Width", _num(width / MM))
        sz.set("Height", _num(height / MM))

    def remove_image(self) -> None:
        self._remove("OneImage")
        self._remove("Image")

    # ------------------------------------------------------------ attachments
    def _attachment_els(self) -> list:
        """(container, element) per attachment: MindManager's
        <ap:AttachmentGroup><ap:AttachmentData FileName=...>, then any old-style
        <ap:Attachments><ap:Attachment> written by earlier OpenMMap builds."""
        out: list = []
        g = self.el.find(ap("AttachmentGroup"))
        if g is not None:
            out += [(g, a) for a in g.findall(ap("AttachmentData"))]
        old = self.el.find(ap("Attachments"))
        if old is not None:
            out += [(old, a) for a in old.findall(ap("Attachment"))]
        return out

    @property
    def attachments(self) -> list[tuple[str, str | None]]:
        """(file name, archive URI or None) per attachment."""
        result: list = []
        for _g, a in self._attachment_els():
            uri = next((u.text.strip() for u in a.iter(cor("Uri")) if u.text and u.text.strip()), None)
            name = a.get("FileName") or (uri.rsplit("/", 1)[-1] if uri else "attachment")
            result.append((name, uri))
        return result

    def attachment_data(self, index: int) -> bytes | None:
        """The file data of attachment ``index``, from the archive or inline base64."""
        els = self._attachment_els()
        if not 0 <= index < len(els):
            return None
        a = els[index][1]
        uri = next((u.text.strip() for u in a.iter(cor("Uri")) if u.text and u.text.strip()), None)
        if uri:
            return self.doc.get_part(uri)
        b = a.find(".//" + cor("Base64"))
        try:
            return base64.b64decode("".join((b.text or "").split())) if b is not None else None
        except (ValueError, TypeError):
            return None

    def add_attachment(self, filename: str, data: bytes) -> None:
        ext = os.path.splitext(filename)[1].lstrip(".") or "bin"
        uri = self.doc.add_part(data, ext)
        g = self._ensure("AttachmentGroup")
        a = ET.Element(ap("AttachmentData"), {"FileName": os.path.basename(filename), "AttachmentId": new_oid()})
        insert_ordered(g, a, ["AttachmentData", "AttachmentsPermissions"])
        u = ET.SubElement(a, cor("Uri"))
        u.text = uri

    def remove_attachment(self, index: int) -> None:
        els = self._attachment_els()
        if not 0 <= index < len(els):
            return
        g, a = els[index]
        g.remove(a)
        if len(g) == 0:
            self.el.remove(g)

    # ------------------------------------------------------------ boundary
    def _boundary_el(self) -> ET.Element | None:
        """<ap:Boundary>, inside <ap:OneBoundary> (MindManager) or directly under the
        topic (files from older OpenMMap versions)."""
        one = self.el.find(ap("OneBoundary"))
        if one is not None:
            b = one.find(ap("Boundary"))
            if b is not None:
                return b
        return self.el.find(ap("Boundary"))

    @property
    def has_boundary(self) -> bool:
        return self._boundary_el() is not None

    @has_boundary.setter
    def has_boundary(self, value: bool) -> None:
        if value and not self.has_boundary:
            ET.SubElement(self._ensure("OneBoundary"), ap("Boundary"), {"OId": new_oid()})
        elif not value:
            self._remove("OneBoundary")
            self._remove("Boundary")

    @property
    def boundary_group(self) -> str | None:
        """Id shared by sibling topics drawn inside one common boundary.

        MindManager has no boundary around several siblings, so each of them keeps
        an ordinary boundary (what MindManager shows) tagged with this id in a
        <cor:Custom> element."""
        b = self._boundary_el()
        if b is None:
            return None
        tag = next((c for c in b.findall(cor("Custom")) if c.get("Uri") == BOUNDARY_GROUP_URI), None)
        return tag.get("Group") if tag is not None else None

    def set_boundary(self, group: str | None = None) -> None:
        """Give the topic a boundary, optionally as a member of a sibling group."""
        self.has_boundary = True
        b = self._boundary_el()
        for c in b.findall(cor("Custom")):
            if c.get("Uri") == BOUNDARY_GROUP_URI:
                b.remove(c)
        if group:
            used = {c.get("Index") for c in b.findall(cor("Custom"))}
            index = next(str(i) for i in range(len(used) + 1) if str(i) not in used)
            b.insert(0, ET.Element(cor("Custom"), {"Uri": BOUNDARY_GROUP_URI, "Index": index, "Group": group}))


# =============================================================================
class Relationship:
    """A relationship line between two topics (stored at map level)."""

    def __init__(self, doc: "MapDocument", el: ET.Element):
        self.doc = doc
        self.el = el

    @property
    def oid(self) -> str:
        return self.el.get("OId", "")

    def _group(self, index: int) -> ET.Element | None:
        groups = self.el.findall(ap("ConnectionGroup"))
        for g in groups:
            if g.get("Index") == str(index):
                return g
        if len(groups) > index and all(g.get("Index") is None for g in groups):
            return groups[index]
        return None

    def _ref(self, index: int) -> str | None:
        chosen = self._group(index)
        if chosen is None:
            return None
        for e in chosen.iter():
            if e.get("OIdRef"):
                return e.get("OIdRef")
        return None

    def _connection(self, index: int) -> ET.Element | None:
        g = self._group(index)
        return g.find(ap("Connection")) if g is not None else None

    @property
    def source(self) -> str | None:
        return self._ref(0)

    @property
    def target(self) -> str | None:
        return self._ref(1)

    # The line's shape is set by two control points, one per end, each stored as an
    # offset (CX, CY, millimetres) from the centre of that end's topic.
    def control(self, index: int) -> tuple[float, float] | None:
        """Control point of end ``index`` (0 source, 1 target) as a pixel offset from
        that topic's centre, or None when the line is routed automatically."""
        c = self._connection(index)
        if c is None or c.get("CX") is None or c.get("CY") is None:
            return None
        try:
            x, y = float(c.get("CX")), float(c.get("CY"))
        except ValueError:
            return None
        if abs(x) < 1e-6 and abs(y) < 1e-6:
            return None
        return x * MM, y * MM

    def set_controls(self, c0: tuple[float, float] | None, c1: tuple[float, float] | None) -> None:
        """Store both control points (pixel offsets); None for both makes the line automatic again."""
        for i, c in ((0, c0), (1, c1)):
            con = self._connection(i)
            if con is None:
                continue
            if c is None:
                con.attrib.pop("CX", None)
                con.attrib.pop("CY", None)
            else:
                con.set("CX", _num(c[0] / MM))
                con.set("CY", _num(c[1] / MM))
        self._set_auto_route()

    # Where the line meets each topic: EndPointCX/CY (millimetres) on each
    # <ap:Connection>, an offset from the topic's centre; 0, 0 means automatic.
    def end_point(self, index: int) -> tuple[float, float] | None:
        """Attachment point of end ``index`` as a pixel offset from that topic's
        centre, or None when the line picks it automatically."""
        c = self._connection(index)
        if c is None:
            return None
        try:
            x, y = float(c.get("EndPointCX") or 0), float(c.get("EndPointCY") or 0)
        except ValueError:
            return None
        if abs(x) < 1e-6 and abs(y) < 1e-6:
            return None
        return x * MM, y * MM

    def set_end_points(self, e0: tuple[float, float] | None, e1: tuple[float, float] | None) -> None:
        """Pin where the line meets each topic (pixel offsets); None leaves that end automatic."""
        for i, e in ((0, e0), (1, e1)):
            con = self._connection(i)
            if con is None:
                continue
            if e is None:
                if con.get("EndPointCX") is not None or con.get("EndPointCY") is not None:
                    con.set("EndPointCX", "0.")
                    con.set("EndPointCY", "0.")
            else:
                con.set("EndPointCX", _num(e[0] / MM))
                con.set("EndPointCY", _num(e[1] / MM))
        self._set_auto_route()

    def _set_auto_route(self) -> None:
        auto = (self.control(0) is None and self.control(1) is None
                and self.end_point(0) is None and self.end_point(1) is None)
        ar = self.el.find(ap("AutoRoute"))
        if ar is None:
            if auto:
                return
            ar = ET.Element(ap("AutoRoute"))
            insert_ordered(self.el, ar, RELATIONSHIP_ORDER)
        ar.set("AutoRouting", fmt_bool(auto))

    @property
    def line_shape(self) -> str | None:
        """'curved', 'angled' or 'straight' when this relationship has its own line
        shape; None when it follows the map's branch-line setting."""
        e = self.el.find(ap("RelationshipLineShape"))
        v = (e.get("LineShape") or "") if e is not None else ""
        v = v.rsplit(":", 1)[-1].lower()
        if v in ("bezier", "curved"):
            return "curved"
        if v == "straight":
            return "straight"
        if "angle" in v:         # Angled, RightAngle
            return "angled"
        return None

    @line_shape.setter
    def line_shape(self, value: str | None) -> None:
        e = self.el.find(ap("RelationshipLineShape"))
        if value is None:
            if e is not None:
                self.el.remove(e)
            return
        if e is None:
            e = ET.Element(ap("RelationshipLineShape"))
            insert_ordered(self.el, e, RELATIONSHIP_ORDER)
        e.set("LineShape", LINE_SHAPES[value])

    # The label is a topic of its own inside the relationship (<ap:FloatingTopics>),
    # the place the schema gives for text attached to a relationship.
    def _label_el(self) -> ET.Element | None:
        ft = self.el.find(ap("FloatingTopics"))
        return ft.find(ap("Topic")) if ft is not None else None

    @property
    def label(self) -> str:
        """Text shown on the relationship line ('' when it has none)."""
        el = self._label_el()
        return Topic(self.doc, el, None, "floating", None).text if el is not None else ""

    @label.setter
    def label(self, value: str) -> None:
        value = (value or "").strip()
        el = self._label_el()
        if not value:
            if el is not None:
                ft = self.el.find(ap("FloatingTopics"))
                ft.remove(el)
                if len(ft) == 0:
                    self.el.remove(ft)
            return
        if el is None:
            ft = ensure_child(self.el, "FloatingTopics", RELATIONSHIP_ORDER)
            ft.append(MapDocument.new_topic_element(value))
        else:
            Topic(self.doc, el, None, "floating", None).text = value


# =============================================================================
class MapDocument:
    """A MindManager map loaded from / saved to an .mmap file."""

    def __init__(self) -> None:
        self.map_el: ET.Element | None = None
        self.parts: dict[str, bytes] = {}
        self.doc_part_name = DOCUMENT_XML
        self.prefixes: dict = {}
        self.path: str | None = None
        self.root: Topic | None = None
        self.relationships: list[Relationship] = []
        self._index: dict[str, Topic] = {}
        self._added_parts: set[str] = set()

    # ------------------------------------------------------------ construction / IO
    @classmethod
    def new(cls, text: str = "Central Topic") -> "MapDocument":
        doc = cls()
        xml = _TEMPLATE.format(ap=AP_NS, cor=COR_NS, pri=PRI_NS, xsi=XSI_NS, dlt=DLT_NS,
                               oid=new_oid(), text=_escape(text, quote=True))
        doc._set_xml(xml.encode("utf-8"))
        return doc

    @classmethod
    def load(cls, path: str) -> "MapDocument":
        with open(path, "rb") as fh:
            raw = fh.read()
        doc = cls.from_bytes(raw)
        doc.path = path
        return doc

    @classmethod
    def from_bytes(cls, raw: bytes) -> "MapDocument":
        doc = cls()
        if zipfile.is_zipfile(io.BytesIO(raw)):
            xml_data = None
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    data = z.read(info.filename)
                    if xml_data is None and info.filename.lower() == "document.xml":
                        xml_data = data
                        doc.doc_part_name = info.filename
                    else:
                        doc.parts[info.filename] = data
            if xml_data is None:
                raise MapFormatError("Not a MindManager map: Document.xml is missing.")
        else:
            xml_data = raw  # an extracted Document.xml
        doc._set_xml(xml_data)
        return doc

    def _set_xml(self, data: bytes) -> None:
        try:
            self.prefixes = scan_namespaces(data)
            register_prefixes(self.prefixes)
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            raise MapFormatError(f"Invalid map XML: {exc}") from exc
        if local(root.tag) != "Map":
            raise MapFormatError("Not a MindManager map: root element is not <ap:Map>.")
        self.map_el = root
        self._upgrade_old_openmmap()
        self.refresh()

    def _upgrade_old_openmmap(self) -> None:
        """Fix what earlier OpenMMap builds wrote in a way MindManager does not read.

        Pictures, boundaries and attachments move to the elements MindManager
        uses, and pixel offsets and picture sizes become millimetres. Maps written
        by MindManager have none of these, so they are left exactly as they are."""
        for el in list(self.map_el.iter(ap("Topic"))):
            t = Topic(self, el, None, "child", None)
            off = el.find(ap("Offset"))
            if off is not None and _legacy_pixels((off.get("CX"), off.get("CY"))):
                t.set_offset(*t.offset)
            img = el.find(ap("Image"))
            if img is not None and el.find(ap("OneImage")) is None:
                size = t.image_size
                if size and size[0] > 0 and size[1] > 0:
                    t.set_image_size(*size)            # moves it and stores millimetres
                else:
                    el.remove(img)
                    t._ensure("OneImage").append(img)
            b = el.find(ap("Boundary"))
            if b is not None and el.find(ap("OneBoundary")) is None:
                el.remove(b)
                t._ensure("OneBoundary").append(b)
            old = el.find(ap("Attachments"))
            if old is not None:
                group = t._ensure("AttachmentGroup")
                for a in old.findall(ap("Attachment")):
                    data = a.find(ap("AttachmentData"))
                    if data is None:
                        continue
                    a.remove(data)
                    if a.get("FileName") and not data.get("FileName"):
                        data.set("FileName", a.get("FileName"))
                    insert_ordered(group, data, ["AttachmentData", "AttachmentsPermissions"])
                el.remove(old)
                if len(group) == 0:
                    el.remove(group)

    def to_xml(self) -> bytes:
        register_prefixes(DEFAULT_PREFIXES)
        register_prefixes(self.prefixes)
        used: set = set()
        for el in self.map_el.iter():
            if isinstance(el.tag, str) and el.tag.startswith("{"):
                used.add(el.tag[1:].split("}")[0])
            for k in el.attrib:
                if k.startswith("{"):
                    used.add(k[1:].split("}")[0])
        # Keep declarations of namespaces the original file declared but that are
        # only referenced from attribute values (e.g. xsi:schemaLocation).
        extra = {f"xmlns:{p}": u for p, u in self.prefixes.items() if p and u not in used}
        for k, v in extra.items():
            self.map_el.set(k, v)
        try:
            body = ET.tostring(self.map_el, encoding="unicode")
        finally:
            for k in extra:
                self.map_el.attrib.pop(k, None)
        return ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + body).encode("utf-8")

    def save(self, path: str | None = None, preview_png: bytes | None = None) -> None:
        path = path or self.path
        if not path:
            raise ValueError("No file name given")
        self._prune_unused_parts()
        xml = self.to_xml()
        parts = dict(self.parts)
        if preview_png is not None:
            name = next((n for n in parts if n.lower() == "preview.png"), "Preview.png")
            parts[name] = preview_png
        folder = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(prefix=".~", suffix=".mmap", dir=folder)
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(self.doc_part_name, xml)
                for name, data in parts.items():
                    z.writestr(name, data)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        self.path = path

    # ------------------------------------------------------------ undo support
    def snapshot(self) -> bytes:
        return ET.tostring(self.map_el)

    def restore(self, data: bytes) -> None:
        self.map_el = ET.fromstring(data)
        self.refresh()

    # ------------------------------------------------------------ wrapper tree
    def refresh(self) -> None:
        """Rebuild the Topic wrapper tree from the XML (after structural edits)."""
        self._index = {}
        one = self.map_el.find(ap("OneTopic"))
        if one is None:
            one = ET.Element(ap("OneTopic"))
            self.map_el.insert(0, one)
        cel = one.find(ap("Topic"))
        if cel is None:
            cel = self.new_topic_element("Central Topic")
            one.append(cel)
        self.root = self._build(cel, None, "central", one)
        # Some files keep floating topics at map level.
        mf = self.map_el.find(ap("FloatingTopics"))
        if mf is not None:
            for fel in mf.findall(ap("Topic")):
                self.root.floating.append(self._build(fel, self.root, "floating", mf))
        rels = self.map_el.find(ap("Relationships"))
        self.relationships = []
        if rels is not None:
            for rel in rels.findall(ap("Relationship")):
                if not rel.get("OId"):
                    rel.set("OId", new_oid())
                self.relationships.append(Relationship(self, rel))

    def _build(self, el, parent, kind, container) -> Topic:
        oid = el.get("OId")
        if not oid or oid in self._index:
            el.set("OId", new_oid())
        t = Topic(self, el, parent, kind, container)
        self._index[t.oid] = t
        for name, k, lst in (("SubTopics", "child", t.children),
                             ("FloatingTopics", "floating", t.floating),
                             ("Callouts", "callout", t.callouts)):
            cont = el.find(ap(name))
            if cont is not None:
                for cel in cont.findall(ap("Topic")):
                    lst.append(self._build(cel, t, k, cont))
        return t

    # ------------------------------------------------------------ queries
    def topic(self, oid: str | None) -> Topic | None:
        return self._index.get(oid) if oid else None

    def all_topics(self) -> Iterator[Topic]:
        return self.root.iter_subtree()

    def relationship(self, oid: str) -> Relationship | None:
        return next((r for r in self.relationships if r.oid == oid), None)

    def main_sides(self) -> dict:
        return assign_sides(self.root.children)

    # ------------------------------------------------------------ binary parts
    def get_part(self, uri: str | None) -> bytes | None:
        if not uri:
            return None
        name = uri[len(MMARCH):] if uri.startswith(MMARCH) else uri
        data = self.parts.get(name)
        if data is None:  # tolerate case differences
            low = name.lower()
            data = next((v for k, v in self.parts.items() if k.lower() == low), None)
        return data

    def add_part(self, data: bytes, ext: str) -> str:
        name = f"bin/{uuid.uuid4().hex}.{ext or 'bin'}"
        self.parts[name] = data
        self._added_parts.add(name)
        return MMARCH + name

    def _prune_unused_parts(self) -> None:
        """Drop binary parts this session added that nothing references any more."""
        if not self._added_parts:
            return
        refs = {(e.text or "").strip() for e in self.map_el.iter(cor("Uri"))}
        for name in list(self._added_parts):
            if MMARCH + name not in refs:
                self.parts.pop(name, None)
                self._added_parts.discard(name)

    # ------------------------------------------------------------ structural edits
    @staticmethod
    def new_topic_element(text: str = "") -> ET.Element:
        el = ET.Element(ap("Topic"), {"OId": new_oid()})
        t = ET.SubElement(el, ap("Text"), {"PlainText": text, "ReadOnly": "false"})
        ET.SubElement(t, ap("Font"))
        return el

    def _container_el(self, parent: Topic, kind: str) -> ET.Element:
        name = {"child": "SubTopics", "floating": "FloatingTopics", "callout": "Callouts"}[kind]
        return ensure_child(parent.el, name, TOPIC_ORDER)

    def _insert_el(self, parent: Topic, el: ET.Element, kind: str = "child", index: int | None = None,
                   before: Topic | None = None, after: Topic | None = None) -> None:
        cont = self._container_el(parent, kind)
        siblings = cont.findall(ap("Topic"))
        kids = list(cont)
        if before is not None and before.el in siblings:
            pos = kids.index(before.el)
        elif after is not None and after.el in siblings:
            pos = kids.index(after.el) + 1
        elif index is not None and 0 <= index < len(siblings):
            pos = kids.index(siblings[index])
        else:
            pos = len(kids)
        cont.insert(pos, el)

    def _detach(self, topic: Topic) -> None:
        cont = topic.container
        cont.remove(topic.el)
        if len(cont) == 0 and topic.parent is not None and cont in list(topic.parent.el):
            topic.parent.el.remove(cont)

    def insert_topic(self, parent: Topic, text: str = "", kind: str = "child", index: int | None = None,
                     before: Topic | None = None, after: Topic | None = None) -> Topic:
        el = self.new_topic_element(text)
        self._insert_el(parent, el, kind, index, before, after)
        self.refresh()
        return self._index[el.get("OId")]

    def add_parent(self, topic: Topic, text: str = "") -> Topic:
        """Insert a new topic between ``topic`` and its parent."""
        if topic.is_central:
            raise ValueError("The central topic cannot get a parent")
        new_el = self.new_topic_element(text)
        off = topic.offset
        cont = topic.container
        pos = list(cont).index(topic.el)
        cont.remove(topic.el)
        cont.insert(pos, new_el)
        if off is not None:
            new_el_topic = Topic(self, new_el, None, "child", cont)
            new_el_topic.set_offset(*off)
            if topic.kind != "floating":
                topic.clear_offset()
        sub = ensure_child(new_el, "SubTopics", TOPIC_ORDER)
        sub.append(topic.el)
        self.refresh()
        return self._index[new_el.get("OId")]

    def move(self, topic: Topic, new_parent: Topic, kind: str = "child", index: int | None = None,
             before: Topic | None = None, after: Topic | None = None) -> None:
        if topic.is_central:
            raise ValueError("The central topic cannot be moved")
        if new_parent is topic or topic.is_ancestor_of(new_parent):
            raise ValueError("Cannot move a topic into its own subtree")
        self._detach(topic)
        self._insert_el(new_parent, topic.el, kind, index, before, after)
        if kind == "child" and not new_parent.is_central:
            Topic(self, topic.el, None, kind, None).clear_offset()
        self.refresh()

    def delete(self, topics: list[Topic]) -> None:
        doomed = [t for t in topics if not t.is_central]
        doomed = [t for t in doomed if not any(o is not t and o.is_ancestor_of(t) for o in doomed)]
        removed: set = set()
        for t in doomed:
            removed.update(x.oid for x in t.iter_subtree())
            self._detach(t)
        self._remove_relationships_touching(removed)
        self.refresh()

    def arrange_main_topics(self, right: list[Topic], left: list[Topic]) -> None:
        """Reorder main topics: right side top->bottom, then left side bottom->top
        (MindManager's clockwise order) and store their side in the Offset."""
        cont = self.root.el.find(ap("SubTopics"))
        if cont is None:
            return
        ordered = right + list(reversed(left))
        positions = [i for i, e in enumerate(list(cont)) if e.tag == ap("Topic")]
        for t in ordered:
            cont.remove(t.el)
        start = positions[0] if positions else len(cont)
        for i, t in enumerate(ordered):
            cont.insert(start + i, t.el)
        for side, group in ((1, right), (-1, left)):
            n = len(group)
            for i, t in enumerate(group):
                t.set_offset(side * 160.0, (i - (n - 1) / 2) * 70.0)
        self.refresh()

    def sort_children(self, topic: Topic, key: str = "text", reverse: bool = False) -> None:
        if len(topic.children) < 2:
            return
        cont = topic.children[0].container
        kids = list(topic.children)

        def sort_key(t: Topic):
            if key == "priority":
                return (t.priority or 99, t.text.lower())
            if key == "progress":
                return (t.progress if t.progress is not None else -1, t.text.lower())
            if key == "due":
                return (t.due_date or "9999", t.text.lower())
            return t.text.lower()

        ordered = sorted(kids, key=sort_key, reverse=reverse)
        positions = [list(cont).index(t.el) for t in kids]
        for t in kids:
            cont.remove(t.el)
        for pos, t in zip(sorted(positions), ordered):
            cont.insert(pos, t.el)
        self.refresh()

    # ------------------------------------------------------------ relationships
    def add_relationship(self, source: Topic, target: Topic) -> Relationship:
        rels = ensure_child(self.map_el, "Relationships", ["OneTopic", "Relationships"])
        rel = ET.SubElement(rels, ap("Relationship"), {"OId": new_oid()})
        for idx, t in ((0, source), (1, target)):
            g = ET.SubElement(rel, ap("ConnectionGroup"), {"Index": str(idx)})
            c = ET.SubElement(g, ap("Connection"))
            ET.SubElement(c, ap("ObjectReference"), {"OIdRef": t.oid})
        self.refresh()
        return self.relationships[-1]

    def remove_relationship(self, oid: str) -> None:
        rels = self.map_el.find(ap("Relationships"))
        if rels is None:
            return
        for rel in rels.findall(ap("Relationship")):
            if rel.get("OId") == oid:
                rels.remove(rel)
        if len(rels) == 0:
            self.map_el.remove(rels)
        self.refresh()

    def _remove_relationships_touching(self, oids: set) -> None:
        rels = self.map_el.find(ap("Relationships"))
        if rels is None:
            return
        for rel in list(rels.findall(ap("Relationship"))):
            r = Relationship(self, rel)
            if r.source in oids or r.target in oids:
                rels.remove(rel)
        if len(rels) == 0:
            self.map_el.remove(rels)

    # ------------------------------------------------------------ clipboard
    def export_topics(self, topics: list[Topic]) -> bytes:
        """Serialise topics (with their subtrees and images) for the clipboard."""
        wrapper = ET.Element("{%s}Clip" % CLIP_NS)
        topics = [t for t in topics if not any(o is not t and o.is_ancestor_of(t) for o in topics)]
        uris: set = set()
        for t in topics:
            el = copy.deepcopy(t.el)
            wrapper.append(el)
            uris.update((u.text or "").strip() for u in el.iter(cor("Uri")))
        for uri in sorted(uris):
            data = self.get_part(uri)
            if data is not None:
                part = ET.SubElement(wrapper, "{%s}Part" % CLIP_NS, {"Uri": uri})
                part.text = base64.b64encode(data).decode("ascii")
        return ET.tostring(wrapper)

    def import_topics(self, parent: Topic, data: bytes, kind: str = "child", index: int | None = None,
                      after: Topic | None = None) -> list[str]:
        wrapper = ET.fromstring(data)
        for part in wrapper.findall("{%s}Part" % CLIP_NS):
            uri = part.get("Uri", "")
            if uri.startswith(MMARCH) and self.get_part(uri) is None:
                name = uri[len(MMARCH):]
                self.parts[name] = base64.b64decode(part.text or "")
                self._added_parts.add(name)
        new_ids = []
        anchor = after
        groups: dict = {}       # pasted boundary groups get fresh ids, apart from the originals
        for el in wrapper.findall(ap("Topic")):
            for e in el.iter():
                if e.get("OId"):
                    e.set("OId", new_oid())
                if e.tag == cor("Custom") and e.get("Uri") == BOUNDARY_GROUP_URI and e.get("Group"):
                    e.set("Group", groups.setdefault(e.get("Group"), new_oid()))
            if kind == "child" and not parent.is_central:
                off = el.find(ap("Offset"))
                if off is not None:
                    el.remove(off)
            self._insert_el(parent, el, kind, index, after=anchor)
            if index is not None:
                index += 1
            anchor = Topic(self, el, parent, kind, None) if anchor is not None else None
            new_ids.append(el.get("OId"))
        self.refresh()
        return new_ids

    def insert_outline(self, parent: Topic, nodes: list, kind: str = "child") -> list[str]:
        """Insert a nested outline ``[(text, notes, [children...]), ...]``."""
        new_ids = []

        def build(node) -> ET.Element:
            text, note, kids = node
            el = self.new_topic_element(text)
            if note:
                Topic(self, el, None, "child", None).set_notes(_notes.plain_to_html(note))
            if kids:
                sub = ensure_child(el, "SubTopics", TOPIC_ORDER)
                for k in kids:
                    sub.append(build(k))
            return el

        for node in nodes:
            el = build(node)
            self._insert_el(parent, el, kind)
            new_ids.append(el.get("OId"))
        self.refresh()
        return new_ids
