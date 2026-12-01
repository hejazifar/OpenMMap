"""Generate examples/Sample.mmap using the OpenMMap library API.

Run:  python examples/make_sample.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from openmmap import MapDocument  # noqa: E402


def build() -> MapDocument:
    doc = MapDocument.new("Product Launch")
    root = doc.root
    root.set_notes("<p>Plan for the <b>Q3 launch</b>.</p><ul><li>Owner: Product team</li><li>Status: draft</li></ul>")

    research = doc.insert_topic(root, "Research")
    research.add_icon("urn:mindjet:MagnifyingGlass")
    for text, prio, prog in (("Customer interviews", 1, 100), ("Competitor scan", 2, 50), ("Pricing study", 3, 0)):
        t = doc.insert_topic(doc.topic(research.oid), text)
        t.priority, t.progress = prio, prog
    research = doc.topic(research.oid)
    research.children[0].labels = ["Customers", "Q2"]

    design = doc.insert_topic(doc.root, "Design")
    design.fill_color = "#e8f1ff"
    ux = doc.insert_topic(doc.topic(design.oid), "UX flows")
    ux.start_date, ux.due_date, ux.resources = "2026-01-05", "2026-01-30", "Dana, Lee"
    doc.insert_topic(doc.topic(design.oid), "Visual identity").add_icon("urn:mindjet:LightBulb")
    proto = doc.insert_topic(doc.topic(design.oid), "Prototype")
    proto.hyperlink = "https://example.org/prototype"
    for s in ("Clickable mock", "Usability test"):
        doc.insert_topic(doc.topic(proto.oid), s)

    build_t = doc.insert_topic(doc.root, "Build")
    for s in ("Backend API", "Mobile app", "Web app"):
        doc.insert_topic(doc.topic(build_t.oid), s)
    doc.topic(build_t.oid).has_boundary = True

    market = doc.insert_topic(doc.root, "Marketing")
    m = doc.topic(market.oid)
    m.add_icon("urn:mindjet:RedFlag")
    for s in ("Launch event", "Press kit", "Social campaign"):
        doc.insert_topic(doc.topic(market.oid), s)
    doc.topic(market.oid).children[2].add_icon("urn:mindjet:SmileyHappy")

    risks = doc.insert_topic(doc.root, "Risks")
    r = doc.topic(risks.oid)
    r.add_icon("urn:mindjet:Emergency")
    r.line_color = "#c0392b"
    for s in ("Supplier delays", "Budget overrun"):
        doc.insert_topic(doc.topic(risks.oid), s)

    budget = doc.insert_topic(doc.root, "Budget")
    b = doc.topic(budget.oid)
    b.add_icon("urn:mindjet:Dollar")
    for s in ("Hardware", "Agency fees", "Travel"):
        doc.insert_topic(doc.topic(budget.oid), s)
    doc.topic(budget.oid).collapsed = True

    root = doc.root
    right = [t for t in root.children[:3]]
    left = [t for t in root.children[3:]]
    doc.arrange_main_topics(right, list(reversed(left)))

    callout_parent = next(t for t in doc.all_topics() if t.text == "Backend API")
    doc.insert_topic(callout_parent, "Needs security review", kind="callout")

    note = doc.insert_topic(doc.root, "Open questions", kind="floating")
    note.set_offset(0, 330)
    doc.insert_topic(doc.topic(note.oid), "Launch date confirmed?")
    doc.insert_topic(doc.topic(note.oid), "Regional rollout order")

    src = next(t for t in doc.all_topics() if t.text == "Supplier delays")
    dst = next(t for t in doc.all_topics() if t.text == "Mobile app")
    doc.add_relationship(src, dst)
    return doc


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Sample.mmap")
    build().save(out)
    print("Wrote", out)
