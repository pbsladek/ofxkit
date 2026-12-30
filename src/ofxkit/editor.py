import os
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from html import escape
from io import BytesIO, StringIO
from pathlib import Path
from typing import BinaryIO, TextIO

from .exceptions import InvalidStructureError
from .parser.reader import OfxPreprocessedFile, statement_encoding


class TagNode:
    def __init__(self, tag: str) -> None:
        self.nodes: dict[str, TagNode | list[TagNode]] = {}
        self.tag = tag
        self.data = ""

    def add_tag(self, name: str) -> TagNode:
        key = name.lower()
        child = TagNode(name.upper())
        existing = self.nodes.get(key)
        if existing is None:
            self.nodes[key] = child
        elif isinstance(existing, list):
            existing.append(child)
        else:
            self.nodes[key] = [existing, child]
        return child

    def del_tag(self, name: str) -> None:
        self.nodes.pop(name.lower(), None)

    def __setattr__(self, name: str, value: object) -> None:
        if name in {"nodes", "tag", "data", "headers", "xml"}:
            object.__setattr__(self, name, value)
            return
        self.del_tag(name)
        for item in value if isinstance(value, list) else [value]:
            tag = self.add_tag(name)
            if isinstance(item, TagNode):
                tag.nodes = item.nodes
                tag.data = item.data
            else:
                tag.data = str(item)

    def __getattr__(self, name: str) -> TagNode | list[TagNode]:
        if name.startswith("_"):
            raise AttributeError(name)
        child = self.nodes.get(name.lower())
        return self.add_tag(name) if child is None else child

    def __delattr__(self, name: str) -> None:
        if name.lower() in self.nodes:
            self.del_tag(name)
        else:
            object.__delattr__(self, name)

    def __getitem__(self, name: str) -> list[TagNode]:
        matches: list[TagNode] = []
        self.find(name.lower(), matches)
        return matches

    def _children(self) -> Iterator[TagNode]:
        for child in self.nodes.values():
            if isinstance(child, list):
                yield from child
            else:
                yield child

    def find(self, name: str, item_list: list[TagNode]) -> None:
        for child in self._children():
            if child.tag.lower() == name:
                item_list.append(child)
            child.find(name, item_list)

    def __iter__(self) -> Iterator[TagNode | list[TagNode]]:
        yield from self.nodes.values()

    def __contains__(self, item: str) -> bool:
        return item.lower() in self.nodes

    def __len__(self) -> int:
        return len(self.nodes)

    def __str__(self) -> str:
        return os.linesep.join("\t" * depth + line for line, depth in self._lines())

    def _lines(self, depth: int = 0) -> Iterator[tuple[str, int]]:
        if self.data or not self.nodes:
            data = escape(self.data or "", quote=False)
            ending = "</OFX>" if self.tag.upper() == "OFX" else ""
            yield f"<{self.tag}>{data}{ending}", depth
            return
        yield f"<{self.tag}>", depth
        for node in self._children():
            yield from node._lines(depth + 1)
        yield f"</{self.tag}>", depth

    def format(self) -> list[list[str | int]]:
        return [[line, depth] for line, depth in self._lines()]


class Editor(TagNode):
    """Edit an OFX document as a tree of tags or as an ElementTree element."""

    def __init__(
        self, ofx_data: str | bytes | os.PathLike[str] | BinaryIO | TextIO | None = None
    ) -> None:
        super().__init__("OFX")
        self.headers: dict[str, str] = {}
        self.xml: ET.Element | None = None
        if ofx_data is not None:
            if isinstance(ofx_data, os.PathLike) or (
                isinstance(ofx_data, str)
                and "<" not in ofx_data
                and ofx_data.lower().endswith((".ofx", ".qfx"))
            ):
                ofx_data = Path(ofx_data).read_bytes()
            self.parse(ofx_data)

    def parse(self, ofx: bytes | str | BinaryIO | TextIO) -> None:
        if isinstance(ofx, bytes):
            ofx = BytesIO(ofx)
        elif isinstance(ofx, str):
            ofx = StringIO(ofx)
        source = OfxPreprocessedFile(ofx)
        self.headers = {
            k: v if v is not None else "NONE" for k, v in source.headers.items()
        }
        for key, default in (
            ("OFXHEADER", "100"),
            ("VERSION", "102"),
            ("SECURITY", "NONE"),
            ("OLDFILEUID", "NONE"),
            ("NEWFILEUID", "NONE"),
        ):
            self.headers.setdefault(key, default)
        text = source.fh.read()
        try:
            self.xml = ET.fromstring(text[text.index("<") :])
        except (ET.ParseError, ValueError) as error:
            raise InvalidStructureError("Invalid OFX tree") from error
        if self.xml.tag.upper() != "OFX":
            raise InvalidStructureError("Missing OFX root")
        self.reload_xml()

    def load_from_xml(self, ofx: TagNode, xml: ET.Element) -> None:
        ofx.data = (xml.text or "").strip()
        for child in xml:
            tag = ofx.add_tag(child.tag)
            self.load_from_xml(tag, child)

    def reload_xml(self) -> None:
        if self.xml is None:
            raise InvalidStructureError("No XML tree loaded")
        super().__init__("OFX")
        self.load_from_xml(self, self.xml)

    def write(self, output_file: str | os.PathLike[str]) -> None:
        Path(output_file).write_bytes(
            str(self).encode(statement_encoding(self.headers))
        )

    def __str__(self) -> str:
        headers = os.linesep.join(
            f"{key}:{value}" for key, value in self.headers.items()
        )
        return headers + os.linesep * 2 + super().__str__()
