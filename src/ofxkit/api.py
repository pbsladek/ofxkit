from io import TextIOBase
from os import PathLike
from pathlib import Path
from typing import BinaryIO, TextIO

from ._output import write_file
from .models import Profile, Report
from .models.profile import resolve_profile
from .parser import parse
from .parser.reader import statement_encoding
from .parser.values import Options
from .writer import serialize


def load(
    source: str | PathLike[str] | BinaryIO | TextIO,
    *,
    profile: Profile | None = None,
    strict: bool | None = None,
    fail_fast: bool = True,
    custom_date_format: str | None = None,
) -> Report:
    """Read a path or seekable stream. Caller-owned streams retain their position."""
    options = Options(
        profile=resolve_profile(profile, strict),
        fail_fast=fail_fast,
        custom_date_format=custom_date_format,
    )
    if isinstance(source, (str, PathLike)):
        with Path(source).open("rb") as stream:
            return parse(stream, options)
    if not all(hasattr(source, name) for name in ("read", "tell", "seek")):
        raise TypeError("load() requires a path or seekable stream")
    return parse(source, options)


def loads(
    data: str | bytes,
    *,
    profile: Profile | None = None,
    strict: bool | None = None,
    fail_fast: bool = True,
    custom_date_format: str | None = None,
) -> Report:
    """Parse an in-memory OFX or QFX statement."""
    return parse(
        data,
        Options(
            profile=resolve_profile(profile, strict),
            fail_fast=fail_fast,
            custom_date_format=custom_date_format,
        ),
    )


def dumps(
    report: Report,
    *,
    profile: Profile | None = None,
    strict: bool | None = None,
    tabs: int = 0,
) -> str:
    """Serialize bank, credit card and investment statements as OFX SGML or XML."""
    return serialize(report, tabs, profile=resolve_profile(profile, strict))


def dump(
    report: Report,
    destination: str | PathLike[str] | BinaryIO | TextIOBase,
    *,
    profile: Profile | None = None,
    strict: bool | None = None,
    tabs: int = 0,
) -> None:
    """Write to a path or stream. Paths and binary streams use the OFX encoding."""
    text = dumps(report, profile=profile, strict=strict, tabs=tabs)
    if isinstance(destination, TextIOBase):
        if destination.write(text) != len(text):
            raise OSError("Incomplete OFX text write")
        return
    data = text.encode(statement_encoding(report.headers))
    if isinstance(destination, (str, PathLike)):
        write_file(Path(destination), data)
    elif destination.write(data) != len(data):
        raise OSError("Incomplete OFX binary write")
