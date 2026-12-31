import codecs
import re
from typing import BinaryIO, TextIO
from xml.etree import ElementTree as ET

from .._io import read_stream
from .._qfx import validate_qfx
from .._validation.rules import (
    SGML_KEYS,
    XML_KEYS,
    XML_ROOT,
    read_headers,
    validate,
)
from ..diagnostics import Diagnostic
from ..enums import Action
from ..exceptions import EncodingError, ParseError, ResourceLimitError, StructureError
from ..models import Headers
from .encoding import (
    MAX_HEADER_SIZE,
    XML_ENCODING,
    charset_codec,
    decode,
    legacy_headers,
    statement_encoding,
)
from .sgml import normalize
from .xml import compatible_xml, repair_entities

MAX_INPUT_SIZE = 16 * 1024 * 1024
MAX_ELEMENTS = 200_000
MAX_DEPTH = 64
_INVALID_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def check_text(text: str) -> None:
    if _INVALID_TEXT.search(text):
        raise StructureError("Invalid character in OFX text")


type Source = bytes | str | BinaryIO | TextIO


class OfxFile:
    def __init__(
        self,
        source: Source,
        *,
        strict: bool = False,
        qfx: bool = False,
        diagnostics: list[Diagnostic] | None = None,
    ) -> None:
        self.qfx = qfx
        self.diagnostics = diagnostics if diagnostics is not None else []
        if isinstance(source, (bytes, str)):
            data = source
        else:
            data = read_stream(source, MAX_INPUT_SIZE)
        if len(data) > MAX_INPUT_SIZE:
            raise ResourceLimitError("OFX input size limit exceeded")
        input_encoding = None
        if isinstance(data, bytes):
            text, input_encoding = decode(data, strict, self.diagnostics)
        else:
            text = data.removeprefix("\ufeff")
        check_text(text)
        start = text.find("<")
        self.strict = strict
        prefix = text[:start] if start >= 0 else text
        if len(prefix) > MAX_HEADER_SIZE:
            raise ResourceLimitError("OFX header size limit exceeded")
        if not strict and not prefix.strip() and start > 0:
            text = text[start:]
            prefix = ""
            self.diagnostics.append(
                Diagnostic(action=Action.REPAIRED, code="LEADING_WHITESPACE")
            )
        header = read_headers(prefix or text[:MAX_HEADER_SIZE], strict)
        self.headers = Headers(header if header is not None else legacy_headers(prefix))
        if not strict:
            required = XML_KEYS if header is not None else SGML_KEYS
            if not set(required).issubset(self.headers):
                self.diagnostics.append(
                    Diagnostic(action=Action.REPAIRED, code="MISSING_HEADER")
                )
            else:
                try:
                    read_headers(prefix or text[:MAX_HEADER_SIZE], True)
                except ParseError:
                    self.diagnostics.append(
                        Diagnostic(action=Action.REPAIRED, code="NONSTANDARD_HEADER")
                    )
            if header is None and any(
                d.code == "ENCODING_MISMATCH" for d in self.diagnostics
            ):
                self.headers.update(ENCODING="UTF-8", CHARSET=None)
        if strict and isinstance(data, bytes) and self.headers["OFXHEADER"] == "200":
            declaration = XML_ENCODING.match(text[:MAX_HEADER_SIZE])
            if declaration:
                declared = charset_codec(declaration[1])
                for bom, encoding in (
                    (codecs.BOM_UTF32_LE, "utf-32-le"),
                    (codecs.BOM_UTF32_BE, "utf-32-be"),
                    (codecs.BOM_UTF16_LE, "utf-16-le"),
                    (codecs.BOM_UTF16_BE, "utf-16-be"),
                    (codecs.BOM_UTF8, "utf-8"),
                ):
                    if data.startswith(bom):
                        if declared not in (
                            encoding,
                            encoding.removesuffix("-le").removesuffix("-be"),
                        ):
                            raise EncodingError(
                                "XML encoding does not match byte order mark"
                            )
                        break
        declared = statement_encoding(self.headers)
        if declaration := XML_ENCODING.match(text[:1024]):
            declared = charset_codec(declaration[1])
        self.encoding = input_encoding or declared
        self.text = text


