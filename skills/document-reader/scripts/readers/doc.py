"""Old Word files (.doc): converted to .docx by a tool the computer has, then read as .docx."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from readers import Block, Extract, chunk, die, docx

LIBREOFFICE_APP = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")


def title(path: Path) -> str | None:
    return None  # the old format keeps it in a binary property set; the file name will do


def read(path: Path, folder: Path, options: dict) -> Extract:
    converted = folder / "converted.docx"
    office = (
        shutil.which("soffice")
        or shutil.which("libreoffice")
        or (str(LIBREOFFICE_APP) if LIBREOFFICE_APP.exists() else None)
    )
    if shutil.which("textutil"):  # built into macOS
        subprocess.run(
            ["textutil", "-convert", "docx", "-output", str(converted), str(path)], check=True, capture_output=True
        )
    elif office:
        with tempfile.TemporaryDirectory() as tmp:
            cmd = [office, "--headless", "--convert-to", "docx", "--outdir", tmp, str(path)]
            subprocess.run(cmd, check=True, capture_output=True)
            shutil.move(str(next(Path(tmp).glob("*.docx"))), converted)
    elif shutil.which("antiword"):  # text only: no headings, tables or pictures
        text = subprocess.run(["antiword", str(path)], check=True, capture_output=True, text=True).stdout
        units, toc, _ = chunk([Block(paragraph) for paragraph in text.split("\n\n")])
        return Extract("part", units, toc)
    else:
        die(
            "an old Word file (.doc) needs a converter: textutil (built into macOS), LibreOffice "
            "(apt install libreoffice-writer) or antiword (apt install antiword). Or save it as .docx."
        )
    extract = docx.read(converted, folder, options)
    extract.extra["converted"] = "converted.docx"
    return extract
