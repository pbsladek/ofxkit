from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .diagnostics import Diagnostic


class OfxError(ValueError):
    """A statement processing error with a stable machine-readable code."""

    code = "OFX_ERROR"

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code


class ParseError(OfxError):
    code = "PARSE_ERROR"


class EncodingError(ParseError):
    code = "INVALID_ENCODING"


class StructureError(ParseError):
    code = "INVALID_STRUCTURE"


class UnsupportedVersionError(ParseError):
    code = "UNSUPPORTED_VERSION"


class ValidationError(ParseError):
    code = "VALIDATION_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        diagnostics: tuple[Diagnostic, ...] = (),
    ) -> None:
        super().__init__(message, code=code)
        self.diagnostics = diagnostics


class SerializationError(OfxError):
    code = "SERIALIZATION_ERROR"


class ResourceLimitError(ParseError):
    code = "RESOURCE_LIMIT"
