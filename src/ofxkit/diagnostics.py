from dataclasses import dataclass

from .enums import Action, Severity
from .exceptions import OfxError, ValidationError

_MESSAGES = {
    "DUPLICATE_FITID": "Repeated transaction ID in this account",
    "ZERO_DATE": "Zero date interpreted as missing",
    "NONSTANDARD_DATE": "Accepted nonstandard date",
    "MISSING_HEADER": "Incomplete document header",
    "NONSTANDARD_HEADER": "Accepted nonstandard document header",
    "RECOVERED_MARKUP": "Used fallback markup handling",
    "REPAIRED_END_TAG": "Supplied missing closing tag",
    "ENCODING_MISMATCH": "Recovered mismatched encoding",
    "LEADING_WHITESPACE": "Removed leading whitespace",
    "UNKNOWN_VENDOR_EXTENSION": "Preserved additional Intuit metadata",
    "MISSING_INSTITUTION_ID": "Missing QFX institution identifier",
}


@dataclass(slots=True, frozen=True, kw_only=True)
class Diagnostic:
    """A value-free diagnostic with zero-based source indices."""

    code: str
    message: str = ""
    severity: Severity = Severity.WARNING
    action: Action = Action.RETAINED
    tag: str | None = None
    account_index: int | None = None
    entry_index: int | None = None
    path: tuple[str, ...] = ()

    @classmethod
    def _rejected(
        cls,
        error: OfxError,
        *,
        path: tuple[str, ...] = (),
        account_index: int | None = None,
        entry_index: int | None = None,
    ) -> Diagnostic:
        return cls(
            code=error.code,
            message=str(error),
            severity=Severity.ERROR,
            action=Action.REJECTED,
            tag=path[-1] if path else None,
            path=path,
            account_index=account_index,
            entry_index=entry_index,
        )

    def __post_init__(self) -> None:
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
            raise ValidationError(
                errors[0].message, code=errors[0].code, diagnostics=self.diagnostics
            )

    @classmethod
    def _failure(cls, error: OfxError) -> ValidationResult:
        if isinstance(error, ValidationError) and error.diagnostics:
            return cls(diagnostics=error.diagnostics)
        return cls(diagnostics=(Diagnostic._rejected(error),))
