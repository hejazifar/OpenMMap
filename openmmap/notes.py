"""Conversion between MindManager XHTML notes and ordinary HTML.

MindManager stores topic notes as an XHTML fragment inside
``<ap:NotesXhtmlData>``.  Editors (e.g. Qt's QTextEdit) work with plain HTML,
so these helpers translate in both directions and keep the result well-formed.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html import escape
from html.parser import HTMLParser

from .ns import local, xh

VOID_TAGS = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr", "source"}
SKIP_TAGS = {"head", "style", "script", "title"}
ALLOWED_TAGS = {
    "p", "br", "span", "b", "strong", "i", "em", "u", "s", "strike", "del", "sub", "sup",
    "a", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "thead", "tbody",
    "tr", "td", "th", "img", "hr", "div", "pre", "code", "blockquote",
}
ALLOWED_ATTRS = {
    "href", "src", "alt", "title", "colspan", "rowspan", "style", "align", "width",
    "height", "border", "cellpadding", "cellspacing",
}
ALLOWED_STYLE = {
    "font-weight", "font-style", "text-decoration", "color", "background-color",
    "font-size", "font-family", "text-align", "vertical-align",
}
BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "pre", "blockquote", "table"}
STRUCTURAL = {"html", "body", "ul", "ol", "table", "tbody", "thead", "tr"}


def clean_style(style: str) -> str:
    keep = []
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        key, value = decl.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key in ALLOWED_STYLE and value:
            keep.append(f"{key}:{value}")
    return "; ".join(keep)


# ---------------------------------------------------------------- XHTML -> HTML
def _serialize(el: ET.Element, out: list) -> None:
    tag = local(el.tag)
    if not tag:  # comment / processing instruction
        return
    if tag == "head":
        return
    unwrap = tag in ("html", "body")
    if not unwrap:
        attrs = "".join(f' {local(k)}="{escape(v, quote=True)}"' for k, v in el.attrib.items())
        if tag in VOID_TAGS and len(el) == 0 and not (el.text or "").strip():
            out.append(f"<{tag}{attrs}/>")
            return
        out.append(f"<{tag}{attrs}>")
    if el.text:
        out.append(escape(el.text, quote=False))
    for child in el:
        _serialize(child, out)
        if child.tail:
            out.append(escape(child.tail, quote=False))
    if not unwrap:
        out.append(f"</{tag}>")


def xhtml_to_html(container: ET.Element) -> str:
    """Serialise an ``xhtml:html`` element (or any container) as namespace-free HTML."""
    out: list = []
    _serialize(container, out)
    return "".join(out)


def xhtml_to_plain(el: ET.Element) -> str:
    out: list = []

    def walk(e: ET.Element) -> None:
        tag = local(e.tag)
        if not tag or tag in SKIP_TAGS or tag == "head":
            return
        if tag == "br":
            out.append("\n")
        if tag == "li":
            out.append("• ")
        if e.text:
            out.append(re.sub(r"\s+", " ", e.text))
        for c in e:
            walk(c)
            if c.tail:
                out.append(re.sub(r"\s+", " ", c.tail))
        if tag in BLOCK_TAGS:
            out.append("\n")

    walk(el)
    text = "".join(out)
    lines = [line.strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# ---------------------------------------------------------------- HTML -> XHTML
class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = ET.Element(xh("html"))
        self.stack: list = [("html", self.root)]
        self.skip_depth = 0

    def _append_text(self, data: str) -> None:
        parent = self.stack[-1][1]
        if len(parent):
            last = parent[-1]
            last.tail = (last.tail or "") + data
        else:
            parent.text = (parent.text or "") + data

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.skip_depth:
            if tag not in VOID_TAGS:
                self.skip_depth += 1
            return
        if tag in SKIP_TAGS:
            if tag not in VOID_TAGS:
                self.skip_depth = 1
            return
        if tag in ("html", "body", "meta", "link"):
            return
        new_tag = tag
        clean: dict = {}
        if tag == "font":
            new_tag = "span"
            styles = []
            for k, v in attrs:
                if k == "color" and v:
                    styles.append(f"color:{v}")
                elif k == "face" and v:
                    styles.append(f"font-family:{v}")
            if styles:
                clean["style"] = "; ".join(styles)
        elif tag not in ALLOWED_TAGS:
            return  # unwrap unknown tags, keep their content
        else:
            for k, v in attrs:
                k = (k or "").lower()
                if k not in ALLOWED_ATTRS or v is None:
                    continue
                if k == "style":
                    v = clean_style(v)
                    if not v:
                        continue
                clean[k] = v
        el = ET.SubElement(self.stack[-1][1], xh(new_tag), clean)
        if tag not in VOID_TAGS:
            self.stack.append((tag, el))

    def handle_startendtag(self, tag, attrs):
        before = len(self.stack)
        self.handle_starttag(tag, attrs)
        if len(self.stack) > before:
            self.stack.pop()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_depth:
            if tag not in VOID_TAGS:
                self.skip_depth -= 1
            return
        if tag in VOID_TAGS or tag in ("html", "body"):
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.skip_depth or not data:
            return
        if not data.strip() and self.stack[-1][0] in STRUCTURAL:
            return
        self._append_text(data)


def html_to_xhtml(html: str) -> ET.Element:
    """Parse (possibly sloppy) HTML into a well-formed ``xhtml:html`` element."""
    builder = _Builder()
    builder.feed(html or "")
    builder.close()
    root = builder.root
    # Strip leading/trailing whitespace-only text at the root.
    if root.text and not root.text.strip():
        root.text = None
    return root


def plain_to_html(text: str) -> str:
    if not text:
        return ""
    return "".join(f"<p>{escape(line) if line else '<br/>'}</p>" for line in text.split("\n"))


def html_to_plain(html: str) -> str:
    return xhtml_to_plain(html_to_xhtml(html))
