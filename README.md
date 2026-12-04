# OpenMMap

An open-source desktop mind-map editor, written in Python and PySide6, that opens, edits and saves
**`.mmap` files**.

![OpenMMap main window](docs/screenshot.png)

OpenMMap edits the map's XML in place. Anything it does not understand (map styles, custom properties,
spreadsheets, add-in data and so on) is written back unchanged. Opening and saving a map in OpenMMap
does not strip out features it cannot display.

> MindManager is a trademark of its respective owner. OpenMMap is an independent project and is not
> affiliated with or endorsed by it.

## Quick start

Requires Python 3.10 or later.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python run.py                        # or: python -m openmmap path/to/map.mmap
```

To try it on a ready-made map, open `examples/Sample.mmap`. You can regenerate it with
`python examples/make_sample.py`.

You can also install it as a package with `pip install .`, which adds an `openmmap` command.

## Features

**Maps and topics**
- Central, main and sub topics, floating topics and callouts, each with any number of levels
- Hover over any topic to get a blue **+** on each side. The new topic lands where you click: toward the
  subtopics adds a subtopic, toward the parent adds a parent topic, and the other two add a topic
  before or after it.
- Relationships: dashed arrows between any two topics. Click **Relationship**, then the first topic,
  then the second; a dashed line follows the pointer while you choose. They use the same line style as
  the branches (curved, angled or straight), or their own (right-click → **Line shape**). Click a
  relationship to show its handles. Drag a round handle around its topic's outline to choose where
  the line meets that topic; drag a diamond handle or the line itself to reshape it. **Reset shape**
  on the right-click menu goes back to the automatic route. To label a relationship, double-click it,
  press F2 or start typing while it is selected (or right-click → **Add label**); the label sits on
  the middle of the line.
- Boundaries around a branch, or one boundary around several selected subtopics (select them, then
  **Boundary**)
- Collapse and expand with the − button that sits on the branch line where it splits (always visible;
  a collapsed branch shows its child count there); show 1–5 levels; expand or collapse all; show a
  single branch on its own
- Picture topics: paste a screenshot (Ctrl+V), drop an image file, or use **Insert → Picture topic** to
  add a subtopic that is just the picture, with no box. Resize it in the properties panel. Pictures in
  maps made with MindManager are shown at the size they were given there.
- Drag and drop to re-parent or reorder topics, move main topics to the other side, or drop on empty
  space to make a floating topic
- Cut, copy and paste whole branches, including their images, between maps. Pasting an indented text or
  Markdown outline creates topics; Ctrl+Shift+V puts a clipboard image inside the selected topic.
- Multi-line topic text, edited in place
- Unlimited open maps in tabs, plus undo and redo

**Topic content**
- Rich-text notes (bold, italic, underline, strikethrough, lists, colour, links), stored as MindManager
  XHTML notes
- Hyperlinks to web pages, files, or other topics (`#topic`)
- Task information: priority 1–9, percentage complete, start and due dates, resources
- Icons: smileys, flags, arrows and symbols. Icons the app doesn't recognise are still shown and kept.
- Tags (MindManager text labels)
- Images and file attachments, stored inside the `.mmap` archive

**Formatting**
- Topic shapes: rounded rectangle, rectangle, oval, capsule, hexagon, underline, or none
- Fill, line and text colours; font family and size; bold, italic, underline, strikethrough
- Four layouts: balanced mind map, right-only map, org chart, and tree/outline
- Four display themes: Colorful, Classic, Dark, Monochrome
- Branch lines curved, angled (right angles with sharp corners) or straight, and an option to draw all
  subtopics as boxes instead of underlined text (**View** menu; these are display settings and do not
  change the file)

**Working with files**
- Opens and saves `.mmap`. Saving also writes a fresh `Preview.png` thumbnail into the file.
- Imports FreeMind/Freeplane `.mm`, OPML, and Markdown or plain-text outlines
- Exports PNG, SVG, PDF, Markdown, text outline, OPML, FreeMind `.mm`, and a web page (a single `.html`
  file with the map as drawn, click to zoom, followed by a collapsible outline with notes, links and
  pictures)
