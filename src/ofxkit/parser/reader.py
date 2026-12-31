import codecs
import re
from collections.abc import Mapping
from encodings.aliases import aliases
from html import escape
from html.entities import html5
from io import StringIO
from typing import BinaryIO, TextIO
from xml.etree import ElementTree as ET

from ..exceptions import ParseError
from ..models import Issue
from .qfx import validate_qfx
from .standard import SGML_KEYS, XML_KEYS, XML_ROOT, is_leaf, read_headers, validate

MAX_INPUT_SIZE = 16 * 1024 * 1024
MAX_ELEMENTS = 200_000
MAX_DEPTH = 64
_MAX_HEADER_SIZE = 64 * 1024
_INVALID_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_CHARSET = re.compile(
    r"ascii|utf_?8(?:_sig)?|utf_?(?:16|32)(?:_?[bl]e)?|"
    r"cp(?:[0-9]{3,4}|65001)|iso_?8859_[0-9]{1,2}|latin_?1|"
    r"shift_jis|euc_jp|euc_kr|big5|gb2312|gbk|gb18030|koi8_[ru]|mac_roman"
)


def check_text(text: str) -> None:
    if _INVALID_TEXT.search(text):
        raise ParseError("Invalid character in OFX text")


def _charset(name: str) -> str:
    normalized = name.lower().replace("-", "_")
    encoding = aliases.get(normalized, normalized)
    if not _CHARSET.fullmatch(encoding):
        raise ParseError("Unsupported OFX encoding")
    try:
        return codecs.lookup(encoding).name
    except LookupError:
        raise ParseError("Unsupported OFX encoding") from None


_HEADER = re.compile(
    r"(?i)(OFXHEADER|DATA|VERSION|SECURITY|ENCODING|CHARSET|COMPRESSION|OLDFILEUID|NEWFILEUID)\s*:"
)
_XML_ENCODING = re.compile(
    r"""(?i)^\s*<\?xml\s+[^>]*?encoding\s*=\s*["']([^"']+)["']"""
)
_TOKEN = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|<!|<\?|"
    r"<(/?)([\w.:-]++)([^<>]*+)>",
    re.DOTALL,
)


def _headers(prefix: str) -> dict[str, str | None]:
    if len(prefix) > _MAX_HEADER_SIZE:
        raise ParseError("OFX header size limit exceeded")
    headers = {}
    for line in prefix.splitlines():
        line = line.strip()
        if line.count(":") > 1 and _HEADER.match(line):
            line = _HEADER.sub(r"\n\1:", line)
        for field in line.splitlines():
            key, separator, value = field.partition(":")
            if separator:
                value = value.strip()
                key = key.strip().upper()
                if key in headers:
                    raise ParseError("Malformed or duplicate OFX header")
                headers[key] = None if value.upper() == "NONE" else value
    return headers


def statement_encoding(headers: Mapping[str, str | None]) -> str:
    encoding = (headers.get("ENCODING") or "").upper()
    charset = (headers.get("CHARSET") or "").upper()
    if charset == "NONE":
        charset = ""
    if encoding == "NONE":
        encoding = ""
    if encoding in ("USASCII", "US-ASCII", "ASCII", ""):
        if not charset:
            return "cp1252" if encoding else "utf-8"
        if charset.isdecimal():
            return _charset("cp" + charset)
        if charset.startswith("8859-"):
            return _charset("iso-" + charset)
        return _charset(charset)
    if encoding == "UNICODE":
        return "utf-8"
    return _charset(encoding)


def _decode(data: bytes, strict: bool, diagnostics: list[Issue]) -> str:
    legacy_fallback = False
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        start = data.find(b"<", 0, _MAX_HEADER_SIZE + 1)
        prefix = data[: start if start >= 0 else _MAX_HEADER_SIZE + 1].decode(
            "ascii", errors="replace"
        )
        xml = _XML_ENCODING.match(data[:1024].decode("ascii", errors="replace"))
        headers = _headers(prefix)
        encoding = _charset(xml[1]) if xml else statement_encoding(headers)
        legacy_fallback = (
            not strict
            and not xml
            and headers.get("OFXHEADER") == "100"
            and not headers.get("ENCODING")
            and not headers.get("CHARSET")
        )
    if (
        not strict
        and encoding in ("cp1252", "iso8859-1", "ascii")
        and not data.isascii()
    ):
        try:
            utf8 = data.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            diagnostics.append(Issue(code="ENCODING_MISMATCH"))
            return utf8
    try:
        return data.decode(encoding)
    except UnicodeError:
        if legacy_fallback:
            try:
                recovered = data.decode("cp1252")
            except UnicodeDecodeError:
                pass
            else:
                diagnostics.append(Issue(code="ENCODING_MISMATCH"))
                return recovered
        raise ParseError("Cannot decode OFX using declared encoding") from None


