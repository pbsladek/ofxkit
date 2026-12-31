import os
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

from ._codec.dates import format_date, parse_date
from ._codec.decimals import format_decimal, parse_decimal
from ._codec.encoding import encode
from ._codec.reader import (
    MAX_INPUT_SIZE,
    OfxPreprocessedFile,
    Source,
    validated_tree,
)
from ._codec.xml import compatible_xml
from ._context import WriteOptions
from ._io import Input, input_stream, write_file
from ._output import checked_output, document_header
from ._qfx import check_editor_qfx
from ._validation.rules import XML_ROOT, field_order
from ._writer.wire import render
from .diagnostics import Diagnostic, ValidationResult
from .enums import FileFormat, Format, ParseMode, WriteMode
from .exceptions import OfxError, StructureError
from .models import Headers


def _name(tag: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", tag):
        raise StructureError("Invalid OFX tag name")
    return tag.upper()


class Element:
    """An editable view of one element in the document tree."""

    __slots__ = ("_headers", "_node")

    def __init__(self, node: ET.Element, headers: Headers | None = None) -> None:
        self._node = node
        self._headers = headers if headers is not None else Headers()

    @property
    def tag(self) -> str:
        return self._node.tag

    @property
    def text(self) -> str:
        return self._node.text or ""

    def find(self, name: str) -> Element | None:
        """Find the first matching descendant."""
        node = self._node.find(".//" + _name(name))
        return Element(node, self._headers) if node is not None else None

    def findall(self, name: str) -> list[Element]:
        return [
            Element(item, self._headers)
            for item in self._node.iterfind(".//" + _name(name))
        ]

    def _single(self, name: str) -> ET.Element | None:
        children = self._node.findall(_name(name))
        if len(children) > 1:
            raise StructureError("Expected a unique direct child")
        return children[0] if children else None

    def require(self, name: str) -> Element:
        """Return one direct child, raising if missing or ambiguous."""
        child = self._single(name)
        if child is None:
            raise StructureError("Missing required field")
        return Element(child, self._headers)

    def remove_field(self, name: str) -> None:
        if (child := self._single(name)) is not None:
            self._node.remove(child)

    def get_decimal(self, name: str) -> Decimal | None:
        if (child := self._single(name)) is None:
            return None
        try:
            return parse_decimal(child)
        except InvalidOperation:
            raise StructureError("Invalid decimal field") from None

    def set_decimal(self, name: str, value: Decimal) -> None:
        self.set_text(name, format_decimal(value, _name(name)))

    def get_datetime(self, name: str) -> date | None:
        if (child := self._single(name)) is None:
            return None
        if len(child):
            raise StructureError("Expected scalar date")
        try:
            return parse_date(child.text or "")
        except ValueError, OverflowError:
            raise StructureError("Invalid date field") from None

    def set_datetime(self, name: str, value: date) -> None:
        self.set_text(
            name, format_date(value, strict=True, original=self.get_text(name))
        )

    def get_text(self, name: str) -> str | None:
        """Read one direct scalar child without creating it."""
        child = self._single(name)
        if child is None:
            return None
        if len(child):
            raise StructureError("Expected a scalar field")
        return child.text or ""

    def set_text(self, name: str, value: str) -> None:
        """Update a unique scalar child or insert in schema order."""
        child = self._single(name)
        if child is None:
            self.add(name, value)
        elif len(child):
            raise StructureError("Expected a scalar field")
        else:
            child.text = value

    def add(self, name: str, value: str | None = None) -> Element:
        child = ET.Element(_name(name))
        child.text = value
        version = self._headers.version
        order = field_order(self.tag, version.value) if version else {}
        if child.tag in order:
            for index, other in enumerate(self._node):
                if other.tag in order and order[other.tag] > order[child.tag]:
                    self._node.insert(index, child)
                    break
            else:
                self._node.append(child)
        else:
            self._node.append(child)
        return Element(child, self._headers)

    def remove(self, child: Element) -> None:
        self._node.remove(child._node)


class Editor(Element):
    """Edit one document tree. Loading and serialization are explicit."""

    __slots__ = ("_config", "_diagnostics")

    def __init__(self, *, format: Format = "ofx", mode: WriteMode = "strict") -> None:
        super().__init__(ET.Element("OFX"))
        self._config = WriteOptions(format=FileFormat(format), mode=ParseMode(mode))
        self._diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def headers(self) -> Headers:
        return self._headers

    @headers.setter
    def headers(self, headers: Headers) -> None:
        if headers is not self._headers:
            self._headers.clear()
            self._headers.update(headers)

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        return self._diagnostics

    @property
    def xml(self) -> ET.Element:
        """Live root element. Direct changes are reflected immediately."""
        return self._node

    @classmethod
    def load(
        cls, source: Input, *, format: Format = "ofx", mode: WriteMode = "strict"
    ) -> Editor:
        doc = cls(format=format, mode=mode)
        with input_stream(source) as stream:
            doc._read(stream)
        return doc

    @classmethod
    def loads(
        cls, data: str | bytes, *, format: Format = "ofx", mode: WriteMode = "strict"
    ) -> Editor:
        if not isinstance(data, (bytes, str)):
            raise TypeError("loads() requires text or bytes")
        doc = cls(format=format, mode=mode)
        doc._read(data)
        return doc

    def _read(self, data: Source) -> None:
        source = OfxPreprocessedFile(
            data, strict=self._config.strict, qfx=self._config.qfx
        )
        self.headers = source.headers
        if self._config.strict:
            root = validated_tree(source, writing=not self._config.qfx)
        else:
            try:
                root = compatible_xml(
                    source.text[source.text.index("<") :],
                    source.diagnostics,
                    MAX_INPUT_SIZE,
                )
            except (ET.ParseError, ValueError) as error:
                raise StructureError("Invalid OFX tree") from error
            if root.tag == XML_ROOT:
                root.tag = "OFX"
            if root.tag.upper() != "OFX":
                raise StructureError("Missing OFX root")
            for node in root.iter():
                node.tag = _name(node.tag)
                if node is not root and node.tag == "OFX":
                    raise StructureError("Nested OFX root")
                if node.attrib:
                    raise StructureError("Unexpected OFX attributes")
                if (node.tail or "").strip() or (
                    len(node) and (node.text or "").strip()
                ):
                    raise StructureError("Mixed OFX content")
            if self._config.qfx:
                check_editor_qfx(root, source.diagnostics)
        for node in root.iter():
            if node.text:
                node.text = node.text.strip()
        self._node = root
        self._diagnostics = tuple(source.diagnostics)

    def _serialize(self, config: WriteOptions) -> str:
        if self.xml.tag != "OFX":
            raise StructureError("Expected OFX root")
        try:
            header, xml = document_header(self.headers, config.strict)
            body = render(self.xml, 0, xml, xml and config.strict)
            if not config.strict:
                if any(
                    child.tag.upper() == "OFX"
                    for child in self.xml.iter()
                    if child is not self.xml
                ):
                    raise StructureError("Nested OFX root")
                if config.qfx:
                    check_editor_qfx(self.xml)
            return checked_output(header + "\r\n" + body, config)
        except OfxError:
            raise
        except ValueError as error:
            raise StructureError(str(error)) from error

    def validate(self) -> ValidationResult:
        """Validate the current tree for strict export, even after compatible import."""
        try:
            encode(
                self._serialize(WriteOptions(format=self._config.format)), self.headers
            )
        except OfxError as error:
            return ValidationResult._failure(error)
        return ValidationResult()

    def dumps(self) -> str:
        return self._serialize(self._config)

    def dump_bytes(self) -> bytes:
        return encode(self.dumps(), self._headers)

    def save(
        self, destination: str | os.PathLike[str], *, overwrite: bool = False
    ) -> None:
        write_file(Path(destination), self.dump_bytes(), overwrite=overwrite)
