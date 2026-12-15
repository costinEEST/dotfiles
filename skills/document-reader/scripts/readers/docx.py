"""Word (.docx): paragraphs, headings and tables in order, cut into parts at headings; the page
a part starts on when Word saved where its pages broke (standard library)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from readers import Block, Extract, chunk
from readers.office import core_title, picture, rels

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
title = core_title


def heading_levels(z: zipfile.ZipFile) -> dict[str, int]:
    """Style id -> heading level, from the outline level or the name ("heading 2", "Title")."""
    if "word/styles.xml" not in z.namelist():
        return {}
    levels = {}
    for style in ET.fromstring(z.read("word/styles.xml")).iter(W + "style"):
        sid = style.get(W + "styleId", "")
        name = (style.find(W + "name").get(W + "val", "") if style.find(W + "name") is not None else "").lower()
        outline = style.find(f"{W}pPr/{W}outlineLvl")
        m = re.fullmatch(r"heading (\d)", name)
        if outline is not None and int(outline.get(W + "val", "9")) < 9:
            levels[sid] = int(outline.get(W + "val", "0")) + 1
        elif m:
            levels[sid] = int(m.group(1))
        elif name == "title":
            levels[sid] = 1
    return levels


def paragraph(p: ET.Element, links: dict) -> tuple[str, int]:
    """A paragraph's text, and how many page breaks it holds."""
    words, breaks = [], 0
    for el in p.iter():
        if el.tag == W + "t":
            words.append(el.text or "")
        elif el.tag == W + "tab":
            words.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            if el.get(W + "type") == "page":
                breaks += 1
            words.append("\n")
        elif el.tag == W + "lastRenderedPageBreak":
            breaks += 1
        else:
            mark = picture(el, links)
            if mark:
                words.append(f" {mark} ")
    return "".join(words), breaks


def read(path: Path, folder: Path, options: dict) -> Extract:
    with zipfile.ZipFile(path) as z:
        levels = heading_levels(z)
        links = rels(z, "word/document.xml")
        body = ET.fromstring(z.read("word/document.xml")).find(W + "body")
    blocks: list[Block] = []
    page = 1
    paged = False

    def walk(parent: ET.Element) -> None:
        nonlocal page, paged
        for el in parent:
            if el.tag == W + "p":
                text, breaks = paragraph(el, links)
                style = el.find(f"{W}pPr/{W}pStyle")
                outline = el.find(f"{W}pPr/{W}outlineLvl")
                level = levels.get(style.get(W + "val", "") if style is not None else "", 0)
                if outline is not None and int(outline.get(W + "val", "9")) < 9:
                    level = int(outline.get(W + "val", "0")) + 1
                blocks.append(Block(text, level if text.strip() else 0, f"p.{page}"))
                page += breaks
                paged = paged or breaks > 0
            elif el.tag == W + "tbl":
                rows = []
                for row in el.iter(W + "tr"):
                    cells = [
                        " ".join(paragraph(p, links)[0] for p in cell.iter(W + "p")).strip()
                        for cell in row.iter(W + "tc")
                    ]
                    rows.append(" | ".join(cells))
                blocks.append(Block("\n".join(rows), 0, f"p.{page}"))
            elif el.tag == W + "sdt":  # a content control (a generated table of contents, a form field)
                content = el.find(W + "sdtContent")
                if content is not None:
                    walk(content)

    if body is not None:
        walk(body)
    if not paged:  # Word saved no page breaks: a page number would always be 1
        for block in blocks:
            block.where = ""
    units, toc, _ = chunk(blocks)
    return Extract("part", units, toc)