type Source = bytes | str | BinaryIO | TextIO


class OfxFile:
    def __init__(
        self,
        source: Source,
        *,
        strict: bool = False,
        qfx: bool = False,
        diagnostics: list[Issue] | None = None,
    ) -> None:
        self.qfx = qfx
        self.diagnostics = diagnostics if diagnostics is not None else []
        if isinstance(source, (bytes, str)):
            data = source
        else:
            position = source.tell()
            source.seek(0)
            try:
                data = source.read(MAX_INPUT_SIZE + 1)
            finally:
                source.seek(position)
        if len(data) > MAX_INPUT_SIZE:
            raise ParseError("OFX input size limit exceeded")
        text = (
            _decode(data, strict, self.diagnostics)
            if isinstance(data, bytes)
            else data.removeprefix("\ufeff")
        )
        check_text(text)
        start = text.find("<")
        self.strict = strict
        prefix = text[:start] if start >= 0 else text
        if len(prefix) > _MAX_HEADER_SIZE:
            raise ParseError("OFX header size limit exceeded")
        if not strict and not prefix.strip() and start > 0:
            text = text[start:]
            prefix = ""
            self.diagnostics.append(Issue(code="LEADING_WHITESPACE"))
        header = read_headers(prefix or text[:_MAX_HEADER_SIZE], strict)
        self.headers = header if header is not None else _headers(prefix)
        if not strict:
            required = XML_KEYS if header is not None else SGML_KEYS
            if not set(required).issubset(self.headers):
                self.diagnostics.append(Issue(code="MISSING_HEADER"))
            else:
                try:
                    read_headers(prefix or text[:_MAX_HEADER_SIZE], True)
                except ParseError:
                    self.diagnostics.append(Issue(code="NONSTANDARD_HEADER"))
            if header is None and any(
                d.code == "ENCODING_MISMATCH" for d in self.diagnostics
            ):
                self.headers.update(ENCODING="UTF-8", CHARSET=None)
        if strict and isinstance(data, bytes) and self.headers["OFXHEADER"] == "200":
            declaration = _XML_ENCODING.match(text[:_MAX_HEADER_SIZE])
            if declaration:
                declared = _charset(declaration[1])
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
                            raise ParseError(
                                "XML encoding does not match byte order mark"
                            )
                        break
        statement_encoding(self.headers)
        if declaration := _XML_ENCODING.match(text[:1024]):
            _charset(declaration[1])
        self.text = text


def _closing_tags(text: str, header: str | None) -> set[str] | None:
    """Validate tokens and return the closing tags only if SGML repair is needed."""
    stack: list[str] | None = []
    closing: set[str] = set()
    count = 0
    declared = False
    for token in _TOKEN.finditer(text):
        if not token[2]:
            if header == "100" and token[0].startswith("<?"):
                raise ParseError("Unexpected processing instruction in SGML")
            if header and token[0].startswith("<?OFX") and token[0][5:6].isspace():
                if declared or count:
                    raise ParseError("Duplicate or misplaced OFX declaration")
                declared = True
            if token[0] in ("<!", "<?"):
                raise ParseError("Unsupported or unterminated OFX declaration")
            continue
        name = token[2].upper()
        if header and token[2] != name and not token[2].endswith(":OFX"):
            raise ParseError("Expected uppercase OFX tags")
        if token[1]:
            closing.add(name)
            if stack is not None and (not stack or stack.pop() != name):
                stack = None
        else:
            count += 1
            if count > MAX_ELEMENTS:
                raise ParseError("Too many OFX elements")
            if stack is not None:
                if len(stack) >= MAX_DEPTH:
                    # SGML leaves can look nested until their closing tags are inferred.
                    stack = None
                elif not token[3].endswith("/"):
                    stack.append(name)
    return None if stack == [] else closing


