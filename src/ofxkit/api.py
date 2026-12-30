from io import BytesIO, StringIO, TextIOBase
from os import PathLike
from pathlib import Path
from typing import BinaryIO, TextIO

from .models import Report
from .parser import parse
from .parser.reader import statement_encoding
from .parser.values import Options
from .writer import serialize


def load(
    source: str | PathLike[str] | BinaryIO | TextIO,
    *,
    fail_fast: bool = True,
    custom_date_format: str | None = None,
) -> Report:
    """Read a path or seekable stream. Caller-owned streams retain their position."""
    options = Options(fail_fast=fail_fast, custom_date_format=custom_date_format)
    if isinstance(source, (str, PathLike)):
        with Path(source).open("rb") as stream:
            return parse(stream, options)
    if not all(hasattr(source, name) for name in ("read", "tell", "seek")):
        raise TypeError("load() requires a path or seekable stream")
    return parse(source, options)


def loads(
    data: str | bytes, *, fail_fast: bool = True, custom_date_format: str | None = None
) -> Report:
    """Parse an in-memory OFX or QFX statement."""
    stream = StringIO(data) if isinstance(data, str) else BytesIO(data)
    return load(stream, fail_fast=fail_fast, custom_date_format=custom_date_format)


def dumps(report: Report, *, tabs: int = 0) -> str:
    """Serialize modeled bank and credit card fields as OFX 1.x SGML text."""
    return serialize(report, tabs)


def dump(
    report: Report,
    destination: str | PathLike[str] | BinaryIO | TextIOBase,
    *,
    tabs: int = 0,
) -> None:
    """Write to a path or stream. Paths and binary streams use the OFX encoding."""
    text = dumps(report, tabs=tabs)
    if isinstance(destination, TextIOBase):
        destination.write(text)
        return
    data = text.encode(statement_encoding(report.headers))
    if isinstance(destination, (str, PathLike)):
        Path(destination).write_bytes(data)
    else:
        destination.write(data)
