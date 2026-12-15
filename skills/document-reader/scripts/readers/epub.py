"""EPUB: the chapters in reading order, cut into parts; the book's own contents (standard library)."""

from __future__ import annotations

import posixpath
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from readers import Extract, chunk, die
from readers.html import blocks, decode

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
}
HTML_TYPES = ("application/xhtml+xml", "text/html", "application/x-dtbook+xml")
FONT_OBFUSCATION = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")


def package(z: zipfile.ZipFile) -> tuple[ET.Element, str]:
    """The package document (.opf) and the folder it is in."""
    container = ET.fromstring(z.read("META-INF/container.xml"))
    rootfile = container.find(".//c:rootfile", NS)
    if rootfile is None:
        die("this EPUB has no package document")
    path = rootfile.get("full-path", "")
    return ET.fromstring(z.read(path)), posixpath.dirname(path)


def title(path: Path) -> str | None:
    with zipfile.ZipFile(path) as z:
        opf, _ = package(z)
    found = opf.find(".//dc:title", NS)
    return " ".join(found.text.split()) if found is not None and found.text else None


def check_drm(z: zipfile.ZipFile) -> None:
    """Encrypted chapters (DRM) can't be read; only obfuscated fonts are fine."""
    if "META-INF/encryption.xml" not in z.namelist():
        return
    enc = z.read("META-INF/encryption.xml").decode("utf-8", "replace")
    methods = [m.split('"')[0] for m in enc.split('Algorithm="')[1:]]
    if any(method not in FONT_OBFUSCATION for method in methods) or "rights.xml" in " ".join(z.namelist()):
        die("this EPUB is locked with DRM; only a DRM-free copy can be read")


def read(path: Path, folder: Path, options: dict) -> Extract:
    with zipfile.ZipFile(path) as z:
        check_drm(z)
        opf, base = package(z)
        manifest = {}
        for item in opf.iterfind(".//opf:manifest/opf:item", NS):
            href = posixpath.normpath(posixpath.join(base, urllib.parse.unquote(item.get("href", ""))))
            manifest[item.get("id")] = (href, item.get("media-type", ""), item.get("properties", ""))
        spine = opf.find(".//opf:spine", NS)
        if spine is None:
            die("this EPUB has no reading order (spine)")
        found = []
        names = set(z.namelist())
        for ref in spine.iterfind("opf:itemref", NS):
            href, media, _ = manifest.get(ref.get("idref"), ("", "", ""))
            if href in names and media in HTML_TYPES:
                found += blocks(decode(z.read(href)), href)
        units, headings, anchors = chunk(found)
        toc = nav_toc(z, manifest, spine.get("toc"), anchors) or headings
    return Extract("part", units, toc)


def nav_toc(z: zipfile.ZipFile, manifest: dict, ncx_id: str | None, anchors: dict[str, int]) -> list[dict]:
    """The contents the book gives: the EPUB 3 nav page, else the EPUB 2 NCX file."""
    entries: list[tuple[int, str, str]] = []  # depth, title, target
    nav = next((href for href, _, props in manifest.values() if "nav" in props.split()), None)
    if nav:
        parser = Nav(nav)
        parser.feed(decode(z.read(nav)))
        entries = parser.entries
    ncx = manifest.get(ncx_id, (None,))[0] or next(
        (h for h, m, _ in manifest.values() if m == "application/x-dtbncx+xml"), None
    )
    if not entries and ncx:
        root = ET.fromstring(z.read(ncx))

        def walk(point: ET.Element, depth: int) -> None:
            for child in point.iterfind("ncx:navPoint", NS):
                label = child.findtext("ncx:navLabel/ncx:text", "", NS)
                src = child.find("ncx:content", NS)
                if src is not None:
                    target = posixpath.normpath(
                        posixpath.join(posixpath.dirname(ncx), urllib.parse.unquote(src.get("src", "")))
                    )
                    entries.append((depth, " ".join(label.split()), target))
                walk(child, depth + 1)

        nav_map = root.find("ncx:navMap", NS)
        if nav_map is not None:
            walk(nav_map, 0)
    toc = []
    for depth, label, target in entries:
        n = anchors.get(target) or anchors.get(target.split("#")[0])
        if n and label:
            toc.append({"depth": depth, "title": label, "n": n})
    return toc


class Nav(HTMLParser):
    """The links of an EPUB 3 nav page's table of contents, with their list depth."""

    def __init__(self, href: str) -> None:
        super().__init__(convert_charrefs=True)
        self.href = href
        self.entries: list[tuple[int, str, str]] = []
        self.in_toc = 0
        self.depth = -1
        self.link: str | None = None
        self.words: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "nav":
            if self.in_toc or "toc" in a.get("epub:type", "").split() or a.get("role") == "doc-toc":
                self.in_toc += 1
        elif self.in_toc and tag == "ol":
            self.depth += 1
        elif self.in_toc and tag == "a" and a.get("href"):
            src = urllib.parse.unquote(a["href"])
            self.link = posixpath.normpath(posixpath.join(posixpath.dirname(self.href), src))
            self.words = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self.in_toc:
            self.in_toc -= 1
        elif self.in_toc and tag == "ol":
            self.depth -= 1
        elif tag == "a" and self.link:
            self.entries.append((max(self.depth, 0), " ".join("".join(self.words).split()), self.link))
            self.link = None

    def handle_data(self, data: str) -> None:
        if self.link:
            self.words.append(data)
