import codecs
import re
from collections.abc import Mapping
from io import StringIO
from typing import BinaryIO, TextIO

from bs4 import BeautifulSoup

from ..exceptions import ParseError

_HEADER = re.compile(
    r"(?i)(OFXHEADER|DATA|VERSION|SECURITY|ENCODING|CHARSET|COMPRESSION|OLDFILEUID|NEWFILEUID)\s*:"
)
_XML_ENCODING = re.compile(
    r"""(?i)^\s*<\?xml\s+[^>]*?encoding\s*=\s*["']([^"']+)["']"""
)
_TOKEN = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|<(/?)([\w.:-]+)\s*(/?)>",
    re.DOTALL,
)


def _headers(prefix: str) -> dict[str, str | None]:
    headers = {}
    for line in prefix.splitlines():
        line = line.strip()
        if line.count(":") > 1 and _HEADER.match(line):
            line = _HEADER.sub(r"\n\1:", line)
        for field in line.splitlines():
            key, separator, value = field.partition(":")
            if separator:
                value = value.strip()
                headers[key.strip().upper()] = (
                    None if value.upper() == "NONE" else value
                )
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
            return "cp" + charset
        if charset.startswith("8859-"):
            return "iso-" + charset
        return charset
    if encoding == "UNICODE":
        return "utf-8"
    return encoding


def _decode(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        prefix = data.partition(b"<")[0].decode("ascii", errors="replace")
        xml = _XML_ENCODING.match(data[:1024].decode("ascii", errors="replace"))
        encoding = xml[1] if xml else statement_encoding(_headers(prefix))
    try:
        return data.decode(encoding)
    except (LookupError, UnicodeError, ValueError) as error:
        raise ParseError(f"Cannot decode OFX using encoding {encoding!r}") from error


class OfxFile:
    def __init__(self, fh: BinaryIO | TextIO) -> None:
        position = fh.tell()
        fh.seek(0)
        try:
            data = fh.read()
        finally:
            fh.seek(position)
        text = _decode(data) if isinstance(data, bytes) else data.removeprefix("\ufeff")
        self.headers = _headers(text.partition("<")[0])
        self.fh = StringIO(text)


class OfxPreprocessedFile(OfxFile):
    def __init__(self, fh: BinaryIO | TextIO) -> None:
        super().__init__(fh)
        text = self.fh.read()
        closing = {m[2].upper() for m in _TOKEN.finditer(text) if m[1]}
        result = StringIO()
        start = 0
        pending = None
        for match in _TOKEN.finditer(text):
            end_tag, name, self_closing = match.groups()
            if not name:
                continue
            if pending:
                result.write(text[start : match.start()])
                result.write(f"</{pending}>")
                start = match.start()
                pending = None
            if not end_tag and not self_closing and name.upper() not in closing:
                pending = name
        result.write(text[start:])
        result.seek(0)
        self.fh = result


def soup_maker(source: str | TextIO) -> BeautifulSoup:
    if not isinstance(source, str):
        source = source.read()
    source = re.sub(
        r"^\s*<\?xml\s+.*?\?>", "", source, count=1, flags=re.IGNORECASE | re.DOTALL
    )
    return BeautifulSoup(source, "html.parser")