class OfxPreprocessedFile(OfxFile):
    def __init__(
        self,
        source: Source,
        *,
        strict: bool = False,
        qfx: bool = False,
        diagnostics: list[Issue] | None = None,
    ) -> None:
        super().__init__(source, strict=strict, qfx=qfx, diagnostics=diagnostics)
        text = self.text
        closing = _closing_tags(text, self.headers["OFXHEADER"] if strict else None)
        if closing is None:
            return
        if strict and self.headers["OFXHEADER"] == "200":
            raise ParseError("Unbalanced OFX XML tags")
        stack: list[str] = []
        result = StringIO()
        start = 0
        pending = None
        for match in _TOKEN.finditer(text):
            end_tag, name, suffix = match.groups()
            if not name:
                continue
            key = name.upper()
            self_closing = suffix.endswith("/")
            leaf = is_leaf(key) or key in ("INTU.BID", "INTU.USERID")
            if pending and end_tag and name == pending:
                pending = None
            if end_tag:
                if stack and stack[-1] == key:
                    stack.pop()
            elif len(stack) >= MAX_DEPTH:
                raise ParseError("OFX nesting depth limit exceeded")
            elif not self_closing and not leaf and (key in closing or suffix.strip()):
                stack.append(key)
            if suffix.strip() not in ("", "/"):
                continue
            if pending:
                result.write(text[start : match.start()])
                result.write(f"</{pending}>")
                start = match.start()
                pending = None
            if not end_tag and not self_closing and (leaf or key not in closing):
                pending = name
        result.write(text[start:])
        self.text = result.getvalue()
        if (
            not strict
            and self.text != text
            and (self.headers.get("OFXHEADER") == "200" or text.startswith("<?xml"))
        ):
            self.diagnostics.append(Issue(code="REPAIRED_END_TAG"))


_ENTITY = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|&(?!#)([A-Za-z][A-Za-z0-9]{0,31};)?",
    re.DOTALL,
)


def _repair_entities(body: str) -> str:
    result = StringIO()
    start = 0
    for match in _ENTITY.finditer(body):
        if match[0][0] != "&":
            continue
        result.write(body[start : match.start()])
        name = match[1] or ""
        result.write(escape(html5.get(name, match[0]), quote=False))
        start = match.end()
        if result.tell() + len(body) - start > MAX_INPUT_SIZE:
            raise ParseError("OFX recovery size limit exceeded")
    result.write(body[start:])
    return result.getvalue()


def compatible_xml(body: str, diagnostics: list[Issue]) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        if "&" not in body:
            raise
    root = ET.fromstring(_repair_entities(body))
    diagnostics.append(Issue(code="RECOVERED_MARKUP"))
    return root


def _legacy_tree(text: str) -> ET.Element:
    from bs4 import BeautifulSoup
    from bs4.element import CData, NavigableString, Tag

    def convert(tag: Tag, depth: int) -> ET.Element:
        if depth > MAX_DEPTH:
            raise ParseError("OFX nesting depth limit exceeded")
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
    document = BeautifulSoup(_repair_entities(text), "html.parser")
    roots = document.find_all("ofx", limit=2)
    if len(roots) != 1 or roots[0].parent is not document:
        raise ParseError("Expected a single OFX root element")
    return convert(roots[0], 1)


def validated_tree(source: OfxPreprocessedFile, *, writing: bool = False) -> ET.Element:
    start = source.text.find("<")
    if start < 0:
        raise ParseError("Missing OFX root")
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
        raise ParseError("Malformed OFX markup") from None
    if source.qfx or (version.startswith("1") and "<INTU." in body):
        validate_qfx(
            root,
            version,
            qfx=source.qfx,
            writing=writing,
            diagnostics=source.diagnostics,
        )
    else:
        validate(root, version, writing=writing)
    return root


def parse_tree(source: OfxPreprocessedFile) -> ET.Element:
    if source.strict:
        return _lowercase(validated_tree(source))
    text = source.text
    start = text.find("<")
    if start == -1:
        raise ParseError("Missing OFX root element")
    body = text[start:]
    # XML changes embedded carriage returns and some legacy character references.
    if "&#" in body or ("\r" in body and re.search(r"\r[^\S\r]*+[^\s<]", body)):
        source.diagnostics.append(Issue(code="RECOVERED_MARKUP"))
        return _legacy_tree(body)
    try:
        root = compatible_xml(body, source.diagnostics)
    except ET.ParseError:
        root = None
    if root is None:
        source.diagnostics.append(Issue(code="RECOVERED_MARKUP"))
        return _legacy_tree(body)
    if root.tag == XML_ROOT:
        root.tag = "OFX"
    if any(node.tag.startswith("{") for node in root.iter()):
        source.diagnostics.append(Issue(code="RECOVERED_MARKUP"))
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
