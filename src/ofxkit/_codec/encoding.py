import codecs
import re
from collections.abc import Mapping
from encodings.aliases import aliases

from .._validation.rules import duplicate_header, read_headers
from ..diagnostics import Diagnostic
from ..enums import Action, ErrorCode
from ..exceptions import (
    EncodingError,
    ResourceLimitError,
    SerializationError,
)

MAX_HEADER_SIZE = 64 * 1024
_CHARSET = re.compile(
    r"ascii|utf_?8(?:_sig)?|utf_?(?:16|32)(?:_?[bl]e)?|"
    r"cp(?:[0-9]{3,4}|65001)|iso_?8859_[0-9]{1,2}|latin_?1|"
    r"shift_jis|euc_jp|euc_kr|big5|gb2312|gbk|gb18030|koi8_[ru]|mac_roman"
)


def charset_codec(name: str) -> str:
    normalized = name.lower().replace("-", "_")
    encoding = aliases.get(normalized, normalized)
    if not _CHARSET.fullmatch(encoding):
        raise EncodingError("Unsupported OFX encoding")
    try:
        return codecs.lookup(encoding).name
    except LookupError:
        raise EncodingError("Unsupported OFX encoding") from None


_HEADER = re.compile(
    r"(?i)(OFXHEADER|DATA|VERSION|SECURITY|ENCODING|CHARSET|COMPRESSION|OLDFILEUID|NEWFILEUID)\s*:"
)
XML_ENCODING = re.compile(r"""(?i)^\s*<\?xml\s+[^>]*?encoding\s*=\s*["']([^"']+)["']""")


def legacy_headers(prefix: str) -> dict[str, str | None]:
    if len(prefix) > MAX_HEADER_SIZE:
        raise ResourceLimitError(
            "OFX header size limit exceeded", resource="header_size"
        )
    headers = {}
    for number, line in enumerate(prefix.splitlines(), 1):
        line = line.strip()
        if line.count(":") > 1 and _HEADER.match(line):
            line = _HEADER.sub(r"\n\1:", line)
        for field in line.splitlines():
            key, separator, value = field.partition(":")
            if separator:
                value = value.strip()
                key = key.strip().upper()
                if key in headers:
                    raise duplicate_header(key, number)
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
            return charset_codec("cp" + charset)
        if charset.startswith("8859-"):
            return charset_codec("iso-" + charset)
        return charset_codec(charset)
    if encoding == "UNICODE":
        return "utf-8"
    return charset_codec(encoding)


def decode(data: bytes, strict: bool, diagnostics: list[Diagnostic]) -> tuple[str, str]:
    legacy_fallback = False
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        start = data.find(b"<", 0, MAX_HEADER_SIZE + 1)
        prefix = data[: start if start >= 0 else MAX_HEADER_SIZE + 1].decode(
            "ascii", errors="replace"
        )
        xml = XML_ENCODING.match(data[:1024].decode("ascii", errors="replace"))
        headers = legacy_headers(prefix)
        try:
            encoding = charset_codec(xml[1]) if xml else statement_encoding(headers)
        except EncodingError:
            if strict and prefix.startswith("OFXHEADER:"):
                read_headers(prefix, True)
            raise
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
            diagnostics.append(
                Diagnostic(action=Action.REPAIRED, code=ErrorCode.ENCODING_MISMATCH)
            )
            return utf8, "utf-8"
    try:
        return data.decode(encoding), encoding
    except UnicodeError:
        if legacy_fallback:
            try:
                recovered = data.decode("cp1252")
            except UnicodeDecodeError:
                pass
            else:
                diagnostics.append(
                    Diagnostic(action=Action.REPAIRED, code=ErrorCode.ENCODING_MISMATCH)
                )
                return recovered, "cp1252"
        raise EncodingError("Cannot decode OFX using declared encoding") from None


def encode(text: str, headers: Mapping[str, str | None]) -> bytes:
    try:
        return text.encode(statement_encoding(headers))
    except UnicodeEncodeError:
        raise SerializationError(
            "Cannot encode statement using declared encoding",
            code=ErrorCode.INVALID_ENCODING,
        ) from None
