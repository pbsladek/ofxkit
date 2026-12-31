import os
import re
from collections.abc import Mapping
from pathlib import Path
from tempfile import mkstemp

from .models import Profile
from .parser.reader import OfxPreprocessedFile, statement_encoding, validated_tree
from .parser.standard import SGML_KEYS, XML_KEYS, check_headers


def document_header(source: Mapping[str, str | None], strict: bool) -> tuple[str, bool]:
    headers = {k: None if v == "NONE" else v for k, v in source.items()}
    xml = headers.get("OFXHEADER") == "200" or (
        headers.get("VERSION") or ""
    ).startswith("2")
    if not headers:
        headers = dict.fromkeys(SGML_KEYS)
        headers.update(OFXHEADER="100", DATA="OFXSGML", VERSION="102", ENCODING="UTF-8")
    if strict:
        check_headers(headers, xml)
    if xml:
        if set(headers) - set(XML_KEYS):
            raise ValueError("Unexpected XML header field")
        headers = {
            "OFXHEADER": "200",
            "VERSION": "230",
            "SECURITY": None,
            "OLDFILEUID": None,
            "NEWFILEUID": None,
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


def checked_output(text: str, profile: Profile) -> str:
    if profile != "compatibility":
        source = OfxPreprocessedFile(text, strict=True, qfx=profile == "qfx")
        validated_tree(source, writing=True)
    return text


def write_file(path: Path, data: bytes) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Expected a regular output file")
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError("Cannot overwrite a read-only file")
    fd, temporary = mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
