from .diagnostics import Diagnostic
from .enums import Action, ErrorCategory, ErrorCode, FileFormat, OfxVersion, Severity


class OfxError(ValueError):
    """A statement processing error with a stable machine-readable code."""

    code: ErrorCode = ErrorCode.OFX_ERROR

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        diagnostics: tuple[Diagnostic, ...] = (),
        path: tuple[str, ...] = (),
        account_index: int | None = None,
        resource: str | None = None,
        format: FileFormat | None = None,
        version: OfxVersion | None = None,
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = ErrorCode(code)
        self.diagnostics = diagnostics or (
            Diagnostic(
                code=self.code,
                severity=Severity.ERROR,
                action=Action.REJECTED,
                message=message,
                tag=path[-1] if path else None,
                path=path,
                account_index=account_index,
                resource=resource,
                format=format,
                version=version,
                line=line,
                column=column,
            ),
        )

    @property
    def category(self) -> ErrorCategory:
        return self.code.category

    @property
    def hint(self) -> str:
        return self.code.hint

    def __str__(self) -> str:
        errors = [d for d in self.diagnostics if d.severity == Severity.ERROR]
        if not errors:
            return super().__str__()
        suffix = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
        return f"{errors[0]}{suffix}"


class ParseError(OfxError):
    code = ErrorCode.PARSE_ERROR


class EncodingError(ParseError):
    code = ErrorCode.INVALID_ENCODING


class StructureError(ParseError):
    code = ErrorCode.INVALID_STRUCTURE


class UnsupportedVersionError(ParseError):
    code = ErrorCode.UNSUPPORTED_VERSION


class ValidationError(ParseError):
    code = ErrorCode.VALIDATION_ERROR


class SerializationError(OfxError):
    code = ErrorCode.SERIALIZATION_ERROR


class ResourceLimitError(ParseError):
    code = ErrorCode.RESOURCE_LIMIT
