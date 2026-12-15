#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#   "pypdf[image]>=6",  # [image] = Pillow, for the images command
#   "pyobjc-framework-Vision>=10; sys_platform == 'darwin'",  # macOS text recognition, for OCR
# ]
# ///
"""Read long PDFs a page at a time: add, search, show, render, remove.

`add` downloads a PDF (or takes a local one, as a path or a file:// link) into the
project's .document-reader/ library and turns it into one text file per page, with its table of contents and both page
numbers. After that, `search`, `toc`, `show` and `list` read the text and need only
Python. `images` and `render` show a page as pictures. `remove` deletes one PDF's
folder; the library stays. A .pdf-reader/ library from before the rename is moved here.

    uv run --no-project docread.py add https://example.org/paper.pdf
    uv run --no-project docread.py add ~/Books/manual.pdf --slug manual
    uv run --no-project docread.py add 'file:///Users/me/My%20Book.pdf'
    python3 -I docread.py list
    python3 -I docread.py search 'linker script' --doc manual -C 2
    python3 -I docread.py toc --doc manual
    python3 -I docread.py show manual 114           # text of PDF page 114
    python3 -I docread.py render manual 114         # PNG of the page (needs poppler's pdftoppm)
    uv run --no-project docread.py images manual 27 # the pictures page 27 draws
    python3 -I docread.py remove manual

`add`, `index` and `images` need pypdf: `uv run` reads the header above and fetches it
into uv's cache (nothing installed). Without uv: `python3 -m pip install pypdf`.

Scanned pages without a text layer are read with OCR (`--ocr auto`, the default): on
macOS with its built-in text recognition (Vision), elsewhere with Tesseract
(apt install tesseract-ocr); `--engine tesseract` or `vision` chooses. `--ocr all`
reads every page with OCR, for a text layer that is wrong; `--lang eng+ron` for other
languages. Pages are rendered with poppler's pdftoppm.

Page numbers: "p.93 (PDF 114)" = printed page 93, page 114 of the PDF file. Commands
take the PDF number.

Library: $DOCUMENT_READER_HOME, else .document-reader/ in the project: the closest folder above
the current one that has .git, or the current folder outside Git. It ignores itself in
Git (a .gitignore holding `*`), and an agent's sandbox can always write there. One
folder per PDF: source.pdf (when downloaded), p0001.txt..., toc.md, meta.json, img/, render/.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

LIBRARY_NAME = ".document-reader"
OLD_LIBRARY_NAME = ".pdf-reader"  # the library before the skill was renamed


def project_root(start: Path) -> Path:
    """The closest folder at or above `start` with .git (a folder, or a file in a worktree)."""
    for folder in [start, *start.parents]:
        if (folder / ".git").exists():
            return folder
    return start


LIBRARY = Path(os.environ.get("DOCUMENT_READER_HOME") or project_root(Path.cwd().resolve()) / LIBRARY_NAME)
GITIGNORE = "# Created by document-reader: PDFs and their text stay out of Git.\n*\n"


def migrate() -> None:
    """Move a .pdf-reader/ library from before the rename, with its books and their OCR."""
    old = LIBRARY.parent / OLD_LIBRARY_NAME
    if "DOCUMENT_READER_HOME" in os.environ or LIBRARY.exists() or not old.is_dir():
        return
    old.rename(LIBRARY)
    (LIBRARY / ".gitignore").write_text(GITIGNORE)
    for meta_path in LIBRARY.glob("*/meta.json"):  # a downloaded PDF lives in the library
        meta = json.loads(meta_path.read_text())
        meta["file"] = meta["file"].replace(str(old) + os.sep, str(LIBRARY) + os.sep)
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    print(f"moved the library {old} -> {LIBRARY} (pdf-reader is now document-reader)", file=sys.stderr)


MAX_DOWNLOAD = 500 * 1024 * 1024  # bytes
INDEX_MARK = re.compile(r"idx_[0-9a-f]{8}")  # index anchors some publishers leave in the text


def die(message: str) -> None:
    sys.exit(f"error: {message}")


def need_pypdf(command: str):  # -> module
    try:
        import logging

        import pypdf

        logging.getLogger("pypdf").setLevel(logging.ERROR)  # hide "Limiting excessive newlines"
        return pypdf
    except ImportError:
        die(f"{command} needs pypdf. Run it with: uv run --no-project {Path(__file__).name} {command} ...")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(slug) > 40:  # cut at a word, not inside one
        slug = slug[:41].rsplit("-", 1)[0]
    return slug or "pdf"


def local_path(source: str) -> Path:
    """A path, ~/path or file:// link (with %20 and the like) as an absolute path."""
    if source.startswith("file:"):
        url = urllib.parse.urlparse(source)
        if url.netloc not in ("", "localhost"):
            die(f"a file:// link to another computer can't be read: {source}")
        return Path(urllib.request.url2pathname(url.path)).resolve()
    return Path(source).expanduser().resolve()


