#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#   "pypdf[image]>=6",  # PDF text; [image] = Pillow, for the images command
#   "pyobjc-framework-Vision>=10; sys_platform == 'darwin'",  # macOS text recognition, for OCR
#   "mobi>=0.3",  # MOBI and AZW3 e-books, unpacked to EPUB
# ]
# ///
"""Read long documents a unit at a time: add, search, show, render, remove.

`add` downloads a document (or takes a local one, as a path or a file:// link) into the
project's .document-reader/ library and turns it into one text file per unit, with its
table of contents. A unit is a page of a PDF, a slide of a PowerPoint file, or a part
(about two printed pages) of a document without fixed pages: EPUB, MOBI/AZW3, Word
(.docx, .doc) and LaTeX (.tex). After that, `search`, `toc`, `show` and `list` read the
text and need only Python. `images` and `render` show a unit as pictures. `remove`
deletes one document's folder; the library stays.

    uv run --no-project docread.py add https://example.org/paper.pdf
    uv run --no-project docread.py add ~/Books/novel.epub --slug novel
    uv run --no-project docread.py add 'file:///Users/me/My%20Talk.pptx'
    python3 -I docread.py list
    python3 -I docread.py search 'linker script' --doc manual -C 2
    python3 -I docread.py toc --doc manual
    python3 -I docread.py show manual 114           # text of unit 114 (PDF page 114)
    python3 -I docread.py render manual 114         # PNG of a PDF page or slide
    uv run --no-project docread.py images manual 27 # the pictures unit 27 shows
    python3 -I docread.py remove manual

`add` and `index` read the file: `uv run` reads the header above and fetches what PDF
and MOBI need into uv's cache (nothing installed). EPUB, Word, PowerPoint and LaTeX need
only Python; an old .doc needs a converter (textutil, built into macOS, or LibreOffice).

Scanned PDF pages without a text layer are read with OCR (`--ocr auto`, the default): on
macOS with its built-in text recognition (Vision), elsewhere with Tesseract
(apt install tesseract-ocr); `--engine tesseract` or `vision` chooses. `--ocr all`
reads every page with OCR, for a text layer that is wrong; `--lang eng+ron` for other
languages. Pages are rendered with poppler's pdftoppm.

Library: $DOCUMENT_READER_HOME, else .document-reader/ in the project: the closest folder
above the current one that has .git, or the current folder outside Git. It ignores itself
in Git (a .gitignore holding `*`), and an agent's sandbox can always write there. One
folder per document: source.* (when downloaded), meta.json, text-*/ (p0001.txt..., toc.md;
meta.json names the current one), img/, render/. A .pdf-reader/ library from before the rename is moved here.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python3 -I` leaves the script's folder out

from readers import detect, die, reader, zip_images

LIBRARY_NAME = ".document-reader"
OLD_LIBRARY_NAME = ".pdf-reader"  # the library before the skill was renamed
GITIGNORE = "# Created by document-reader: documents and their text stay out of Git.\n*\n"
MAX_DOWNLOAD = 500 * 1024 * 1024  # bytes
EXTENSION = {
    "pdf": ".pdf",
    "epub": ".epub",
    "docx": ".docx",
    "pptx": ".pptx",
    "doc": ".doc",
    "mobi": ".mobi",
    "tex": ".tex",
}


def project_root(start: Path) -> Path:
    """The closest folder at or above `start` with .git (a folder, or a file in a worktree)."""
    for folder in [start, *start.parents]:
        if (folder / ".git").exists():
            return folder
    return start


LIBRARY = Path(os.environ.get("DOCUMENT_READER_HOME") or project_root(Path.cwd().resolve()) / LIBRARY_NAME)


def migrate() -> None:
    """Move a .pdf-reader/ library from before the rename, with its books and their OCR."""
    old = LIBRARY.parent / OLD_LIBRARY_NAME
    if "DOCUMENT_READER_HOME" in os.environ or LIBRARY.exists() or not old.is_dir():
        return
    old.rename(LIBRARY)
    (LIBRARY / ".gitignore").write_text(GITIGNORE)
    for meta_path in LIBRARY.glob("*/meta.json"):  # a downloaded file lives in the library
        meta = json.loads(meta_path.read_text())
        meta["file"] = meta["file"].replace(str(old) + os.sep, str(LIBRARY) + os.sep)
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    print(f"moved the library {old} -> {LIBRARY} (pdf-reader is now document-reader)", file=sys.stderr)


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(slug) > 40:  # cut at a word, not inside one
        slug = slug[:41].rsplit("-", 1)[0]
    return slug or "document"


def local_path(source: str) -> Path:
    """A path, ~/path or file:// link (with %20 and the like) as an absolute path."""
    if source.startswith("file:"):
        url = urllib.parse.urlparse(source)
        if url.netloc not in ("", "localhost"):
            die(f"a file:// link to another computer can't be read: {source}")
        return Path(urllib.request.url2pathname(url.path)).resolve()
    return Path(source).expanduser().resolve()


