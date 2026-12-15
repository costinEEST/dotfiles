"""MOBI and AZW3 (Kindle) e-books: unpacked with the `mobi` package, then read as EPUB or HTML."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from readers import Extract, chunk, die, epub
from readers.html import blocks, decode

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""


def header(path: Path) -> tuple[bytes, int]:
    """The book's first record (the MOBI header) and where it starts in the file."""
    data = path.read_bytes()[: 1 << 20]
    start = int.from_bytes(data[78:82], "big")  # the PalmDB record list: record 0's offset
    return data, start


def title(path: Path) -> str | None:
    """The full title in the MOBI header (the PalmDB name is cut to 31 characters)."""
    data, rec = header(path)
    if data[rec + 16 : rec + 20] != b"MOBI":
        return None
    offset = int.from_bytes(data[rec + 84 : rec + 88], "big")
    length = int.from_bytes(data[rec + 88 : rec + 92], "big")
    encoding = "utf-8" if int.from_bytes(data[rec + 28 : rec + 32], "big") == 65001 else "cp1252"
    found = data[rec + offset : rec + offset + length].decode(encoding, "replace").strip()
    return found or None


def read(path: Path, folder: Path, options: dict) -> Extract:
    data, rec = header(path)
    if int.from_bytes(data[rec + 12 : rec + 14], "big") != 0:
        die("this e-book is locked with DRM; only a DRM-free copy can be read")
    try:
        import mobi
    except ImportError:
        die("MOBI files need the mobi package: run the command with `uv run --no-project docread.py ...`")
    import logging

    logging.disable(logging.WARNING)  # its unpacker logs every step
    try:
        tmp, unpacked = mobi.extract(str(path))
    except Exception as e:  # a damaged or unusual file
        die(f"could not unpack this e-book: {e}")
    try:
        unpacked = Path(unpacked)
        if unpacked.suffix == ".epub":  # a newer Kindle book (KF8, AZW3): an EPUB inside
            shutil.copy(unpacked, folder / "converted.epub")
            extract = epub.read(folder / "converted.epub", folder, options)
            extract.extra["converted"] = "converted.epub"
            return extract
        if unpacked.suffix == ".pdf":
            die("this Kindle file holds a PDF (print replica); add that PDF instead")
        # An older MOBI: one HTML file with its pictures, package file (.opf) and contents
        # (.ncx), as in an EPUB. Zipped with the container file an EPUB has, it reads as one.
        archive = folder / "converted.epub"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("META-INF/container.xml", CONTAINER)
            for f in unpacked.parent.rglob("*"):
                if f.is_file():
                    z.write(f, f.relative_to(unpacked.parent).as_posix())
        if not (unpacked.parent / "content.opf").exists():  # no package file: the HTML alone
            units, toc, _ = chunk(blocks(decode(unpacked.read_bytes()), unpacked.name))
            return Extract("part", units, toc, {"converted": "converted.epub"})
        extract = epub.read(archive, folder, options)
        extract.extra["converted"] = "converted.epub"
        return extract
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
