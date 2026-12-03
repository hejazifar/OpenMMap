"""Measuring and positioning topics (balanced map, right map, org chart, tree)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPixmap

from ..model import assign_sides
from .style import Theme, resolve_style

LAYOUTS = {
    "map": "Mind map (balanced)",
    "right": "Mind map (right)",
    "org": "Org chart (down)",
    "tree": "Tree / outline",
}

CONNECTOR_STYLES = {
    "curved": "Curved",
    "angled": "Angled (sharp corners)",
    "straight": "Straight",
}

ICON = 16.0
GAP = 4.0
IND = 13.0
TRUNK = 13.0            # distance from a topic's edge to the junction where its branch lines split
LIST_TRUNK = 8.5        # same, for the vertical spine of list / tree layouts
IMAGE_MAX = 220.0       # default largest side of an image shown together with text
IMAGE_LIMIT = 600.0     # upper bound for a stored size of an image shown with text
PICTURE_MAX = 360.0     # default largest side of a picture-only topic (e.g. a pasted screenshot)
PICTURE_LIMIT = 1600.0  # upper bound for a stored picture size
TEXT_FLAGS = int(Qt.TextWordWrap | Qt.AlignHCenter | Qt.AlignVCenter)


@dataclass(eq=False)
class Node:
    topic: object
    depth: int
    style: object
    parent: "Node | None" = None
    children: list = field(default_factory=list)
    callouts: list = field(default_factory=list)
    hidden: int = 0                 # number of children hidden because collapsed
    w: float = 0.0
    h: float = 0.0
    x: float = 0.0
    y: float = 0.0
    side: int = 1                   # 1 right, -1 left, 0 below
    child_dir: str = "right"        # where children/toggle go: right|left|down|list
    link: str = "h"                 # connector style from the parent: h|v|list|callout
    sub: float = 0.0                # extent of the subtree along the stacking axis
    text: str = ""
    text_rect: QRectF = field(default_factory=QRectF)
    image_rect: QRectF | None = None
    pixmap: QPixmap | None = None
    icons: list = field(default_factory=list)        # (QRectF, kind, value)
    indicators: list = field(default_factory=list)   # (QRectF, kind)
    labels: list = field(default_factory=list)       # (QRectF, text)
    task_rect: QRectF | None = None
    task_text: str = ""
    small_font: QFont | None = None
    list_mode: bool = False
    pre: float = 0.0                # space reserved above the topic for callouts
    placed: bool = False            # callout already positioned by its parent's layout
    image_only: bool = False        # picture without text: drawn as the picture itself, no box

    @property
    def oid(self) -> str:
        return self.topic.oid

    @property
    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    @property
    def anchor_y(self) -> float:
        """Local y where branch lines attach (bottom line for 'Line' topics)."""
        return self.h if self.style.shape == "Line" else self.h / 2

    @property
    def has_children(self) -> bool:
        return bool(self.children) or self.hidden > 0


@dataclass
class LayoutResult:
    root: Node
    nodes: list
    by_oid: dict
    connectors: list    # (parent Node, child Node, kind)
    mode: str


def _fmt_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return d.strftime("%d %b %Y") if d.year != date.today().year else d.strftime("%d %b")


class LayoutEngine:
    H_GAP_MAIN = 60.0
    H_GAP = 46.0                    # room for the collapse button on the line and the + button
    V_GAP_MAIN = 20.0
    V_GAP = 8.0
    ORG_V_GAP = 48.0
    ORG_H_GAP = 18.0
    LIST_INDENT = 24.0
    TREE_INDENT = 36.0

    def __init__(self, theme: Theme, mode: str, image_loader, box_subtopics: bool = False):
        self.theme = theme
        self.mode = mode if mode in LAYOUTS else "map"
        self.image_loader = image_loader
        self.box_subtopics = box_subtopics
        self.nodes: list[Node] = []

    # ------------------------------------------------------------ public
    def run(self, doc, focus_oid: str | None = None) -> LayoutResult:
        self.nodes = []
        root_topic = doc.topic(focus_oid) if focus_oid else None
        focused = root_topic is not None
        if root_topic is None:
            root_topic = doc.root
        root = self._build(root_topic, 0, QColor(self.theme.palette[0]), None)
        root.x, root.y = -root.w / 2, -root.h / 2
        if self.mode == "org":
            self._org(root)
        elif self.mode == "tree":
            self._tree(root)
        else:
            self._map(root, balanced=(self.mode == "map" and root_topic.is_central))
        if not focused:
            self._floating(doc, root)
        self._place_callouts()
        connectors = []
        for n in self.nodes:
            for c in n.children:
                connectors.append((n, c, c.link))
            for c in n.callouts:
                connectors.append((n, c, "callout"))
        return LayoutResult(root, list(self.nodes), {n.oid: n for n in self.nodes}, connectors, self.mode)

    # ------------------------------------------------------------ tree building
    def _build(self, topic, depth: int, branch: QColor, parent: Node | None) -> Node:
        style = resolve_style(self.theme, topic, depth, branch, self.box_subtopics)
        node = Node(topic=topic, depth=depth, style=style, parent=parent)
        self._measure(node)
        self.nodes.append(node)
        if topic.children:
            if topic.collapsed and depth > 0:
                node.hidden = len(topic.children)
            else:
                pal = self.theme.palette
                for i, c in enumerate(topic.children):
                    cb = QColor(pal[i % len(pal)]) if depth == 0 else style.branch
                    node.children.append(self._build(c, depth + 1, cb, node))
        for c in topic.callouts:
            co = self._build(c, depth + 1, style.branch, node)
            co.link = "callout"
            node.callouts.append(co)
        return node

    def _measure(self, node: Node) -> None:
        t, st = node.topic, node.style
        fm = QFontMetricsF(st.font)
        text = t.text or ""
        node.text = text
        shown = text if text.strip() else "   "
        br = fm.boundingRect(QRectF(0, 0, st.max_width, 100000), TEXT_FLAGS, shown)
        tw, th = br.width() + 2, max(br.height(), fm.height())

        icons = []
        if t.priority:
            icons.append(("priority", t.priority))
        if t.progress is not None:
            icons.append(("progress", t.progress))
        for ic in t.icons:
            icons.append(("icon", ic))
        inds = []
        if t.has_notes:
            inds.append("notes")
        if t.hyperlink:
            inds.append("link")
        if t.attachments:
            inds.append("attachment")

        small = QFont(st.font)
        small.setBold(False)
        small.setItalic(False)
        small.setUnderline(False)
        small.setStrikeOut(False)
        small.setPointSizeF(max(7.0, st.font.pointSizeF() * 0.78))
        node.small_font = small
        sfm = QFontMetricsF(small)

        labels = t.labels
        label_sizes = [(lbl, sfm.horizontalAdvance(lbl) + 12, sfm.height() + 2) for lbl in labels]
        labels_w = sum(w for _, w, _ in label_sizes) + 4 * max(0, len(label_sizes) - 1)
        labels_h = (max(h for _, _, h in label_sizes) + 4) if label_sizes else 0

        task_bits = []
        if t.start_date:
            task_bits.append("Start " + _fmt_date(t.start_date))
        if t.due_date:
            task_bits.append("Due " + _fmt_date(t.due_date))
        if t.resources:
            task_bits.append(t.resources)
        node.task_text = "  ·  ".join(task_bits)
        task_w = sfm.horizontalAdvance(node.task_text) + 4 if task_bits else 0
        task_h = sfm.height() + 2 if task_bits else 0

        pm = None
        img_w = img_h = 0.0
        if t.image_uri:
            pm = self.image_loader(t)
            if pm is None or pm.isNull():
                pm = None
        node.pixmap = pm
        # A picture without text (e.g. a pasted screenshot) is shown as the picture itself.
        image_only = pm is not None and not text.strip()
        node.image_only = image_only
        if pm is not None:
            size = t.image_size
            stored = bool(size and size[0] > 1 and size[1] > 1)
            dpr = pm.devicePixelRatio() or 1.0
            img_w, img_h = size if stored else (pm.width() / dpr, pm.height() / dpr)
            if image_only:
                cap = PICTURE_LIMIT if stored else PICTURE_MAX
            else:
                cap = IMAGE_LIMIT if stored else IMAGE_MAX
            scale = min(1.0, cap / max(img_w, 1), cap / max(img_h, 1))
            img_w, img_h = img_w * scale, img_h * scale

        pad_x, pad_y = st.pad_x, st.pad_y
        if image_only:
            tw = th = 0.0
            if t.shape is None:          # no box around the picture unless a shape was chosen
                st.shape, st.fill = "None", None
                pad_x = pad_y = 0.0

        icons_w = len(icons) * ICON + GAP * max(0, len(icons) - 1) + (GAP + 1 if icons else 0)
        inds_w = len(inds) * IND + 2 * max(0, len(inds) - 1) + (GAP + 1 if inds else 0)
        has_row = not image_only or bool(icons) or bool(inds)
        row_w = (icons_w + tw + inds_w) if has_row else 0.0
        row_h = max(th, ICON if icons else 0, IND if inds else 0) if has_row else 0.0
        content_w = max(row_w, img_w, labels_w, task_w)
        img_gap = 4 if (has_row or label_sizes or task_bits) else 0
        content_h = (img_h + img_gap if pm else 0) + row_h + labels_h + task_h

        w = content_w + 2 * pad_x
        h = content_h + 2 * pad_y
        if st.shape == "Oval":
            w, h = w * 1.18 + 6, h * 1.25 + 4
        elif st.shape == "Hexagon":
            w += h * 0.55
        elif st.shape == "Capsule":
            w += h * 0.45
        w = max(w, 16.0 if image_only else st.min_width)
        node.w, node.h = w, h

        y = (h - content_h) / 2
        node.image_rect = None
        if pm:
            node.image_rect = QRectF((w - img_w) / 2, y, img_w, img_h)
            y += img_h + img_gap
        x = (w - row_w) / 2
        node.icons = []
        for kind, value in icons:
            node.icons.append((QRectF(x, y + (row_h - ICON) / 2, ICON, ICON), kind, value))
            x += ICON + GAP
        if icons:
            x += 1
        node.text_rect = QRectF(x, y + (row_h - th) / 2, tw, th)
        x += tw + (GAP + 1 if inds else 0)
        node.indicators = []
        for kind in inds:
            node.indicators.append((QRectF(x, y + (row_h - IND) / 2, IND, IND), kind))
            x += IND + 2
        y += row_h
        node.labels = []
        if label_sizes:
            y += 3
            lx = (w - labels_w) / 2
            for lbl, lw, lh in label_sizes:
                node.labels.append((QRectF(lx, y, lw, lh), lbl))
                lx += lw + 4
            y += labels_h - 3
        node.task_rect = QRectF((w - task_w) / 2, y, task_w, task_h) if task_bits else None
        if image_only:   # where the in-place editor opens if text is added later
            node.text_rect = QRectF(0, h / 2 - 10, w, 20)

    # ------------------------------------------------------------ horizontal map
    def _map(self, root: Node, balanced: bool) -> None:
        kids = root.children
        if balanced:
            sides = assign_sides([k.topic for k in kids])
            right = [k for k in kids if sides[k.oid] > 0]
            left = list(reversed([k for k in kids if sides[k.oid] < 0]))
        else:
            right, left = list(kids), []
        root.child_dir = "right"
        for side, group in ((1, right), (-1, left)):
            for k in group:
                self._measure_h(k)
            total = sum(k.sub for k in group) + self.V_GAP_MAIN * max(0, len(group) - 1)
            y = -total / 2
            edge = root.x + root.w + self.H_GAP_MAIN if side > 0 else root.x - self.H_GAP_MAIN
            for k in group:
                k.link = "h"
                self._place_h(k, edge, y, side)
                y += k.sub + self.V_GAP_MAIN

    @staticmethod
    def _default_callouts(n: Node) -> list:
        return [co for co in n.callouts if co.topic.offset is None]

    def _measure_h(self, n: Node) -> float:
        cos = self._default_callouts(n)
        for co in cos:
            self._measure_h(co)
        n.pre = sum(co.sub + 8 for co in cos)
        if n.children:
            for c in n.children:
                self._measure_h(c)
            total = sum(c.sub for c in n.children) + self.V_GAP * (len(n.children) - 1)
            body = max(n.h, total)
        else:
            body = n.h
        n.sub = body + n.pre
        return n.sub

    def _place_h(self, n: Node, edge: float, top: float, side: int) -> None:
        n.side = side
        n.child_dir = "right" if side > 0 else "left"
        cy = top + n.pre + (n.sub - n.pre) / 2
        n.y = cy - n.h / 2
        n.x = edge if side > 0 else edge - n.w
        if n.children:
            total = sum(c.sub for c in n.children) + self.V_GAP * (len(n.children) - 1)
            y = cy - total / 2
            cedge = n.x + n.w + self.H_GAP if side > 0 else n.x - self.H_GAP
            for c in n.children:
                c.link = "h"
                self._place_h(c, cedge, y, side)
                y += c.sub + self.V_GAP
        # callouts without a stored position sit in the strip reserved above the topic
        y = top
        for co in self._default_callouts(n):
            self._place_h(co, n.x + n.w / 2 - co.w / 2, y, 1)
            co.link, co.placed = "callout", True
            y += co.sub + 8

    # ------------------------------------------------------------ org chart
    def _callout_width(self, n: Node) -> float:
        """Horizontal room needed for callouts placed beside the topic."""
        return sum(co.w + 24 for co in self._default_callouts(n))

    def _list_block(self, n: Node) -> float:
        return max(n.w + self._callout_width(n),
                   self.LIST_INDENT + max(c.w + self._callout_width(c) for c in n.children))

    def _measure_v(self, n: Node) -> float:
        n.list_mode = bool(n.children) and n.depth >= 1 and all(not c.children for c in n.children)
        own = n.w + 2 * self._callout_width(n)
        if not n.children:
            n.sub = own
        elif n.list_mode:
            n.sub = self._list_block(n)
        else:
            for c in n.children:
                self._measure_v(c)
            n.sub = max(own, sum(c.sub for c in n.children) + self.ORG_H_GAP * (len(n.children) - 1))
        return n.sub

    def _place_v(self, n: Node, left: float, top: float) -> None:
        n.side = 0
        n.y = top
        if n.list_mode:
            n.x = left + (n.sub - self._list_block(n)) / 2
            n.child_dir = "list"
            y = top + n.h + 9
            for c in n.children:
                c.link, c.side, c.child_dir = "list", 1, "right"
                c.x, c.y = n.x + self.LIST_INDENT, y
                y += c.h + 7
            return
        n.x = left + (n.sub - n.w) / 2
        n.child_dir = "down"
        if n.children:
            total = sum(c.sub for c in n.children) + self.ORG_H_GAP * (len(n.children) - 1)
            x = left + (n.sub - total) / 2
            for c in n.children:
                c.link = "v"
                self._place_v(c, x, top + n.h + self.ORG_V_GAP)
                x += c.sub + self.ORG_H_GAP

    def _org(self, root: Node) -> None:
        self._measure_v(root)
        self._place_v(root, -root.sub / 2, -root.h / 2)

    # ------------------------------------------------------------ tree
    def _tree(self, root: Node) -> None:
        def place(n: Node, x: float, y: float) -> float:
            n.x, n.y, n.side, n.child_dir = x, y, 1, "list"
            y += n.h + 8
            for c in n.children:
                c.link = "list"
                y = place(c, x + self.TREE_INDENT, y)
            return y

        place(root, root.x, root.y)

    # ------------------------------------------------------------ floating / callouts
    def _subtree_nodes(self, n: Node):
        yield n
        for c in n.children:
            yield from self._subtree_nodes(c)

    def _floating(self, doc, root: Node) -> None:
        if not doc.root.floating:
            return
        main_nodes = list(self.nodes)
        main_rect = QRectF()
        for m in main_nodes:
            main_rect = main_rect.united(m.rect)
        bottom = main_rect.bottom() + 60
        left = main_rect.left()
        for ft in doc.root.floating:
            fnode = self._build(ft, 1, QColor(self.theme.floating.border or self.theme.palette[0]), None)
            fnode.link = "floating"
            self._measure_h(fnode)
            off = ft.offset
            if off is not None:
                cx, cy = off
                top = cy - fnode.sub / 2
                edge = cx - fnode.w / 2
            else:
                top, edge = bottom, left
                bottom += fnode.sub + 30
            self._place_h(fnode, edge, top, 1)
            if off is not None and self.mode in ("org", "tree"):
                # Stored positions are relative to the mind-map layout; keep the
                # floating topic clear of the differently shaped org/tree layout.
                sub = subtree_rect(fnode)
                if sub.intersects(main_rect.adjusted(-20, -20, 20, 20)):
                    dy = bottom - sub.top()
                    for m in self._subtree_nodes(fnode):
                        m.y += dy
                    for co in self._default_callouts(fnode):
                        for m in self._subtree_nodes(co):
                            m.y += dy
                    bottom += sub.height() + 30

    def _place_callouts(self) -> None:
        for n in list(self.nodes):
            beside_x = n.x + n.w + 24
            above_y = n.y - 22
            for co in n.callouts:
                if co.placed:
                    continue
                self._measure_h(co)
                off = co.topic.offset
                if off is not None:
                    edge = n.x + n.w / 2 + off[0] - co.w / 2
                    top = n.y + n.h / 2 + off[1] - co.sub / 2
                elif n.depth == 0 and self.mode in ("map", "right"):
                    edge, top = n.x + n.w / 2 - co.w / 2, above_y - co.sub
                    above_y = top - 10
                else:  # beside the topic (org chart / tree), space was reserved
                    edge, top = beside_x, n.y + n.h / 2 - co.sub / 2
                    beside_x += co.w + 24
                self._place_h(co, edge, top, 1)
                co.link, co.placed = "callout", True


def subtree_rect(node: Node) -> QRectF:
    r = node.rect
    for c in node.children:
        r = r.united(subtree_rect(c))
    for c in node.callouts:
        r = r.united(subtree_rect(c))
    return r
