"""XML namespace constants and low-level helpers for the MindManager format."""
from __future__ import annotations

import base64
import io
import uuid
import xml.etree.ElementTree as ET

AP_NS = "http://schemas.mindjet.com/MindManager/Application/2003"
COR_NS = "http://schemas.mindjet.com/MindManager/Core/2003"
PRI_NS = "http://schemas.mindjet.com/MindManager/Primitive/2003"
DLT_NS = "http://schemas.mindjet.com/MindManager/Delta/2003"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XHTML_NS = "http://www.w3.org/1999/xhtml"

DEFAULT_PREFIXES = {
    "ap": AP_NS,
    "cor": COR_NS,
    "pri": PRI_NS,
    "xsi": XSI_NS,
    "xhtml": XHTML_NS,
}

XSI_TYPE = "{%s}type" % XSI_NS

# Canonical order of the child elements of <ap:Topic>, following MindManager's
# schema (the xsd files inside every .mmap).  New elements are inserted according
# to this order; existing elements are never moved.  "Callouts", "Boundary",
# "Image" and "Attachments" are names older OpenMMap versions wrote.
TOPIC_ORDER = [
    "SubTopics", "FloatingTopics", "Callouts", "OneBoundary", "Boundary", "OneImage", "Image",
    "TopicViewGroup", "Text", "Color", "NotesGroup", "Offset", "IconsGroup", "SubTopicShape",
    "TopicLayout", "SubTopicsShape", "Hyperlink", "Task", "Attachments", "AttachmentGroup",
    "TextLabels",
]
RELATIONSHIP_ORDER = [
    "ConnectionGroup", "FloatingTopics", "RelationshipViewGroup", "Color", "LineStyle", "AutoRoute",
    "RelationshipLineShape",
]
MM = 96.0 / 25.4                       # screen pixels per millimetre (MindManager stores mm)
MAP_ORDER = ["OneTopic", "Relationships"]


def register_prefixes(mapping: dict) -> None:
    """Register namespace prefixes so ElementTree writes them back unchanged."""
    for prefix, uri in mapping.items():
        if not prefix:
            continue
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:  # reserved prefix such as "ns0"
            pass


register_prefixes(DEFAULT_PREFIXES)


def ap(tag: str) -> str:
    return "{%s}%s" % (AP_NS, tag)


def cor(tag: str) -> str:
    return "{%s}%s" % (COR_NS, tag)


def xh(tag: str) -> str:
    return "{%s}%s" % (XHTML_NS, tag)


def local(tag) -> str:
    """Local name of an element tag ('' for comments / processing instructions)."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def new_oid() -> str:
    """A new MindManager style object id (base64 encoded GUID)."""
    return base64.b64encode(uuid.uuid4().bytes).decode("ascii")


def scan_namespaces(data: bytes) -> dict:
    """Return {prefix: uri} for every namespace declared in an XML document."""
    found: dict = {}
    for _event, (prefix, uri) in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
        found.setdefault(prefix, uri)
    return found


def insert_ordered(parent: ET.Element, el: ET.Element, order: list | None) -> None:
    name = local(el.tag)
    if not order or name not in order:
        parent.append(el)
        return
    rank = order.index(name)
    for i, child in enumerate(list(parent)):
        cname = local(child.tag)
        if cname in order and order.index(cname) > rank:
            parent.insert(i, el)
            return
    parent.append(el)


def ensure_child(parent: ET.Element, name: str, order: list | None = None) -> ET.Element:
    el = parent.find(ap(name))
    if el is None:
        el = ET.Element(ap(name))
        insert_ordered(parent, el, order)
    return el


def parse_bool(value) -> bool | None:
    if value is None:
        return None
    return value.strip().lower() in ("true", "1", "yes")


def fmt_bool(value: bool) -> str:
    return "true" if value else "false"


def argb_to_rgb(value: str | None) -> str | None:
    """'ffRRGGBB' -> '#rrggbb' (None for missing or fully transparent colours)."""
    if not value:
        return None
    v = value.strip().lstrip("#")
    try:
        int(v, 16)
    except ValueError:
        return None
    if len(v) == 8:
        if int(v[:2], 16) == 0:
            return None
        return "#" + v[2:].lower()
    if len(v) == 6:
        return "#" + v.lower()
    return None


def rgb_to_argb(rgb: str) -> str:
    return "ff" + rgb.strip().lstrip("#").lower()[-6:]
