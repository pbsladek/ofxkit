import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from html import escape
from pathlib import Path
from typing import BinaryIO, TextIO

from ._output import checked_output, document_header, write_file
from .exceptions import InvalidStructureError
from .models import Issue, Profile
from .models.profile import resolve_profile
from .parser.reader import (
    MAX_DEPTH,
    OfxPreprocessedFile,
    check_text,
    compatible_xml,
    statement_encoding,
    validated_tree,
)
from .parser.standard import XML_ROOT, XML_START

_TAG_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")


def _validate_name(name: str) -> None:
    if not _TAG_NAME.fullmatch(name):
        raise InvalidStructureError("Invalid OFX tag name")


class TagNode:
    __slots__ = ("_children", "data", "tag")

    def __init__(self, tag: str, data: str = "") -> None:
        _validate_name(tag)
        self._children: list[TagNode] = []
        self.tag = tag
        self.data = data

    @property
    def nodes(self) -> dict[str, TagNode | list[TagNode]]:
        groups: dict[str, TagNode | list[TagNode]] = {}
        for child in self._children:
            key = child.tag.lower()
            existing = groups.get(key)
            if existing is None:
                groups[key] = child
            elif isinstance(existing, list):
                existing.append(child)
            else:
                groups[key] = [existing, child]
        return groups

    def add_tag(self, name: str) -> TagNode:
        child = TagNode(name.upper())
        self._children.append(child)
        return child

    def del_tag(self, name: str) -> None:
        key = name.lower()
        self._children = [child for child in self._children if child.tag.lower() != key]

    def __setattr__(self, name: str, value: object) -> None:
        if name in {
            "_children",
            "_strict",
            "_profile",
            "diagnostics",
            "tag",
            "data",
            "headers",
            "xml",
        }:
            object.__setattr__(self, name, value)
            return
        replacements = []
        for item in value if isinstance(value, list) else [value]:
            tag = TagNode(name.upper())
            if isinstance(item, TagNode):
                tag._children = item._children.copy()
                tag.data = item.data
            else:
                tag.data = str(item)
            replacements.append(tag)
        remaining = iter(replacements)
        children = []
        for child in self._children:
            if child.tag.lower() != name.lower():
                children.append(child)
            elif (replacement := next(remaining, None)) is not None:
                children.append(replacement)
        children.extend(remaining)
        self._children = children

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

    def find(self, name: str, item_list: list[TagNode]) -> None:
        for child in self._children:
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

    def _lines(
        self, depth: int = 0, *, xml: bool = False, qualified: bool = False
    ) -> Iterator[tuple[str, int]]:
        _validate_name(self.tag)
        if depth >= MAX_DEPTH:
            raise InvalidStructureError("OFX nesting depth limit exceeded")
        if self.data and self._children:
            raise InvalidStructureError("Mixed OFX content")
        if not self._children:
            check_text(self.data)
            data = escape(self.data or "", quote=False)
            ending = f"</{self.tag}>" if xml or self.tag.upper() == "OFX" else ""
            yield f"<{self.tag}>{data}{ending}", depth
            return
        yield XML_START if qualified else f"<{self.tag}>", depth
        for node in self._children:
            yield from node._lines(depth + 1, xml=xml)
        yield "</ofx:OFX>" if qualified else f"</{self.tag}>", depth

    def format(self) -> list[list[str | int]]:
        return [[line, depth] for line, depth in self._lines()]


class Editor(TagNode):
    """Edit an OFX document as a tree of tags or as an ElementTree element."""

    def __init__(
        self,
        ofx_data: str | bytes | os.PathLike[str] | BinaryIO | TextIO | None = None,
        *,
        profile: Profile | None = None,
        strict: bool | None = None,
    ) -> None:
        super().__init__("OFX")
        self._profile = resolve_profile(profile, strict)
        self._strict = self._profile != "compatibility"
        self.diagnostics: list[Issue] = []
        self.headers: dict[str, str] = {}
        self.xml: ET.Element | None = None
        if ofx_data is not None:
            if isinstance(ofx_data, os.PathLike) or (
                isinstance(ofx_data, str)
                and "<" not in ofx_data
                and ofx_data.lower().endswith((".ofx", ".qfx"))
            ):
                with Path(ofx_data).open("rb") as stream:
                    self.parse(stream)
            else:
                self.parse(ofx_data)

    def parse(self, ofx: bytes | str | BinaryIO | TextIO) -> None:
        source = OfxPreprocessedFile(
            ofx, strict=self._strict, qfx=self._profile == "qfx"
        )
        headers = {k: v if v is not None else "NONE" for k, v in source.headers.items()}
        for key, default in (
            ("OFXHEADER", "100"),
            ("VERSION", "102"),
            ("SECURITY", "NONE"),
            ("OLDFILEUID", "NONE"),
            ("NEWFILEUID", "NONE"),
        ):
            if not self._strict and key not in headers:
                headers[key] = (
                    "200"
                    if key == "OFXHEADER" and headers.get("VERSION", "").startswith("2")
                    else default
                )
        text = source.text
        try:
            root = (
                validated_tree(source, writing=not source.qfx)
                if self._strict
                else compatible_xml(text[text.index("<") :], source.diagnostics)
            )
            if root.tag == XML_ROOT:
                root.tag = "OFX"
        except (ET.ParseError, ValueError) as error:
            raise InvalidStructureError("Invalid OFX tree") from error
        self._replace_tree(root)
        self.headers = headers
        self.diagnostics = source.diagnostics

    def _replace_tree(self, root: ET.Element) -> None:
        if root.tag.upper() != "OFX":
            raise InvalidStructureError("Missing OFX root")
        tree = self._load_xml(root, 0)
        self._children = tree._children
        self.data = tree.data
        self.xml = root

    def _load_xml(self, xml: ET.Element, depth: int) -> TagNode:
        if depth >= MAX_DEPTH:
            raise InvalidStructureError("OFX nesting depth limit exceeded")
        node = TagNode(xml.tag.upper(), (xml.text or "").strip())
        if (node.data and len(xml)) or (xml.tail or "").strip():
            raise InvalidStructureError("Mixed OFX content")
        for child in xml:
            node._children.append(self._load_xml(child, depth + 1))
        return node

    def reload_xml(self) -> None:
        if self.xml is None:
            raise InvalidStructureError("No XML tree loaded")
        self._replace_tree(self.xml)

    def write(self, output_file: str | os.PathLike[str]) -> None:
        write_file(
            Path(output_file), str(self).encode(statement_encoding(self.headers))
        )

    def __str__(self) -> str:
        header, xml = document_header(self.headers, self._strict)
        lines = self._lines(xml=xml, qualified=xml and self._strict)
        body = "\r\n".join("\t" * depth + line for line, depth in lines)
        return checked_output(header + "\r\n" + body, self._profile)
