r"""LaTeX (.tex): the source with \input and \include files put in place, cut into parts at
\chapter and \section; each part says which file and line it starts at (standard library)."""

from __future__ import annotations

import re
from pathlib import Path

from readers import Block, Extract, chunk

INCLUDE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")
SECTION = re.compile(r"\\(part|chapter|section|subsection|subsubsection)\*?\s*(?:\[[^\]]*\])?\s*\{")
LEVEL = {"part": 1, "chapter": 2, "section": 3, "subsection": 4, "subsubsection": 5}


def braced(text: str, start: int) -> str:
    """The text inside the braces that open at `start`, nested braces included."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start + 1 : i]
    return text[start + 1 :]


def plain(tex: str) -> str:
    r"""A heading without markup: \emph{x} -> x, ~ -> space."""
    tex = re.sub(r"\\[a-zA-Z]+\*?\s*(\[[^\]]*\])?", "", tex)
    return " ".join(tex.replace("{", "").replace("}", "").replace("~", " ").split())


def title(path: Path) -> str | None:
    text = path.read_text(errors="replace")
    m = re.search(r"\\title\s*(?:\[[^\]]*\])?\s*\{", text)
    return plain(braced(text, m.end() - 1)) or None if m else None


def lines(path: Path, root: Path, seen: set[Path]) -> list[tuple[str, str]]:
    """Each line with "file:line", included files in place (each file once, no loops)."""
    seen.add(path.resolve())
    name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
    out = []
    for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        code = re.split(r"(?<!\\)%", line)[0]  # without a comment; \% is a percent sign
        m = INCLUDE.search(code)
        if m:
            child = (
                (root / m.group(1).strip()).with_suffix(".tex")
                if not m.group(1).endswith(".tex")
                else root / m.group(1).strip()
            )
            if child.is_file() and child.resolve() not in seen:
                out += lines(child, root, seen)
                continue
        out.append((line, f"{name}:{number}"))
    return out


def read(path: Path, folder: Path, options: dict) -> Extract:
    blocks: list[Block] = []
    paragraph: list[str] = []
    where = ""
    for line, place in lines(path, path.parent, set()):
        m = SECTION.match(line.lstrip())
        if (m or not line.strip()) and paragraph:  # a heading or a blank line ends a paragraph
            blocks.append(Block("\n".join(paragraph), 0, where))
            paragraph = []
        if m:
            heading = plain(braced(line.lstrip(), m.end() - 1))
            blocks.append(Block(line, LEVEL[m.group(1)], place, title=heading))
            continue
        if line.strip():
            if not paragraph:
                where = place
            paragraph.append(line)
    if paragraph:
        blocks.append(Block("\n".join(paragraph), 0, where))
    units, toc, _ = chunk(blocks)
    return Extract("part", units, toc)
