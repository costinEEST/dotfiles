"""PowerPoint (.pptx): one unit per slide, its text then its speaker notes (standard library)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from readers import Extract, Unit, clean
from readers.office import REL, A, core_title, picture, rels

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
title = core_title


def shape_text(root: ET.Element, links: dict, only: tuple[str, ...] = ()) -> tuple[str, str]:
    """A slide's lines in order (one per paragraph or table cell) and its title. With `only`,
    just the placeholders of those types (the notes body)."""
    lines, heading = [], ""
    for shape in root.iter():
        if shape.tag not in (P + "sp", P + "graphicFrame", P + "pic"):
            continue
        ph = shape.find(f".//{P}nvPr/{P}ph")
        kind = ph.get("type", "body") if ph is not None else ""
        if only and kind not in only:
            continue
        for el in shape.iter():
            if el.tag == A + "p":
                line = "".join(t.text or "" for t in el.iter(A + "t")).strip()
                if line:
                    lines.append(line)
                    if kind in ("title", "ctrTitle") and not heading:
                        heading = line
            else:
                mark = picture(el, links)
                if mark:
                    lines.append(mark)
    return "\n".join(lines), heading


def read(path: Path, folder: Path, options: dict) -> Extract:
    units, toc = [], []
    with zipfile.ZipFile(path) as z:
        links = rels(z, "ppt/presentation.xml")
        order = [
            links[s.get(REL + "id", "")][0] for s in ET.fromstring(z.read("ppt/presentation.xml")).iter(P + "sldId")
        ]
        for n, part in enumerate(order, 1):
            root = ET.fromstring(z.read(part))
            slide_links = rels(z, part)
            text, heading = shape_text(root, slide_links)
            notes_part = next((t for t, kind in slide_links.values() if kind.endswith("/notesSlide")), None)
            if notes_part:
                notes, _ = shape_text(ET.fromstring(z.read(notes_part)), rels(z, notes_part), only=("body",))
                if notes:
                    text += "\n\nNotes:\n" + notes
            hidden = root.get("show") == "0"
            units.append(Unit(f"slide {n}" + (" (hidden)" if hidden else ""), clean(text)))
            first = heading or next((line for line in text.splitlines() if not line.startswith("[image:")), "")
            if first:
                toc.append({"depth": 0, "title": first[:80], "n": n})
    return Extract("slide", units, toc)
