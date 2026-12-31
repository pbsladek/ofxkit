import os
from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import mkstemp
from typing import BinaryIO, TextIO

type Input = str | os.PathLike[str] | BinaryIO | TextIO


@contextmanager
def input_stream(source: Input) -> Iterator[BinaryIO | TextIO]:
    if isinstance(source, (str, os.PathLike)):
        with Path(source).open("rb") as stream:
            yield stream
    elif callable(getattr(source, "read", None)):
        yield source
    else:
        raise TypeError("load() requires a path or readable stream")


def read_stream(source: BinaryIO | TextIO, limit: int) -> bytes | str:
    try:
        position = source.tell()
        source.seek(0)
    except AttributeError, OSError:
        position = None
    try:
        data = source.read(limit + 1)
        remaining = limit + 1 - len(data)
        if (
            not data
            or remaining <= 0
            or not (part := source.read(min(remaining, 65536)))
        ):
            return data
        buffer = BytesIO(data) if isinstance(data, bytes) else StringIO(data)
        buffer.seek(0, os.SEEK_END)
        while part:
            if isinstance(buffer, BytesIO):
                if not isinstance(part, bytes):
                    raise TypeError("Expected a binary stream")
                remaining -= buffer.write(part)
            else:
                if not isinstance(part, str):
                    raise TypeError("Expected a text stream")
                remaining -= buffer.write(part)
            if remaining <= 0:
                break
            part = source.read(min(remaining, 65536))
        return buffer.getvalue()
    finally:
        if position is not None:
            source.seek(position)


def write_file(path: Path, data: bytes, *, overwrite: bool) -> None:
    if not isinstance(overwrite, bool):
        raise TypeError("overwrite must be a boolean")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Expected a regular output file")
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError("Cannot overwrite a read-only file")
    fd, temporary = mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        if overwrite:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
            Path(temporary).unlink()
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
