"""What Word (.docx) and PowerPoint (.pptx) files share: a zip of XML parts linked by relationships."""

from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
VML_IMAGE = "{urn:schemas-microsoft-com:vml}imagedata"


def rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """A part's relationships: id -> (target path in the zip, type)."""
    path = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if path not in z.namelist():
        return {}
    found = {}
    for rel in ET.fromstring(z.read(path)).iter(PKG_REL + "Relationship"):
        if rel.get("TargetMode") == "External":
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(part), rel.get("Target", "")))
        found[rel.get("Id", "")] = (target.lstrip("/"), rel.get("Type", ""))
    return found


def picture(element: ET.Element, links: dict[str, tuple[str, str]]) -> str | None:
    """The "[image: path]" mark for a picture element (DrawingML blip or old VML), if it is one."""
    if element.tag == A + "blip":
        rid = element.get(REL + "embed") or element.get(REL + "link")
    elif element.tag == VML_IMAGE:
        rid = element.get(REL + "id")
    else:
        return None
    target = links.get(rid or "")
    return f"[image: {target[0]}]" if target else None


def core_title(path: Path) -> str | None:
    """The title in the file's properties (File > Properties), when it is set."""
    with zipfile.ZipFile(path) as z:
        if "docProps/core.xml" not in z.namelist():
            return None
        found = ET.fromstring(z.read("docProps/core.xml")).findtext("{http://purl.org/dc/elements/1.1/}title")
    return " ".join(found.split()) if found and found.strip() else None
