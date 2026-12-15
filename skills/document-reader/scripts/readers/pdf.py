"""PDF: one unit per page, labelled with the printed and the PDF page number (needs pypdf)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from readers import Extract, Unit, clean, die
from readers.ocr import ocr_pages

# A title that is really a file name or a placeholder, as some PDF writers leave it.
JUNK_TITLE = re.compile(r"^(untitled|microsoft (word|powerpoint) - .*|.*\.(docx?|pptx?|pdf|indd|tex|dvi|qxd))$", re.I)


def need_pypdf():  # -> module
    try:
        import logging

        import pypdf

        logging.getLogger("pypdf").setLevel(logging.ERROR)  # hide "Limiting excessive newlines"
        return pypdf
    except ImportError:
        die("PDF files need pypdf: run the command with `uv run --no-project docread.py ...`")


def title(path: Path) -> str | None:
    """The title the PDF gives itself, when it is a real one."""
    try:
        found = str((need_pypdf().PdfReader(path).metadata or {}).get("/Title") or "").strip()
    except Exception:  # unreadable metadata: fall back to the file name
        return None
    found = re.sub(r"\s+", " ", found)
    if len(re.findall(r"[^\W\d_]", found)) < 3 or JUNK_TITLE.match(found):
        return None
    return found


def read(path: Path, folder: Path, options: dict) -> Extract:
    pypdf = need_pypdf()
    reader = pypdf.PdfReader(path)
    texts = []
    for page in reader.pages:
        try:
            text = page.extract_text(extraction_mode="layout")  # keeps code indentation
        except Exception:  # a broken page shouldn't stop the document
            text = page.extract_text() or ""
        texts.append(clean(text))
    ocr = options.get("ocr", "auto")
    if ocr == "all":
        wanted = list(range(1, len(texts) + 1))
    elif ocr == "auto":
        wanted = [i for i, text in enumerate(texts, 1) if not text]
    else:
        wanted = []
    found = ocr_pages(path, wanted, options["lang"], options["engine"]) if wanted else {}
    for n, text in found.items():
        if text or ocr == "all":
            texts[n - 1] = text
    printed = guess_labels(texts, list(reader.page_labels))
    units = [Unit(f"p.{printed[i]} (PDF {i + 1})", text) for i, text in enumerate(texts)]
    toc = merge_chapter_numbers(outline(reader, reader.outline))
    empty = sum(1 for t in texts if not t)
    if empty > len(texts) // 2:
        hint = "check them with `render`" if found else "`render` shows them; `index --force --ocr auto` reads them"
        print(f"warning: {empty} of {len(texts)} pages still have no text: {hint}.", file=sys.stderr)
    return Extract("page", units, toc, {"ocr": sorted(n for n, text in found.items() if text)})


def outline(reader, items, depth: int = 0) -> list[dict]:
    """The PDF's bookmarks as a flat list: depth, title, PDF page."""
    entries = []
    for item in items:
        if isinstance(item, list):
            entries += outline(reader, item, depth + 1)
            continue
        try:
            n = reader.get_destination_page_number(item) + 1
        except Exception:  # a bookmark pointing nowhere
            continue
        if n >= 1:
            entries.append({"depth": depth, "title": " ".join(item.title.split()), "n": n})
    return entries


def guess_labels(texts: list[str], labels: list[str]) -> list[str]:
    """No page labels (every label is the PDF number)? Read the printed number from the
    running header ("3      Chapter title" / "Chapter 1      2") and use the most common
    PDF-minus-printed offset. Pages before it are "front"."""
    if any(label != str(i) for i, label in enumerate(labels, 1)):
        return [label or "front" for label in labels]  # an empty label is an unnumbered page
    offsets: dict[int, int] = {}
    for i, text in enumerate(texts, 1):
        first, second = ([*text.split("\n", 2), "", ""])[:2]
        # Layout text puts 2+ spaces between number and header, Tesseract one, and macOS text
        # recognition gives the number a line of its own, before or after; the vote below guards.
        m = (
            re.match(r"\s*(\d+)\s+\S", first)
            or re.search(r"\S\s+(\d+)\s*$", first)
            or re.fullmatch(r"\s*(\d+)\s*", first)
            or re.fullmatch(r"\s*(\d+)\s*", second)
        )
        if m and 0 < int(m.group(1)) < i:
            off = i - int(m.group(1))
            offsets[off] = offsets.get(off, 0) + 1
    if not offsets:
        return labels
    off, count = max(offsets.items(), key=lambda kv: kv[1])
    if count < max(10, len(texts) // 4):
        return labels
    return [str(i - off) if i > off else "front" for i in range(1, len(texts) + 1)]


def merge_chapter_numbers(toc: list[dict]) -> list[dict]:
    """Bookmarks "1" + "A Brief History..." on one page -> "Chapter 1: A Brief History..."."""
    merged: list[dict] = []
    for entry in toc:
        prev = merged[-1] if merged else None
        if prev and re.fullmatch(r"\d+", prev["title"]) and (prev["n"], prev["depth"]) == (entry["n"], entry["depth"]):
            prev["title"] = f"Chapter {prev['title']}: {entry['title']}"
            continue
        merged.append(entry)
    return merged


def render(pdf: Path, pages: range, out: Path, dpi: int) -> None:
    """Whole pages as PNG files, as printed: layout, figures, diagrams drawn with lines."""
    tool = shutil.which("pdftoppm")
    if not tool:
        die("render needs poppler's pdftoppm (macOS: brew install poppler; Debian: apt install poppler-utils)")
    for n in pages:
        prefix = out / f"p{n:04d}"
        subprocess.run(
            [tool, "-f", str(n), "-l", str(n), "-png", "-r", str(dpi), "-singlefile", str(pdf), str(prefix)], check=True
        )
        print(f"{prefix}.png")


def images(pdf: Path, n: int, out: Path) -> list[Path]:
    """The pictures embedded in one page (figures, screenshots). Text, code included, is `show`."""
    pypdf = need_pypdf()
    from pypdf.generic import ContentStream

    reader = pypdf.PdfReader(pdf)
    page = reader.pages[n - 1]
    # Pages share one pool of pictures; keep only those this page draws (the "Do" operator).
    drawn = {str(op[0][0]) for op in ContentStream(page.get_contents(), reader).operations if op[1] == b"Do"}
    keys = [key for key in page.images.keys() if isinstance(key, str) and key in drawn]  # noqa: SIM118
    saved = []
    for k, key in enumerate(keys, 1):
        img = page.images[key]
        path = out / f"p{n:04d}-{k}{Path(img.name).suffix or '.png'}"
        path.write_bytes(img.data)
        saved.append(path)
    return saved
