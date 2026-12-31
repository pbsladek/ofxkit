import re
from collections.abc import Mapping

from ._codec.encoding import statement_encoding
from ._codec.reader import OfxPreprocessedFile, validated_tree
from ._context import WriteOptions
from ._validation.rules import SGML_KEYS, XML_KEYS, check_headers
from .enums import OfxVersion
from .models import Headers


def document_header(source: Mapping[str, str | None], strict: bool) -> tuple[str, bool]:
    headers = {k: None if v == "NONE" else v for k, v in source.items()}
    xml = headers.get("OFXHEADER") == "200" or (
        headers.get("VERSION") or ""
    ).startswith("2")
    if not headers:
        headers = Headers.for_version(OfxVersion.V102)
    if strict:
        check_headers(headers, xml)
    if xml:
        if set(headers) - set(XML_KEYS):
            raise ValueError("Unexpected XML header field")
        headers = {
            **Headers.for_version(OfxVersion.V230),
            **headers,
        }
    elif strict:
        headers = {k: headers[k] for k in SGML_KEYS}
    lines = []
    statement_encoding(headers)
    for key, value in headers.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_.-]*", key):
            raise ValueError("Invalid OFX header name")
        if value is not None and (
            not value.isprintable() or "<" in value or ">" in value or ":" in value
        ):
            raise ValueError("Invalid OFX header value")
        text = value if value is not None else "NONE"
        if xml and not re.fullmatch(r"[A-Za-z0-9_.-]+", text):
            raise ValueError("Invalid XML header value")
        lines.append(f'{key}="{text}"' if xml else f"{key}:{text}")
    if xml:
        return '<?xml version="1.0" encoding="UTF-8"?>\r\n<?OFX ' + " ".join(
            lines
        ) + "?>", True
    return "\r\n".join(lines) + "\r\n", False


def checked_output(text: str, config: WriteOptions) -> str:
    if config.strict:
        source = OfxPreprocessedFile(text, strict=True, qfx=config.qfx)
        validated_tree(source, writing=True)
    return text