# ---------------------------------------------------------------- add, index
def download(url: str, folder: Path) -> Path:
    """Stream an http(s) URL into the folder as source.<ext>, refusing what isn't a document."""
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        die(f"only http and https URLs can be downloaded: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "document-reader"})
    tmp = folder / ("source" + Path(urllib.parse.urlparse(url).path).suffix.lower()[:6])
    tmp = tmp.with_name(tmp.name + ".part")
    try:
        with urllib.request.urlopen(request, timeout=60) as response, tmp.open("wb") as out:
            size = 0
            while chunk := response.read(1 << 16):
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    die(f"{url} is over {MAX_DOWNLOAD // 2**20} MB")
                out.write(chunk)
        fmt = detect(tmp)  # refuses a web page or a format it can't read
    except OSError as e:
        tmp.unlink(missing_ok=True)
        hint = ""
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            # This Python's certificate list lacks the site's issuer; curl uses the system's.
            hint = f". Download it with curl instead, then add the file: curl -fL -o file '{url}'"
        die(f"download failed: {e}{hint}")
    except SystemExit:
        tmp.unlink(missing_ok=True)
        raise
    dest = folder / f"source{EXTENSION[fmt]}"
    tmp.replace(dest)
    print(f"downloaded {size / 2**20:.1f} MB -> {dest}")
    return dest


@contextlib.contextmanager
def one_writer(slug: str):
    """One process at a time adds, indexes or removes a document; a second waits, then finds it
    up to date. The lock is a file next to the document's folder, so it outlives a failed first
    add, and it goes with the process, so a crash leaves none behind."""
    make_library()
    with open(LIBRARY / f".{slug}.lock", "a+b") as f:
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # gives up after 10 s: try again
                    break
                except OSError:
                    continue
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def index_doc(path: Path, folder: Path, slug: str, title: str, source: str, force: bool, options: dict) -> None:
    """Index a document. The caller holds one_writer(slug)."""
    fmt = detect(path)
    meta_path = folder / "meta.json"
    st = path.stat()
    # Nanoseconds: an edit within the same second that keeps the size must still count as a change.
    stamp: dict = {"file": str(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    if fmt == "pdf":
        from readers.ocr import pick_engine

        stamp["ocr_mode"] = options["ocr"]
        if options["ocr"] != "off":
            options["engine"] = pick_engine(options["engine"])
            stamp["ocr_lang"], stamp["ocr_engine"] = options["lang"], options["engine"]
    old_meta = json.loads(meta_path.read_text()) if meta_path.exists() else None
    if not force and old_meta and all(old_meta.get(k) == v for k, v in stamp.items()):
        print(f"{slug}: up to date ({units_of(old_meta)} {old_meta.get('unit', 'page')}s)")
        return
    # Each index gets a folder of its own: its text, and the .docx or .epub a .doc or MOBI was
    # converted to. meta.json names it, and replacing meta.json is the one switch: before it
    # the old index is whole, after it the new one, whatever fails in between.
    text_name = f"text-{time.time_ns()}"
    text = folder / text_name
    text.mkdir()
    try:
        extract = reader(fmt).read(path, text, options)
        units = extract.units
        if not any(unit.text for unit in units):
            print(f"warning: {slug} has no text at all", file=sys.stderr)
        for i, unit in enumerate(units, 1):
            (text / f"p{i:04d}.txt").write_text(f"[{unit.label}]\n{unit.text}\n")
        toc = [{**t, "label": units[t["n"] - 1].label} for t in extract.toc if 1 <= t["n"] <= len(units)]
        meta = {**stamp, "format": fmt, "unit": extract.kind, "slug": slug, "title": title, "source": source}
        meta.update({"units": len(units), **extract.extra, "toc": toc, "text": text_name})
        lines = [f"# {title}", "", f"{len(units)} {extract.kind}s ({fmt}). Unit: title.", ""]
        lines += [f"{'  ' * t['depth']}- {t['label']}: {t['title']}" for t in toc]
        if not toc:
            lines.append("(no table of contents)")
        (text / "toc.md").write_text("\n".join(lines) + "\n")
        new_meta = folder / f"meta.json.{os.getpid()}.new"
        new_meta.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    except BaseException:  # a reader that stopped (die(), Ctrl-C) leaves no half-made index
        shutil.rmtree(text, ignore_errors=True)
        raise
    # The switch, outside the cleanup above: once it is done, nothing may delete the new index.
    # Should it fail itself, the unused folder goes at the next index.
    os.replace(new_meta, meta_path)
    # Keep the index just replaced, for a reader that started before the switch; delete older
    # ones, and the files of an index from before text folders once a text folder replaced it.
    previous = (old_meta or {}).get("text")
    for old in folder.glob("meta.json.*.new"):  # from a run that stopped just before its switch
        old.unlink(missing_ok=True)
    for old in folder.glob("text-*"):
        if old.name not in (text_name, previous):
            shutil.rmtree(old, ignore_errors=True)
    if previous:
        for old in [*folder.glob("p*.txt"), folder / "toc.md", folder / "converted.docx", folder / "converted.epub"]:
            old.unlink(missing_ok=True)
    by_ocr = f", {len(extract.extra['ocr'])} read with OCR" if extract.extra.get("ocr") else ""
    print(f"{slug}: {len(units)} {extract.kind}s{by_ocr}, {len(toc)} contents entries -> {folder}")


def make_library() -> None:
    """Create the library, ignored by Git from the start so a book can't be committed."""
    try:
        LIBRARY.mkdir(parents=True, exist_ok=True)
        ignore = LIBRARY / ".gitignore"
        if not ignore.exists():
            ignore.write_text(GITIGNORE)
    except OSError as e:
        die(f"cannot write the library {LIBRARY} ({e.strerror}). Set DOCUMENT_READER_HOME to a folder you can write.")


def add(source: str, slug: str | None, title: str | None, options: dict) -> None:
    is_url = re.match(r"https?://", source) is not None
    if is_url:
        name = Path(urllib.parse.unquote(urllib.parse.urlparse(source).path)).stem
    else:
        path = local_path(source)
        if not path.is_file():
            die(f"no such file: {path}")
        source = str(path)  # the same file by path or by link is the same document
        name = title or reader(detect(path)).title(path) or path.stem
    slug = slugify(slug or name)
    with one_writer(slug):  # from the check below to the end: two adds of one slug take turns
        folder = LIBRARY / slug
        meta_path = folder / "meta.json"
        if meta_path.exists() and json.loads(meta_path.read_text()).get("source") != source:
            die(f"'{slug}' is already used by {json.loads(meta_path.read_text())['source']}; pass --slug")
        new = not folder.exists()
        folder.mkdir(exist_ok=True)
        try:
            if is_url:
                found = [f for f in folder.glob("source.*") if f.suffix != ".part"]
                path = found[0] if found else download(source, folder)
                name = title or reader(detect(path)).title(path) or name
            index_doc(path, folder, slug, title or name, source, False, options)
        except BaseException:
            # A failed first add leaves nothing behind; one stopped after its index was published
            # (meta.json is there) has succeeded, and stays.
            if new and not meta_path.exists():
                shutil.rmtree(folder, ignore_errors=True)
            raise


def reindex(only: str | None, force: bool, options: dict) -> None:
    for doc in documents(only):
        path = Path(doc.meta["file"])
        if not path.exists():
            print(f"{doc.slug}: the file is gone ({path}); `remove` it or `add` it again", file=sys.stderr)
            continue
        chosen = {
            "ocr": options["ocr"] or doc.meta.get("ocr_mode", "auto"),
            "lang": options["lang"] or doc.meta.get("ocr_lang", "eng"),
            "engine": options["engine"] or doc.meta.get("ocr_engine", "auto"),
        }
        with one_writer(doc.slug):
            index_doc(path, doc.folder, doc.slug, doc.meta["title"], doc.meta["source"], force, chosen)


# ---------------------------------------------------------------- list, search, toc, show (stdlib only)
def units_of(meta: dict) -> int:
    return meta["units"] if "units" in meta else meta["pages"]  # "pages": indexed by pdf-reader


@dataclass
class Doc:
    slug: str
    meta: dict
    folder: Path

    @property
    def text(self) -> Path:
        """The folder of the index's text files: its text-* folder, or the document's own (older indexes)."""
        return self.folder / self.meta.get("text", "")

    def page(self, n: int) -> Path:
        return self.text / f"p{n:04d}.txt"

    def read(self, name: str) -> str:
        """A file of the index. When a reindex has replaced the index since this one was read, and
        cleaned it up, read the current one instead."""
        try:
            return (self.text / name).read_text()
        except FileNotFoundError:
            self.meta = json.loads((self.folder / "meta.json").read_text())
            self.__post_init__()
            return (self.text / name).read_text()

    def __post_init__(self) -> None:
        """Read a library entry indexed by pdf-reader as if it were indexed now."""
        self.meta.setdefault("format", "pdf")
        self.meta.setdefault("unit", "page")
        self.meta["units"] = units_of(self.meta)
        for t in self.meta["toc"]:
            if "pdf" in t:  # pdf-reader kept the PDF page and the printed one apart
                t["n"] = t.pop("pdf")
                t["label"] = f"p.{t['label']} (PDF {t['n']})"

    @property
    def kind(self) -> str:
        return self.meta["unit"]

    def body(self) -> range:
        """A PDF from printed page 1 up to the index, when the contents say where those are."""
        units = self.meta["units"]
        if self.meta["format"] != "pdf":
            return range(1, units + 1)
        toc = self.meta["toc"]
        start = next((t["n"] for t in toc if t["label"].startswith("p.1 ")), 1)
        end = next((t["n"] for t in toc if t["title"] == "Index" and t["n"] > start), units + 1)
        return range(start, end)

    def chapter(self, n: int) -> str:
        best = ""
        for t in self.meta["toc"]:
            if t["n"] <= n:
                best = t["title"]
        return best


def documents(only: str | None) -> list[Doc]:
    found = []
    for meta_path in sorted(LIBRARY.glob("*/meta.json")):
        meta = json.loads(meta_path.read_text())
        if only and meta["slug"] != only:
            continue
        found.append(Doc(meta["slug"], meta, meta_path.parent))
    if not found:
        known = ", ".join(sorted(p.parent.name for p in LIBRARY.glob("*/meta.json"))) or "none"
        die(f"no document {f'called {only} ' if only else ''}in {LIBRARY} (there: {known}). Add one with `add`.")
    return found


def list_docs() -> None:
    if not list(LIBRARY.glob("*/meta.json")):
        print(f"No document in {LIBRARY} yet.")
        return
    for doc in documents(None):
        size = sum(f.stat().st_size for f in doc.folder.rglob("*") if f.is_file())
        count = f"{doc.meta['units']} {doc.kind}s"
        gone = "" if Path(doc.meta["file"]).exists() else "  (the file is gone)"
        print(f"{doc.slug:24} {doc.meta['format']:5} {count:>11}  {size / 2**20:7.1f} MB  {doc.meta['source']}{gone}")


END_HYPHEN = re.compile(r"[^\W\d_]-$")
STARTS_LOWER = re.compile(r"^\s*[a-z]")


def hyphen_joined(body: list[str]) -> list[str | None]:
    """For a line ending in a word split at the margin ("begin-" / "ning"), the line with the
    next one joined on ("beginning ..."), so a search finds the whole word. None otherwise."""
    joined: list[str | None] = []
    for i, line in enumerate(body):
        line = line.rstrip()
        nxt = body[i + 1] if i + 1 < len(body) else ""
        joined.append(line[:-1] + nxt.strip() if END_HYPHEN.search(line) and STARTS_LOWER.match(nxt) else None)
    return joined


def across(rx: re.Pattern, line: str, joined: str | None) -> bool:
    """A match in the joined line that starts before the split, so it takes in the split word."""
    if not joined:
        return False
    cut = len(line.rstrip()) - 1
    return any(m.start() < cut for m in rx.finditer(joined))


def search(pattern: str, only: str | None, context: int, limit: int, everything: bool) -> None:
    try:
        rx = re.compile(pattern, re.I)
    except re.error as e:
        die(f"bad regex: {e}")
    total = 0
    for doc in documents(only):
        hits = 0
        units = range(1, doc.meta["units"] + 1) if everything else doc.body()
        for n in units:
            lines = doc.read(f"p{n:04d}.txt").splitlines()
            header, body = lines[0], lines[1:]
            joined = hyphen_joined(body)
            matched = [i for i, line in enumerate(body) if rx.search(line) or across(rx, line, joined[i])]
            if not matched:
                continue
            hits += 1
            total += 1
            if total > limit:
                continue
            unit = "" if doc.meta["format"] == "pdf" else f" [{n}]"  # a PDF label already has it
            print(f"\n{doc.slug} {header[1:-1]}{unit}  {doc.chapter(n)}")
            shown: set[int] = set()
            for i in matched:
                after = 0 if rx.search(body[i]) else 1  # matched across the split: show where it ends
                for j in range(max(0, i - context), min(len(body), i + max(context, after) + 1)):
                    if j not in shown:
                        shown.add(j)
                        print(f"  {'>' if j == i else ' '} {body[j].strip()[:160]}")
        sys.stdout.flush()
        print(f"\n{doc.slug}: {hits} {doc.kind}(s) match", file=sys.stderr)
    if total > limit:
        print(f"(showing the first {limit} of {total} units; narrow the search or raise --max)", file=sys.stderr)


def toc(only: str | None) -> None:
    for doc in documents(only):
        print(doc.read("toc.md"))


def unit_range(doc: Doc, first: int, last: int | None) -> range:
    last = last or first
    if not 1 <= first <= last <= doc.meta["units"]:
        die(f"{doc.slug} has {doc.kind}s 1-{doc.meta['units']}")
    if last - first >= 10:
        die("at most 10 units at a time: read what the question needs")
    return range(first, last + 1)


def show(slug: str, first: int, last: int | None) -> None:
    doc = documents(slug)[0]
    for n in unit_range(doc, first, last):
        print(doc.read(f"p{n:04d}.txt"))


# ---------------------------------------------------------------- units as pictures
def render(slug: str, first: int, last: int | None, dpi: int) -> None:
    """PDF pages, or slides through LibreOffice, as PNG files: layout, figures, diagrams."""
    from readers.pdf import render as render_pdf

    doc = documents(slug)[0]
    units = unit_range(doc, first, last)
    if doc.meta["format"] not in ("pdf", "pptx"):
        die(
            f"render shows PDF pages and slides; a {doc.meta['format']} part has no fixed layout. `images` saves its pictures."
        )
    out = doc.folder / "render"
    out.mkdir(exist_ok=True)
    pdf = Path(doc.meta["file"])
    render_pdf(slides_pdf(pdf, out) if doc.meta["format"] == "pptx" else pdf, units, out, dpi)


def slides_pdf(pptx: Path, out: Path) -> Path:
    """The slides as a PDF, made once by LibreOffice, so they render like PDF pages."""
    pdf = out / "slides.pdf"
    if pdf.exists() and pdf.stat().st_mtime >= pptx.stat().st_mtime:
        return pdf
    office = shutil.which("soffice") or shutil.which("libreoffice")
    app = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if not office and app.exists():
        office = str(app)
    if not office:
        die(
            "render of slides needs LibreOffice (macOS: brew install --cask libreoffice; Debian: apt install "
            "libreoffice-impress). Without it, `show` has the slide's text and notes, `images` its pictures."
        )
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [office, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(pptx)]
        subprocess.run(cmd, check=True, capture_output=True)
        shutil.move(str(next(Path(tmp).glob("*.pdf"))), pdf)
    return pdf


def images(slug: str, n: int) -> None:
    """The pictures embedded in one unit (figures, screenshots). Text, code included, is `show`."""
    doc = documents(slug)[0]
    unit_range(doc, n, None)
    out = doc.folder / "img"
    out.mkdir(exist_ok=True)
    if doc.meta["format"] == "pdf":
        from readers.pdf import images as pdf_images

        saved = pdf_images(Path(doc.meta["file"]), n, out)
    elif doc.meta["format"] == "tex":
        saved = []
    else:  # the zip the pictures are in: the file itself, or the EPUB/DOCX it was converted to
        page = doc.read(f"p{n:04d}.txt")  # first: it may move doc to the current index
        archive = doc.text / doc.meta["converted"] if "converted" in doc.meta else Path(doc.meta["file"])
        saved = zip_images(archive, page, out, n)
    for path in saved:
        print(path)
    if not saved:
        hint = {
            "pdf": " A diagram drawn with lines needs `render`.",
            "tex": " LaTeX names its figure files in \\includegraphics.",
        }
        print(f"{doc.kind} {n} has no embedded pictures.{hint.get(doc.meta['format'], '')}")


def remove(slug: str) -> None:
    """Delete a document's folder: its text, pictures and, when downloaded, the file. A local file stays."""
    doc = documents(slug)[0]
    with one_writer(doc.slug):
        shutil.rmtree(doc.folder)
    kept = "" if doc.meta["file"].startswith(str(doc.folder)) else f" (your file stays at {doc.meta['file']})"
    print(f"removed {doc.folder}{kept}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="download or take a document and index it")
    a.add_argument("source", help="an http(s) URL, a local file or a file:// link to one")
    a.add_argument("--slug", help="short name for the commands (default: from the title)")
    a.add_argument("--title", help="title shown in the contents")
    ocr_help = "OCR of scanned PDF pages: auto = pages without text (default), all = every page, off"
    engine_help = "OCR engine: auto = macOS text recognition on a Mac, else Tesseract"
    a.add_argument("--ocr", choices=("auto", "all", "off"), default="auto", help=ocr_help)
    a.add_argument("--lang", default="eng", help="OCR languages, e.g. eng+ron (default eng)")
    a.add_argument("--engine", choices=("auto", "vision", "tesseract"), default="auto", help=engine_help)
    i = sub.add_parser("index", help="index again after the file changed")
    i.add_argument("--doc", help="only this document (slug)")
    i.add_argument("--force", action="store_true", help="even if the file didn't change")
    i.add_argument("--ocr", choices=("auto", "all", "off"), help=ocr_help + "; default: as when added")
    i.add_argument("--lang", help="OCR languages (default: as when added)")
    i.add_argument("--engine", choices=("auto", "vision", "tesseract"), help=engine_help + "; default: as when added")
    sub.add_parser("list", help="the documents in the library")
    s = sub.add_parser("search", help="regex search, case-insensitive, with unit numbers")
    s.add_argument("pattern")
    s.add_argument("--doc", help="only this document (slug)")
    s.add_argument("-C", "--context", type=int, default=0, help="lines of context around a match")
    s.add_argument("--max", type=int, default=25, help="most units to print (default 25)")
    s.add_argument("--all", action="store_true", help="in a PDF, also the front matter and the index")
    t = sub.add_parser("toc", help="table of contents with unit numbers")
    t.add_argument("--doc", help="only this document (slug)")
    for name, helptext in (("show", "print the text of units"), ("render", "save PDF pages or slides as PNG")):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("doc")
        c.add_argument("unit", type=int, help="unit number: the PDF page, the slide, the part")
        c.add_argument("--to", type=int, help="last unit (at most 10)")
        if name == "render":
            c.add_argument("--dpi", type=int, default=110, help="resolution (default 110)")
    im = sub.add_parser("images", help="save the pictures one unit shows")
    im.add_argument("doc")
    im.add_argument("unit", type=int)
    r = sub.add_parser("remove", help="delete a document's folder from the library")
    r.add_argument("doc")
    args = p.parse_args()

    migrate()
    if args.cmd in ("add", "index"):
        options = {"ocr": args.ocr, "lang": args.lang, "engine": args.engine}
        if args.cmd == "add":
            add(args.source, args.slug, args.title, options)
        else:
            reindex(args.doc, args.force, options)
    elif args.cmd == "list":
        list_docs()
    elif args.cmd == "search":
        search(args.pattern, args.doc, args.context, args.max, args.all)
    elif args.cmd == "toc":
        toc(args.doc)
    elif args.cmd == "show":
        show(args.doc, args.unit, args.to)
    elif args.cmd == "render":
        render(args.doc, args.unit, args.to, args.dpi)
    elif args.cmd == "images":
        images(args.doc, args.unit)
    else:
        remove(args.doc)


if __name__ == "__main__":
    main()