class OfxPreprocessedFile(OfxFile):
    def __init__(
        self,
        source: Source,
        *,
        strict: bool = False,
        qfx: bool = False,
        diagnostics: list[Diagnostic] | None = None,
    ) -> None:
        super().__init__(source, strict=strict, qfx=qfx, diagnostics=diagnostics)
        self.text = normalize(
            self.text,
            self.headers.get("OFXHEADER"),
            strict,
            self.diagnostics,
            MAX_DEPTH,
            MAX_ELEMENTS,
        )


def _legacy_tree(text: str) -> ET.Element:
    from bs4 import BeautifulSoup
    from bs4.element import CData, NavigableString, Tag

    def convert(tag: Tag, depth: int) -> ET.Element:
        if depth > MAX_DEPTH:
            raise ResourceLimitError("OFX nesting depth limit exceeded")
        element = ET.Element(tag.name)
        parts = []
        for child in tag.contents:
            if isinstance(child, Tag):
                element.append(convert(child, depth + 1))
            elif type(child) in (NavigableString, CData):
                parts.append(str(child))
        element.text = "".join(parts)
        # Release leaf text as we go to avoid keeping two full copies in memory.
        if len(tag.contents) == 1 and parts:
            tag.clear()
        return element

    text = re.sub(
        r"^\s*<\?xml\s+.*?\?>",
        "",
        text,
        count=1,
        flags=re.IGNORECASE | re.DOTALL,
    )
    document = BeautifulSoup(repair_entities(text, MAX_INPUT_SIZE), "html.parser")
    roots = document.find_all("ofx", limit=2)
    if len(roots) != 1 or roots[0].parent is not document:
        raise StructureError("Expected a single OFX root element")
    return convert(roots[0], 1)


def validated_tree(source: OfxPreprocessedFile, *, writing: bool = False) -> ET.Element:
    start = source.text.find("<")
    if start < 0:
        raise StructureError("Missing OFX root")
    body = source.text[start:]
    version = source.headers["VERSION"]
    assert version
    if version.startswith("1") and "&nbsp;" in body:
        body = re.sub(
            r"<!\[CDATA\[.*?\]\]>|&nbsp;",
            lambda m: "&#160;" if m[0] == "&nbsp;" else m[0],
            body,
            flags=re.DOTALL,
        )
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise StructureError("Malformed OFX markup") from None
    if source.qfx or (version.startswith("1") and "<INTU." in body):
        filters = validate_qfx(
            root,
            version,
            qfx=source.qfx,
            writing=writing,
            diagnostics=source.diagnostics,
        )
    else:
        filters = validate(root, version, writing=writing)
    for parent, kept in filters:
        parent[:] = kept
    root.tag = "OFX"
    return root


def parse_tree(source: OfxPreprocessedFile) -> ET.Element:
    if source.strict:
        return _lowercase(validated_tree(source))
    text = source.text
    start = text.find("<")
    if start == -1:
        raise StructureError("Missing OFX root element")
    body = text[start:]
    # Only legacy statements use HTML character references and literal line endings.
    if not source.headers.is_xml and (
        "&#" in body or ("\r" in body and re.search(r"\r[^\S\r]*+[^\s<]", body))
    ):
        source.diagnostics.append(
            Diagnostic(action=Action.REPAIRED, code="RECOVERED_MARKUP")
        )
        return _legacy_tree(body)
    try:
        root = compatible_xml(body, source.diagnostics, MAX_INPUT_SIZE)
    except ET.ParseError:
        root = None
    if root is None:
        source.diagnostics.append(
            Diagnostic(action=Action.REPAIRED, code="RECOVERED_MARKUP")
        )
        return _legacy_tree(body)
    if root.tag == XML_ROOT:
        root.tag = "OFX"
    if any(node.tag.startswith("{") for node in root.iter()):
        source.diagnostics.append(
            Diagnostic(action=Action.REPAIRED, code="RECOVERED_MARKUP")
        )
        return _legacy_tree(body)
    return _lowercase(root)


def _lowercase(root: ET.Element) -> ET.Element:
    names: dict[str, str] = {}
    for node in root.iter():
        name = node.tag
        if name not in names:
            names[name] = name.lower()
        node.tag = names[name]
    return root