# A title that is really a file name or a placeholder, as some PDF writers leave it.
JUNK_TITLE = re.compile(r"^(untitled|microsoft (word|powerpoint) - .*|.*\.(docx?|pptx?|pdf|indd|tex|dvi|qxd))$", re.I)


def pdf_title(pdf: Path) -> str | None:
    """The title the PDF gives itself, when it is a real one."""
    pypdf = need_pypdf("add")
    try:
        title = str((pypdf.PdfReader(pdf).metadata or {}).get("/Title") or "").strip()
    except Exception:  # unreadable metadata: fall back to the file name
        return None
    title = re.sub(r"\s+", " ", title)
    if len(re.findall(r"[^\W\d_]", title)) < 3 or JUNK_TITLE.match(title):
        return None
    return title


# ---------------------------------------------------------------- add, index (need pypdf)
def download(url: str, dest: Path) -> None:
    """Stream an http(s) URL to dest, refusing anything that isn't a PDF."""
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        die(f"only http and https URLs can be downloaded: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "document-reader"})
    tmp = dest.with_suffix(".part")
    try:
        with urllib.request.urlopen(request, timeout=60) as response, tmp.open("wb") as out:
            size = 0
            first = True
            while chunk := response.read(1 << 16):
                if first and not chunk.lstrip().startswith(b"%PDF"):
                    die(f"{url} is not a PDF (it starts with {chunk[:20]!r})")
                first = False
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    die(f"{url} is over {MAX_DOWNLOAD // 2**20} MB")
                out.write(chunk)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        hint = ""
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            # This Python's certificate list lacks the site's issuer; curl uses the system's.
            hint = f". Download it with curl instead, then add the file: curl -fL -o file.pdf '{url}'"
        die(f"download failed: {e}{hint}")
    except SystemExit:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(dest)
    print(f"downloaded {size / 2**20:.1f} MB -> {dest}")


def outline(reader, items, labels: list[str], depth: int = 0) -> list[dict]:
    """The PDF's bookmarks as a flat list: depth, title, PDF page, printed page."""
    entries = []
    for item in items:
        if isinstance(item, list):
            entries += outline(reader, item, labels, depth + 1)
            continue
        try:
            n = reader.get_destination_page_number(item) + 1
        except Exception:  # a bookmark pointing nowhere
            continue
        if n < 1:
            continue
        entries.append({"depth": depth, "title": " ".join(item.title.split()), "pdf": n, "label": labels[n - 1]})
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
        if (
            prev
            and re.fullmatch(r"\d+", prev["title"])
            and (prev["pdf"], prev["depth"]) == (entry["pdf"], entry["depth"])
        ):
            prev["title"] = f"Chapter {prev['title']}: {entry['title']}"
            continue
        merged.append(entry)
    return merged


OCR_INSTALL = {
    "tesseract": "brew install tesseract (macOS), apt install tesseract-ocr (Debian), "
    "winget install UB-Mannheim.TesseractOCR",
    "pdftoppm": "brew install poppler (macOS), apt install poppler-utils (Debian)",
}
# Tesseract's language codes, as --lang takes them, in Vision's spelling.
VISION_LANGS = {
    "eng": "en-US", "ron": "ro-RO", "fra": "fr-FR", "deu": "de-DE", "ita": "it-IT", "spa": "es-ES",
    "por": "pt-BR", "nld": "nl-NL", "pol": "pl-PL", "ces": "cs-CZ", "rus": "ru-RU", "ukr": "uk-UA",
    "swe": "sv-SE", "dan": "da-DK", "nor": "no-NO", "tur": "tr-TR", "jpn": "ja-JP", "kor": "ko-KR",
    "chi_sim": "zh-Hans", "chi_tra": "zh-Hant", "ara": "ar-SA", "tha": "th-TH", "vie": "vi-VT",
}  # fmt: skip


def clean(text: str) -> str:
    text = INDEX_MARK.sub("", text)
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def has_vision() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision  # noqa: F401  (pyobjc-framework-Vision, from the header above)
    except ImportError:
        return False
    return True


def pick_engine(engine: str) -> str:
    """auto: macOS's own text recognition on a Mac (as accurate on clean scans, better on poor
    ones, and nothing printed for a blank page), Tesseract elsewhere."""
    if engine == "vision" and not has_vision():
        die("--engine vision needs macOS and pyobjc-framework-Vision: run the script with `uv run`")
    if engine == "auto":
        return "vision" if has_vision() else "tesseract"
    return engine


def ocr_page(pdf: Path, n: int, lang: str, engine: str) -> str:
    """Render PDF page n at 300 dpi and read it with OCR. A blank page, or print showing
    through the paper, gives no words or made-up ones with a low confidence: it stays empty."""
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "page"
        subprocess.run(
            ["pdftoppm", "-f", str(n), "-l", str(n), "-r", "300", "-gray", "-png", "-singlefile", str(pdf), str(image)],
            check=True,
            capture_output=True,
        )
        read = vision_read if engine == "vision" else tesseract_read
        text, confidence = read(Path(f"{image}.png"), lang)
    # Confidence 0-100 for each word (Tesseract) or line (Vision): around 25 on show-through,
    # above 90 on a printed page. A page of fewer than 3 words is a scanner's speck.
    if len(text.split()) < 3 or not confidence or sum(confidence) / len(confidence) < 60:
        return ""
    return clean(text)


def tesseract_read(png: Path, lang: str) -> tuple[str, list[float]]:
    out = png.with_suffix("")
    subprocess.run(
        ["tesseract", str(png), str(out), "-l", lang, "--psm", "3", "txt", "tsv"],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # one thread each; pages run in parallel
    )
    rows = [line.split("\t") for line in out.with_suffix(".tsv").read_text().splitlines()[1:]]
    words = [row for row in rows if len(row) == 12 and row[0] == "5" and row[11].strip() and float(row[10]) >= 0]
    return out.with_suffix(".txt").read_text(), [float(row[10]) for row in words]


def vision_read(png: Path, lang: str) -> tuple[str, list[float]]:
    import Foundation
    import Vision

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(True)
    codes = [VISION_LANGS.get(code, code) for code in lang.split("+")]
    if all("-" in code for code in codes):
        request.setRecognitionLanguages_(codes)
    else:  # a language Vision has no name for here: let it detect the language
        request.setAutomaticallyDetectsLanguage_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(
        Foundation.NSURL.fileURLWithPath_(str(png)), None
    )
    ok, error = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError(f"Vision: {error}")
    lines = [result.topCandidates_(1)[0] for result in request.results() or []]
    return "\n".join(line.string() for line in lines), [100 * line.confidence() for line in lines]


def ocr_pages(pdf: Path, pages: list[int], lang: str, engine: str) -> dict[int, str]:
    """OCR the given PDF pages (1-based), several at a time in separate processes, printing progress."""
    tools = ("pdftoppm",) if engine == "vision" else ("tesseract", "pdftoppm")
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        print(
            f"warning: {len(pages)} page(s) have no text; OCR needs "
            + "; ".join(f"{tool}: {OCR_INSTALL[tool]}" for tool in missing)
            + ". Then `index --force`.",
            file=sys.stderr,
        )
        return {}
    name = "macOS text recognition" if engine == "vision" else "Tesseract"
    print(f"OCR of {len(pages)} page(s) with {name} ({lang})...", file=sys.stderr)
    found: dict[int, str] = {}
    workers = max(1, min((os.cpu_count() or 2) - 1, 8 if engine == "vision" else 64))
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:  # threads don't speed up Vision
        jobs = {pool.submit(ocr_page, pdf, n, lang, engine): n for n in pages}
        for done, job in enumerate(concurrent.futures.as_completed(jobs), 1):
            n = jobs[job]
            try:
                found[n] = job.result()
            except (subprocess.CalledProcessError, RuntimeError) as e:
                detail = getattr(e, "stderr", None) or str(e)
                print(f"  PDF page {n}: OCR failed: {detail.strip()[-200:]}", file=sys.stderr)
            if done % 25 == 0 or done == len(pages):
                print(f"  {done}/{len(pages)}", file=sys.stderr)
    return found


def index_pdf(
    pdf: Path,
    folder: Path,
    slug: str,
    title: str,
    source: str,
    force: bool,
    ocr: str = "auto",
    lang: str = "eng",
    engine: str = "auto",
) -> None:
    pypdf = need_pypdf("index")
    meta_path = folder / "meta.json"
    stamp = {"file": str(pdf), "size": pdf.stat().st_size, "mtime": int(pdf.stat().st_mtime), "ocr_mode": ocr}
    if ocr != "off":
        engine = pick_engine(engine)
        stamp["ocr_lang"], stamp["ocr_engine"] = lang, engine
    if not force and meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if all(meta.get(k) == v for k, v in stamp.items()):
            print(f"{slug}: up to date ({meta['pages']} pages)")
            return
    reader = pypdf.PdfReader(pdf)
    texts = []
    for page in reader.pages:
        try:
            text = page.extract_text(extraction_mode="layout")  # keeps code indentation
        except Exception:  # a broken page shouldn't stop the document
            text = page.extract_text() or ""
        texts.append(clean(text))
    if ocr == "all":
        wanted = list(range(1, len(texts) + 1))
    elif ocr == "auto":
        wanted = [i for i, text in enumerate(texts, 1) if not text]
    else:
        wanted = []
    read = ocr_pages(pdf, wanted, lang, engine) if wanted else {}
    for n, text in read.items():
        if text or ocr == "all":
            texts[n - 1] = text
    ocr_done = sorted(n for n, text in read.items() if text)
    labels = guess_labels(texts, list(reader.page_labels))
    for old in folder.glob("p*.txt"):
        old.unlink()
    for i, text in enumerate(texts, 1):
        (folder / f"p{i:04d}.txt").write_text(f"[p.{labels[i - 1]} (PDF {i})]\n{text}\n")
    toc = merge_chapter_numbers(outline(reader, reader.outline, labels))
    meta = {**stamp, "slug": slug, "title": title, "source": source, "pages": len(texts), "ocr": ocr_done, "toc": toc}
    meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    lines = [f"# {title}", "", f"{len(texts)} PDF pages. Printed page (PDF page): title.", ""]
    lines += [f"{'  ' * t['depth']}- p.{t['label']} (PDF {t['pdf']}): {t['title']}" for t in toc]
    if not toc:
        lines.append("(this PDF has no bookmarks)")
    (folder / "toc.md").write_text("\n".join(lines) + "\n")
    empty = sum(1 for t in texts if not t)
    by_ocr = f", {len(ocr_done)} read with OCR" if ocr_done else ""
    print(f"{slug}: {len(texts)} pages{by_ocr}, {len(toc)} contents entries -> {folder}")
    if empty > len(texts) // 2:
        hint = (
            "check them with `render`"
            if read
            else "`render` shows them; `index --force --ocr auto` reads them with OCR"
        )
        print(f"warning: {empty} of {len(texts)} pages still have no text: {hint}.", file=sys.stderr)


def make_library() -> None:
    """Create the library, ignored by Git from the start so a book can't be committed."""
    try:
        LIBRARY.mkdir(parents=True, exist_ok=True)
        ignore = LIBRARY / ".gitignore"
        if not ignore.exists():
            ignore.write_text(GITIGNORE)
    except OSError as e:
        die(f"cannot write the library {LIBRARY} ({e.strerror}). Set DOCUMENT_READER_HOME to a folder you can write.")


def add(source: str, slug: str | None, title: str | None, ocr: str, lang: str, engine: str) -> None:
    is_url = re.match(r"https?://", source) is not None
    if is_url:
        name = Path(urllib.parse.unquote(urllib.parse.urlparse(source).path)).stem
    else:
        pdf = local_path(source)
        if not pdf.is_file():
            die(f"no such file: {pdf}")
        with pdf.open("rb") as f:
            if b"%PDF" not in f.read(1024):
                die(f"not a PDF: {pdf}")
        source = str(pdf)  # the same file by path or by link is the same PDF
        name = title or pdf_title(pdf) or pdf.stem
    slug = slugify(slug or name)
    folder = LIBRARY / slug
    meta_path = folder / "meta.json"
    if meta_path.exists() and json.loads(meta_path.read_text()).get("source") != source:
        die(f"'{slug}' is already used by {json.loads(meta_path.read_text())['source']}; pass --slug")
    new = not folder.exists()
    make_library()
    folder.mkdir(exist_ok=True)
    try:
        if is_url:
            pdf = folder / "source.pdf"
            if not pdf.exists():
                download(source, pdf)
            name = title or pdf_title(pdf) or name
        index_pdf(pdf, folder, slug, title or name, source, False, ocr, lang, engine)
    except BaseException:
        if new:  # a failed first add leaves nothing behind
            shutil.rmtree(folder, ignore_errors=True)
        raise


def reindex(only: str | None, force: bool, ocr: str | None, lang: str | None, engine: str | None) -> None:
    for doc in documents(only):
        pdf = Path(doc.meta["file"])
        if not pdf.exists():
            print(f"{doc.slug}: the PDF is gone ({pdf}); `remove` it or `add` it again", file=sys.stderr)
            continue
        mode = ocr or doc.meta.get("ocr_mode", "auto")
        index_pdf(
            pdf,
            doc.folder,
            doc.slug,
            doc.meta["title"],
            doc.meta["source"],
            force,
            mode,
            lang or doc.meta.get("ocr_lang", "eng"),
            engine or doc.meta.get("ocr_engine", "auto"),
        )


# ---------------------------------------------------------------- list, search, toc, show (stdlib only)
@dataclass
class Doc:
    slug: str
    meta: dict
    folder: Path

    def body(self) -> range:
        """From printed page 1 up to the index, when the contents say where those are."""
        toc = self.meta["toc"]
        start = next((t["pdf"] for t in toc if t["label"] == "1"), 1)
        end = next((t["pdf"] for t in toc if t["title"] == "Index" and t["pdf"] > start), self.meta["pages"] + 1)
        return range(start, end)

    def chapter(self, pdf_page: int) -> str:
        best = ""
        for t in self.meta["toc"]:
            if t["pdf"] <= pdf_page:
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
        die(f"no PDF {f'called {only} ' if only else ''}in {LIBRARY} (there: {known}). Add one with `add`.")
    return found


def list_docs() -> None:
    if not list(LIBRARY.glob("*/meta.json")):
        print(f"No PDF in {LIBRARY} yet.")
        return
    for doc in documents(None):
        size = sum(f.stat().st_size for f in doc.folder.rglob("*") if f.is_file())
        print(f"{doc.slug:24} {doc.meta['pages']:5} pages  {size / 2**20:7.1f} MB  {doc.meta['source']}")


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
        pages = range(1, doc.meta["pages"] + 1) if everything else doc.body()
        for n in pages:
            lines = (doc.folder / f"p{n:04d}.txt").read_text().splitlines()
            header, body = lines[0], lines[1:]
            joined = hyphen_joined(body)
            matched = [i for i, line in enumerate(body) if rx.search(line) or across(rx, line, joined[i])]
            if not matched:
                continue
            hits += 1
            total += 1
            if total > limit:
                continue
            print(f"\n{doc.slug} {header[1:-1]}  {doc.chapter(n)}")
            shown: set[int] = set()
            for i in matched:
                after = 0 if rx.search(body[i]) else 1  # matched across the split: show where it ends
                for j in range(max(0, i - context), min(len(body), i + max(context, after) + 1)):
                    if j not in shown:
                        shown.add(j)
                        print(f"  {'>' if j == i else ' '} {body[j].strip()[:160]}")
        sys.stdout.flush()
        print(f"\n{doc.slug}: {hits} page(s) match", file=sys.stderr)
    if total > limit:
        print(f"(showing the first {limit} of {total} pages; narrow the search or raise --max)", file=sys.stderr)


def toc(only: str | None) -> None:
    for doc in documents(only):
        print((doc.folder / "toc.md").read_text())


def page_range(doc: Doc, first: int, last: int | None) -> range:
    last = last or first
    if not 1 <= first <= last <= doc.meta["pages"]:
        die(f"{doc.slug} has PDF pages 1-{doc.meta['pages']}")
    if last - first >= 10:
        die("at most 10 pages at a time: read what the question needs")
    return range(first, last + 1)


def show(slug: str, first: int, last: int | None) -> None:
    doc = documents(slug)[0]
    for n in page_range(doc, first, last):
        print((doc.folder / f"p{n:04d}.txt").read_text())


# ---------------------------------------------------------------- pages as pictures
def render(slug: str, first: int, last: int | None, dpi: int) -> None:
    """Whole pages as PNG files, as printed: layout, figures, diagrams drawn with lines."""
    doc = documents(slug)[0]
    pages = page_range(doc, first, last)
    tool = shutil.which("pdftoppm")
    if not tool:
        die("render needs poppler's pdftoppm (macOS: brew install poppler; Debian: apt install poppler-utils)")
    out = doc.folder / "render"
    out.mkdir(exist_ok=True)
    for n in pages:
        prefix = out / f"p{n:04d}"
        cmd = [tool, "-f", str(n), "-l", str(n), "-png", "-r", str(dpi), "-singlefile", doc.meta["file"], str(prefix)]
        subprocess.run(cmd, check=True)
        print(f"{prefix}.png")


def images(slug: str, pdf_page: int) -> None:
    """The pictures embedded in one page (figures, screenshots). Text, code included, is `show`."""
    pypdf = need_pypdf("images")
    from pypdf.generic import ContentStream

    doc = documents(slug)[0]
    reader = pypdf.PdfReader(doc.meta["file"])
    if not 1 <= pdf_page <= len(reader.pages):
        die(f"{slug} has PDF pages 1-{len(reader.pages)}")
    page = reader.pages[pdf_page - 1]
    # Pages share one pool of pictures; keep only those this page draws (the "Do" operator).
    drawn = {str(op[0][0]) for op in ContentStream(page.get_contents(), reader).operations if op[1] == b"Do"}
    out = doc.folder / "img"
    out.mkdir(exist_ok=True)
    keys = [key for key in page.images.keys() if isinstance(key, str) and key in drawn]  # noqa: SIM118
    for k, key in enumerate(keys, 1):
        img = page.images[key]
        path = out / f"p{pdf_page:04d}-{k}{Path(img.name).suffix or '.png'}"
        path.write_bytes(img.data)
        print(path)
    if not keys:
        print(f"PDF page {pdf_page} has no embedded pictures. A diagram drawn with lines needs `render`.")


def remove(slug: str) -> None:
    """Delete a PDF's folder: its text, pictures and, when downloaded, the PDF. A local PDF stays."""
    doc = documents(slug)[0]
    shutil.rmtree(doc.folder)
    kept = "" if doc.meta["file"].startswith(str(doc.folder)) else f" (your PDF stays at {doc.meta['file']})"
    print(f"removed {doc.folder}{kept}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="download or take a PDF and index it (needs pypdf)")
    a.add_argument("source", help="an http(s) URL, a local .pdf file or a file:// link to one")
    a.add_argument("--slug", help="short name for the commands (default: from the file name)")
    a.add_argument("--title", help="title shown in the contents")
    ocr_help = "OCR: auto = pages without text (default), all = every page, off"
    engine_help = "OCR engine: auto = macOS text recognition on a Mac, else Tesseract"
    a.add_argument("--ocr", choices=("auto", "all", "off"), default="auto", help=ocr_help)
    a.add_argument("--lang", default="eng", help="OCR languages, e.g. eng+ron (default eng)")
    a.add_argument("--engine", choices=("auto", "vision", "tesseract"), default="auto", help=engine_help)
    i = sub.add_parser("index", help="index again after the PDF changed (needs pypdf)")
    i.add_argument("--doc", help="only this PDF (slug)")
    i.add_argument("--force", action="store_true", help="even if the PDF didn't change")
    i.add_argument("--ocr", choices=("auto", "all", "off"), help=ocr_help + "; default: as when added")
    i.add_argument("--lang", help="OCR languages (default: as when added)")
    i.add_argument("--engine", choices=("auto", "vision", "tesseract"), help=engine_help + "; default: as when added")
    sub.add_parser("list", help="the PDFs in the library")
    s = sub.add_parser("search", help="regex search, case-insensitive, with page numbers")
    s.add_argument("pattern")
    s.add_argument("--doc", help="only this PDF (slug)")
    s.add_argument("-C", "--context", type=int, default=0, help="lines of context around a match")
    s.add_argument("--max", type=int, default=25, help="most pages to print (default 25)")
    s.add_argument("--all", action="store_true", help="also search contents, preface and index pages")
    t = sub.add_parser("toc", help="table of contents with page numbers")
    t.add_argument("--doc", help="only this PDF (slug)")
    for name, helptext in (("show", "print the text of PDF pages"), ("render", "save PDF pages as PNG")):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("doc")
        c.add_argument("pdf_page", type=int)
        c.add_argument("--to", type=int, help="last PDF page (at most 10 pages)")
        if name == "render":
            c.add_argument("--dpi", type=int, default=110, help="resolution (default 110)")
    im = sub.add_parser("images", help="save the pictures one PDF page draws (needs pypdf)")
    im.add_argument("doc")
    im.add_argument("pdf_page", type=int)
    r = sub.add_parser("remove", help="delete a PDF's folder from the library")
    r.add_argument("doc")
    args = p.parse_args()

    migrate()

    if args.cmd == "add":
        add(args.source, args.slug, args.title, args.ocr, args.lang, args.engine)
    elif args.cmd == "index":
        reindex(args.doc, args.force, args.ocr, args.lang, args.engine)
    elif args.cmd == "list":
        list_docs()
    elif args.cmd == "search":
        search(args.pattern, args.doc, args.context, args.max, args.all)
    elif args.cmd == "toc":
        toc(args.doc)
    elif args.cmd == "show":
        show(args.doc, args.pdf_page, args.to)
    elif args.cmd == "render":
        render(args.doc, args.pdf_page, args.to, args.dpi)
    elif args.cmd == "images":
        images(args.doc, args.pdf_page)
    else:
        remove(args.doc)


if __name__ == "__main__":
    main()
