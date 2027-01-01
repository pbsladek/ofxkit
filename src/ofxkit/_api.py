from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOBase
from os import PathLike
from pathlib import Path
from typing import BinaryIO

from ._codec.encoding import encode
from ._context import ReadOptions, WriteOptions
from ._io import Input, input_stream, write_file
from ._parser.document import parse
from ._writer.document import serialize
from .diagnostics import ValidationResult
from .enums import ErrorCode, FileFormat, Format, Mode, ParseMode, WriteMode
from .exceptions import OfxError, SerializationError
from .models import Report


def load(
    source: Input,
    *,
    format: Format = "ofx",
    mode: Mode = "strict",
    date_format: str | None = None,
) -> Report:
    """Read a path or stream. Seekable streams retain their original position."""
    config = ReadOptions(
        format=FileFormat(format), mode=ParseMode(mode), date_format=date_format
    )
    with input_stream(source) as stream:
        return parse(stream, config)


def loads(
    data: str | bytes,
    *,
    format: Format = "ofx",
    mode: Mode = "strict",
    date_format: str | None = None,
) -> Report:
    """Parse an in-memory statement without interpreting strings as paths."""
    if not isinstance(data, (bytes, str)):
        raise TypeError("loads() requires text or bytes")
    return parse(
        data,
        ReadOptions(
            format=FileFormat(format), mode=ParseMode(mode), date_format=date_format
        ),
    )


def validate_data(data: str | bytes, *, format: Format = "ofx") -> ValidationResult:
    """Validate in-memory text or bytes using strict import rules."""
    try:
        report = loads(data, format=format)
    except OfxError as error:
        return ValidationResult._failure(error)
    return ValidationResult(diagnostics=report.diagnostics)


def validate(
    source: Input | bytes | Report, *, format: Format | None = None
) -> ValidationResult:
    """Validate a path, stream, byte buffer or report under strict rules."""
    try:
        if isinstance(source, Report):
            dump_bytes(source, format=format)
            return ValidationResult()
        selected: Format = "ofx" if format is None else format
        if isinstance(source, bytes):
            return validate_data(source, format=selected)
        report = load(source, format=selected)
    except OfxError as error:
        return ValidationResult._failure(error)
    return ValidationResult(diagnostics=report.diagnostics)


def dumps(
    report: Report,
    *,
    format: Format | None = None,
    mode: WriteMode = "strict",
    tabs: int = 0,
    allow_data_loss: bool = False,
) -> str:
    """Serialize to text. Explicitly acknowledge any discarded entries."""
    with _serialized(report, format, mode, tabs, allow_data_loss) as text:
        return text


@contextmanager
def _serialized(
    report: Report,
    format: Format | None,
    mode: WriteMode,
    tabs: int,
    allow_data_loss: bool,
) -> Iterator[str]:
    if not isinstance(allow_data_loss, bool):
        raise TypeError("allow_data_loss must be a boolean")
    config = WriteOptions(
        format=report.source.format if format is None else FileFormat(format),
        mode=ParseMode(mode),
    )
    with config.operation("serialize", version=report.headers.version):
        if not allow_data_loss and not report.is_complete:
            raise SerializationError(
                "Import discarded entries. Review diagnostics before allowing data loss",
                code=ErrorCode.INCOMPLETE_REPORT,
            )
        try:
            text = serialize(report, tabs, config=config)
        except OfxError:
            raise
        except (ValueError, TypeError) as error:
            raise SerializationError(str(error)) from None
        yield text


def dump_bytes(
    report: Report,
    *,
    format: Format | None = None,
    mode: WriteMode = "strict",
    tabs: int = 0,
    allow_data_loss: bool = False,
) -> bytes:
    """Serialize using the encoding specified by the statement headers."""
    with _serialized(report, format, mode, tabs, allow_data_loss) as text:
        return encode(text, report.headers)


def dump(
    report: Report,
    destination: str | PathLike[str] | BinaryIO,
    *,
    format: Format | None = None,
    mode: WriteMode = "strict",
    tabs: int = 0,
    allow_data_loss: bool = False,
    overwrite: bool = False,
) -> None:
    """Write a file or binary stream. Path replacement requires overwrite=True."""
    if isinstance(destination, TextIOBase):
        raise TypeError("dump() requires a path or binary stream. Use dumps() for text")
    data = dump_bytes(
        report, format=format, mode=mode, tabs=tabs, allow_data_loss=allow_data_loss
    )
    if isinstance(destination, (str, PathLike)):
        write_file(Path(destination), data, overwrite=overwrite)
    elif destination.write(data) != len(data):
        raise OSError("Incomplete OFX binary write")