- Prints the map
- Outline panel, find bar (searches text, notes and tags), recent files, and drag a file onto the window
  to open it

Press **F1** in the app for the full list of keyboard shortcuts. The most-used ones match MindManager's
conventions: Enter for a new topic, Insert or Tab for a subtopic, F2 to edit, Space to collapse,
Ctrl+Up/Down to reorder.

## Using the library without the GUI

The `openmmap` package can also be used on its own, without the GUI:

```python
from openmmap import MapDocument

doc = MapDocument.load("plan.mmap")
for topic in doc.all_topics():
    print("  " * topic.depth + topic.text, topic.priority, topic.notes_plain)

task = doc.insert_topic(doc.root, "New main topic")
task.priority = 1
task.due_date = "2026-12-24"
task.set_notes("<p>Created from <b>Python</b></p>")
doc.save("plan.mmap")
```

Exporters and importers are in `openmmap.converters`.

## File-format notes

An `.mmap` file is a ZIP archive. `Document.xml` holds the map; `bin/` holds embedded images and
attachments. The XML vocabulary handled here is the publicly observed MindManager schema:
`ap:Topic`, `ap:SubTopics`, `ap:Text`, `ap:NotesGroup`, `ap:Task`, `ap:IconsGroup`, `ap:Relationships`
and related elements.

Reading and round-tripping are designed to be safe. Elements and attributes that OpenMMap does not model
are left exactly where they were. Pictures, boundaries, attachments, topic positions and relationship
shapes (control points and end points) are written the way the schema says: MindManager ships its XML
schema inside every map, in the `xsd/` folder. Sizes and positions are stored in millimetres, as
MindManager does. The names of some stock icons are still best-effort: they were inferred from public
descriptions of the format and have not been checked against every MindManager version. If a map
edited here behaves unexpectedly in MindManager, please open an issue and attach a small sample file.

Earlier OpenMMap builds wrote pictures, boundaries and attachments where MindManager does not look,
and floating-topic positions in pixels. Such maps are corrected when they are opened, so saving them
once makes them display properly in MindManager.

MindManager has no boundary around several sibling topics. When you draw one in OpenMMap, each of those
topics gets an ordinary boundary, tagged with a shared group id in a `<cor:Custom>` element (the
schema's extension point). OpenMMap draws them as one boundary; MindManager shows one boundary around
each topic.

A relationship's label is stored as a topic inside the relationship (`<ap:FloatingTopics>` in
`<ap:Relationship>`), which is where the schema puts text attached to a relationship. OpenMMap always
draws it on the middle of the line and does not store a position for it. FreeMind/Freeplane export and
import carry it as the arrow's `MIDDLE_LABEL`.

## Project layout

```
openmmap/
  model.py        MapDocument / Topic / Relationship: read, edit and write .mmap (no GUI dependency)
  notes.py        XHTML <-> HTML conversion for notes
  converters.py   Markdown, OPML, FreeMind, HTML and text import/export
  ns.py           XML namespaces and helpers
  gui/
    main_window.py  menus, toolbar, tabs, docks, file handling
    editor.py       per-map controller: commands, undo/redo, selection, drag and drop, export
    canvas.py       QGraphicsScene and QGraphicsView (rendering, mouse and keyboard)
    layout.py       measuring and positioning topics for each layout
    items.py        topic, relationship and inline-editor graphics items
    panels.py       notes, properties and outline panels
    style.py        themes
    icons.py        vector-drawn icons (no bitmap assets)
tests/            pytest suite (core model + headless GUI smoke tests)
examples/         sample map generator
```

## Running the tests

```bash
pip install pytest
pytest
```

The GUI tests run headless using Qt's `offscreen` platform.

## Contributing

Issues and pull requests are welcome. The most useful contributions are small, anonymised `.mmap`
samples from different MindManager versions; each one makes it easier to confirm that maps round-trip
correctly.

## License

MIT. See [LICENSE](LICENSE).
