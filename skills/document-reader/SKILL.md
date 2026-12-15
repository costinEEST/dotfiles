---
name: document-reader
description: Read, search and cite long PDFs a page at a time. Use when the user gives a PDF file or link (book, paper, slides, datasheet, manual) to answer questions from, search, summarise or quote, instead of reading the whole file. Downloads it, indexes one text file per page, shows pages with printed and PDF page numbers, renders a page as an image, and keeps it for later questions.
---

# Reading PDFs a page at a time

Reading a whole PDF is slow and fills the context. Index it once, then search and read only the pages the question
needs.

`scripts/docread.py` is in the folder this SKILL.md was loaded from. Run it by that full path; below,
`docread.py` stands for `<this skill's folder>/scripts/docread.py`. Commands marked **uv** need pypdf: run them with
`uv run --no-project docread.py ...` (uv fetches pypdf into its cache, nothing is installed). The others run with
`python3 -I docread.py ...`. No uv: `python3 -m pip install pypdf`, then use `python3` for all.

**Run the commands from the project folder and don't set `DOCUMENT_READER_HOME` or point anything at `/tmp`.** The library
goes in `.document-reader/` in the project, which a sandbox (such as Codex's) can write; in `/tmp` the index is lost and the
PDF is downloaded again next time. If uv can't write its own cache, prefix the uv commands with
`UV_CACHE_DIR=.document-reader/.uv-cache`, also in the project.

## Steps

1. **Add the PDF (uv):** first `docread.py list`: a PDF already there needs no `add`, go to step 2. Else
   `docread.py add '<URL or path>' [--slug NAME]`, quoted. An http(s) URL is downloaded into the library; a local
   file, given as a path or a `file://` link as the user pasted it, stays where it is. The slug and title come from
   the PDF's own title when it has one; leave out `--slug` unless the user names one. Prints the slug and the page
   count. Scanned pages without a text layer are read with OCR, about a second a page, in parallel (it says how
   many): on macOS with its built-in text recognition, elsewhere with Tesseract (`--engine` chooses). Without
   Tesseract it warns and names the install command: tell the user, then `index --force`. When the text a scan
   carries is wrong, `add ... --ocr all` reads every page with OCR; `--lang eng+ron` for other languages.
2. **Find the pages:** `docread.py search '<regex>' [--doc SLUG] [-C 2]`, case-insensitive. A hit reads
   `manual p.93 (PDF 114)  3.2 Linker scripts`: printed page 93, page 114 of the file, in that section. Search names
   and terms from the question; try synonyms before concluding something isn't there. A word split at a line end
   ("com-" / "munication") is found too. `toc --doc SLUG` lists chapters
   with pages. Front matter and the index are skipped unless `--all`.
3. **Read the pages:** `docread.py show SLUG <PDF page> [--to <PDF page>]`, at most 10 pages per call. Code keeps its
   indentation. When layout matters (tables, figures, diagrams, a code box): `docread.py render SLUG <PDF page>`
   writes a PNG (needs poppler's `pdftoppm`) and prints its path; open that image. `images SLUG <PDF page>` (uv) saves
   only the pictures embedded in the page.
4. **Answer and cite:** use the printed page for the reader ("*Title*, p.93"), and add the PDF page when they will open
   the file ("p.93 (PDF 114)").
5. **Keep it.** The PDF stays in the library for the next question, in this session or a later one. Remove one only
   when the user asks: `docread.py remove SLUG` deletes its downloaded PDF and text (a local PDF the user gave stays).
   Never delete `.document-reader/` itself. `list` shows what is in the library and how much space it takes.

## Rules

- **Copyright.** Books and paid papers are someone's work: summarise in your own words, quote at most a sentence or
  two, never paste long passages or whole listings, never copy the text out of `.document-reader/` into project files or
  commits, and never send it to an outside service. Cite the page instead.
- **Only the URLs the user gave** are downloaded. `add` refuses a file that isn't a PDF and anything over 500 MB.
- The library is `.document-reader/` at the project root (the closest folder above with `.git`; outside Git, the current
  folder); `$DOCUMENT_READER_HOME` is for the user to set, not you. The library holds a `.gitignore` with
  `*`, so nothing in it is committed; don't change that. One folder per PDF: `p0001.txt`..., `toc.md`, `meta.json`,
  `source.pdf` when downloaded. A `.pdf-reader/` library from before the rename is moved there on the first run.
- Page numbers come from the PDF's page labels; with none, from the printed number in the running header. If neither
  exists, printed and PDF numbers are the same.
