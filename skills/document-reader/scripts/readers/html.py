"""HTML (an EPUB chapter, an unpacked MOBI) to blocks of plain text."""

from __future__ import annotations

import posixpath
import re
import urllib.parse
from html.parser import HTMLParser

from readers import Block

HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
BLOCKS = {
    "p", "div", "li", "tr", "blockquote", "section", "article", "aside", "header", "footer", "nav", "pre",
    "dt", "dd", "figure", "figcaption", "table", "ul", "ol", "dl", "hr", "body", "caption", "address",
    "mbp:pagebreak",
}  # fmt: skip
SKIPPED = {"script", "style", "head", "svg:title", "noscript"}


class Text(HTMLParser):
    """Collects blocks: a heading, paragraph, list item or table row each. A picture becomes
    "[image: <path in the archive> "alt"]" where it stood; a link target is kept as `<file>#<id>`."""

    def __init__(self, href: str) -> None:
        super().__init__(convert_charrefs=True)
        self.href = href  # this file's path in the archive, for links and pictures
        self.blocks: list[Block] = []
        self.words: list[str] = []
        self.level = 0
        self.ids: list[str] = []
        self.skip = 0
        self.pre = 0
        self.cell = False
        self.page_break = False  # a MOBI <mbp:pagebreak/>: the next block starts a new part

    def resolve(self, src: str) -> str:
        src = urllib.parse.unquote(src.split("#")[0])
        return posixpath.normpath(posixpath.join(posixpath.dirname(self.href), src))

    def end_block(self) -> None:
        text = "".join(self.words)
        if not self.pre:
            text = "\n".join(re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")).strip()
        if text.strip() or self.ids:
            self.blocks.append(Block(text, self.level, ids=tuple(self.ids), new_part=self.page_break))
            self.page_break = False
        self.words, self.level, self.ids, self.cell = [], 0, [], False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag in SKIPPED:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in BLOCKS or tag in HEADINGS:
            self.end_block()
        if tag in HEADINGS:
            self.level = HEADINGS[tag]
        if tag == "mbp:pagebreak":
            self.page_break = True
        if tag == "pre":
            self.pre += 1
        for key in ("id", "name") if tag == "a" else ("id",):
            if a.get(key):
                self.ids.append(f"{self.href}#{a[key]}")
        if tag in ("td", "th"):
            if self.cell:
                self.words.append(" | ")
            self.cell = True
        elif tag == "br":
            self.words.append("\n")
        elif tag in ("img", "image"):
            src = a.get("src") or a.get("xlink:href") or a.get("href") or ""
            alt = (a.get("alt") or "").replace('"', "'").replace("]", ")").strip()
            if src and not src.startswith("data:"):
                self.words.append(f" [image: {self.resolve(src)}" + (f' "{alt}"' if alt else "") + "] ")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in BLOCKS or tag in HEADINGS:
            self.end_block()
        if tag == "pre":
            self.pre = max(0, self.pre - 1)

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.words.append(data if self.pre else re.sub(r"\s+", " ", data))

    def close(self) -> None:
        super().close()
        self.end_block()


def blocks(html: str, href: str) -> list[Block]:
    """The blocks of one HTML file, the first marked as the start of a new part."""
    parser = Text(href)
    parser.feed(html)
    parser.close()
    return [Block("", ids=(href,), new_part=True), *parser.blocks]


def decode(data: bytes) -> str:
    m = re.search(rb"""encoding=["']([\w-]+)|charset=["']?([\w-]+)""", data[:1024])
    encoding = (m.group(1) or m.group(2)).decode() if m else "utf-8"
    try:
        return data.decode(encoding, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")
