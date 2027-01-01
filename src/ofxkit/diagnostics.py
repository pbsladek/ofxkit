from dataclasses import dataclass
from typing import TYPE_CHECKING

from .enums import Action, ErrorCategory, ErrorCode, FileFormat, OfxVersion, Severity

if TYPE_CHECKING:
    from .exceptions import OfxError

_MESSAGES = {
    ErrorCode.DUPLICATE_FITID: "Repeated transaction ID in this account",
    ErrorCode.ZERO_DATE: "Zero date interpreted as missing",
    ErrorCode.NONSTANDARD_DATE: "Accepted nonstandard date",
    ErrorCode.MISSING_HEADER: "Incomplete document header",
    ErrorCode.NONSTANDARD_HEADER: "Accepted nonstandard document header",
    ErrorCode.RECOVERED_MARKUP: "Used fallback markup handling",
    ErrorCode.REPAIRED_END_TAG: "Supplied missing closing tag",
    ErrorCode.ENCODING_MISMATCH: "Recovered mismatched encoding",
    ErrorCode.LEADING_WHITESPACE: "Removed leading whitespace",
    ErrorCode.UNKNOWN_VENDOR_EXTENSION: "Preserved additional Intuit metadata",
    ErrorCode.MISSING_INSTITUTION_ID: "Missing QFX institution identifier",
}


@dataclass(slots=True, frozen=True, kw_only=True)
class Diagnostic:
    """A value-free issue with zero-based indices and one-based text coordinates."""

    code: ErrorCode
    message: str = ""
    severity: Severity = Severity.WARNING
    action: Action = Action.RETAINED
    tag: str | None = None
    account_index: int | None = None
    entry_index: int | None = None
    path: tuple[str, ...] = ()
    line: int | None = None
    column: int | None = None
    format: FileFormat | None = None
    version: OfxVersion | None = None
    resource: str | None = None

    @property
    def category(self) -> ErrorCategory:
        return self.code.category

    @property
    def hint(self) -> str:
        return self.code.hint

    def __str__(self) -> str:
        location = []
        if self.path:
            location.append("/".join(self.path))
        if self.account_index is not None:
            location.append(f"account {self.account_index}")
        if self.entry_index is not None:
            location.append(f"entry {self.entry_index}")
        if self.line is not None:
            location.append(f"line {self.line}")
        if self.column is not None:
            location.append(f"column {self.column}")
        suffix = f" ({', '.join(location)})" if location else ""
        return f"[{self.code}] {self.message}{suffix}"

    def __post_init__(self) -> None:
        if not isinstance(self.code, ErrorCode):
            object.__setattr__(self, "code", ErrorCode(self.code))
        if not self.message:
            object.__setattr__(
                self, "message", _MESSAGES.get(self.code, "Statement processing issue")
            )


@dataclass(slots=True, frozen=True, kw_only=True)
class ValidationResult:
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def valid(self) -> bool:
        return not any(d.severity == Severity.ERROR for d in self.diagnostics)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.ERROR)

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.WARNING)

    def raise_for_errors(self) -> None:
        if errors := self.errors:
            from .exceptions import ValidationError

            raise ValidationError(
                errors[0].message, code=errors[0].code, diagnostics=self.diagnostics
            )

    @classmethod
    def _failure(cls, error: OfxError) -> ValidationResult:
        return cls(diagnostics=error.diagnostics)
