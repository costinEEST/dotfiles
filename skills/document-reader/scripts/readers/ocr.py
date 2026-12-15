"""OCR for scanned PDF pages: macOS's own text recognition (Vision) on a Mac, else Tesseract."""

from __future__ import annotations

import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from readers import clean, die

INSTALL = {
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


def has_vision() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision  # noqa: F401  (pyobjc-framework-Vision, from docread.py's header)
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
            + "; ".join(f"{tool}: {INSTALL[tool]}" for tool in missing)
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
