"""One reader per format. Each turns a file into units of text (pages, slides or parts) with
a table of contents, which docread.py stores one file per unit and searches.

A reader module has:
    title(path) -> str | None           the title the file gives itself
    read(path, folder, options) -> Extract
"""

from __future__ import annotations

import importlib
import re
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn

FORMATS = ("pdf", "epub", "docx", "pptx", "doc", "mobi", "tex")
PART_SIZE = 4000  # characters in a part of a book without pages: about two printed pages
INDEX_MARK = re.compile(r"idx_[0-9a-f]{8}")  # index anchors some publishers leave in the text
IMAGE = re.compile(r"\[image: ([^\]\"]+?)(?: \"[^\"]*\")?\]")  # what readers write where a picture was


def die(message: str) -> NoReturn:
    sys.exit(f"error: {message}")


def clean(text: str) -> str:
    text = INDEX_MARK.sub("", text)
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


@dataclass
class Unit:
    label: str  # as cited and printed at the top of its file: "p.93 (PDF 114)", "slide 12", "part 7 (p.12)"
    text: str


@dataclass
class Extract:
    kind: str  # "page", "slide" or "part"
    units: list[Unit]
    toc: list[dict]  # {"depth", "title", "n"}: n is the unit, counted from 1
    extra: dict = field(default_factory=dict)  # kept in meta.json, such as the pages read with OCR


@dataclass
class Block:
    """A paragraph, heading or table of a document without pages, before it is cut into parts."""

    text: str
    level: int = 0  # 1 = top heading ... 6; 0 = not a heading
    where: str = ""  # where it is in the original, when known: "p.12", "main.tex:120"
    ids: tuple[str, ...] = ()  # link targets that point here (EPUB contents)
    new_part: bool = False  # a new chapter file: start a new part
    title: str = ""  # the heading as the contents show it, when the text is markup


def chunk(blocks: list[Block], size: int = PART_SIZE) -> tuple[list[Unit], list[dict], dict[str, int]]:
    """Cut blocks into parts: a new part at each new file, top-two-level heading, or about
    `size` characters. Returns the parts, the headings as contents, and link target -> part."""
    levels = sorted({b.level for b in blocks if b.level})
    rank = {level: i + 1 for i, level in enumerate(levels)}  # the top level used becomes 1
    parts: list[tuple[str, list[str]]] = []
    toc: list[dict] = []
    anchors: dict[str, int] = {}
    current: list[str] = []
    where = ""
    length = 0

    def flush() -> None:
        nonlocal current, length
        if current:
            parts.append((where, current))
        current, length = [], 0

    for block in split_long(blocks, size):
        text = block.text.strip("\n")
        heading = rank.get(block.level, 0)
        if current and (block.new_part or 0 < heading <= 2 or length + len(text) > size):
            flush()
        n = len(parts) + 1
        for anchor in block.ids:
            anchors.setdefault(anchor, n)
        if not text.strip():
            continue
        if not current:
            where = block.where
        if heading:
            toc.append({"depth": heading - 1, "title": " ".join((block.title or text).split()), "n": n})
        current.append(text)
        length += len(text) + 2
    flush()
    units = [
        Unit(f"part {i}" + (f" ({w})" if w else ""), clean("\n\n".join(texts))) for i, (w, texts) in enumerate(parts, 1)
    ]
    return units, toc, anchors


def split_long(blocks: list[Block], size: int) -> list[Block]:
    """A block longer than a part (a chapter with no blank line) cut at line ends; the first
    piece keeps the heading, link targets and new-part mark."""
    out: list[Block] = []
    for block in blocks:
        if len(block.text) <= size:
            out.append(block)
            continue
        pieces: list[list[str]] = [[]]
        for line in block.text.splitlines():
            if pieces[-1] and sum(len(x) + 1 for x in pieces[-1]) + len(line) > size:
                pieces.append([])
            pieces[-1].append(line)
        out.append(Block("\n".join(pieces[0]), block.level, block.where, block.ids, block.new_part, block.title))
        out += [Block("\n".join(piece), 0, block.where) for piece in pieces[1:]]
    return out


def detect(path: Path) -> str:
    """The format from the file's first bytes, not its name."""
    with path.open("rb") as f:
        head = f.read(4096)
    if b"%PDF" in head[:1024]:
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(path).namelist())
        except zipfile.BadZipFile:
            die(f"a broken zip file: {path}")
        if "META-INF/container.xml" in names:
            return "epub"
        if "word/document.xml" in names:
            return "docx"
        if "ppt/presentation.xml" in names:
            return "pptx"
        die(f"a zip file that is not EPUB, DOCX or PPTX: {path}")
    if head.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):  # the old Office container
        if path.suffix.lower() in (".ppt", ".pps", ".xls"):
            die(f"old PowerPoint and Excel files aren't read; save it as .pptx: {path}")
        return "doc"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "mobi"
    if head.lstrip()[:15].lower() in (b"<!doctype html>", b"<html>") or head.lstrip().lower().startswith(b"<html"):
        die(f"a web page, not a document: {path}")
    if path.suffix.lower() in (".tex", ".ltx") or re.search(rb"\\(documentclass|begin\{document\}|section\*?\{)", head):
        return "tex"
    die(f"not a format this skill reads (PDF, EPUB, DOCX, PPTX, DOC, MOBI/AZW3, TeX): {path}")


def reader(fmt: str):  # -> module
    return importlib.import_module(f"readers.{fmt}")


def zip_images(archive: Path, text: str, out: Path, n: int) -> list[Path]:
    """The pictures a unit shows, copied out of the EPUB, DOCX or PPTX they are stored in."""
    saved = []
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        for k, name in enumerate(dict.fromkeys(IMAGE.findall(text)), 1):
            if name not in names:
                continue
            path = out / f"p{n:04d}-{k}{Path(name).suffix or '.bin'}"
            path.write_bytes(z.read(name))
            saved.append(path)
    return saved
