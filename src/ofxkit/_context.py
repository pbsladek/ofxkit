import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from .diagnostics import Diagnostic
from .enums import Action, ErrorCode, FileFormat, OfxVersion, ParseMode, Severity
from .exceptions import OfxError, ParseError

_log = logging.getLogger("ofxkit")


@dataclass(frozen=True, slots=True, kw_only=True)
class _Options:
    format: FileFormat = FileFormat.OFX
    mode: ParseMode = ParseMode.STRICT

    @property
    def strict(self) -> bool:
        return self.mode == ParseMode.STRICT

    @property
    def qfx(self) -> bool:
        return self.format == FileFormat.QFX

    @contextmanager
    def operation(
        self,
        name: str,
        diagnostics: Sequence[Diagnostic] = (),
        *,
        version: OfxVersion | None = None,
    ) -> Iterator[Operation]:
        operation = Operation(self.format, version)
        try:
            yield operation
        except OfxError as error:
            error.diagnostics = operation.bind((*error.diagnostics, *diagnostics))
            operation.log(name, self.mode, error.diagnostics, failed=True)
            raise
        operation.log(name, self.mode, diagnostics, failed=False)


@dataclass(slots=True)
class Operation:
    format: FileFormat
    version: OfxVersion | None

    def bind(self, issues: Sequence[Diagnostic]) -> tuple[Diagnostic, ...]:
        return tuple(
            replace(d, format=self.format, version=self.version) for d in issues
        )

    def log(
        self, stage: str, mode: ParseMode, issues: Sequence[Diagnostic], *, failed: bool
    ) -> None:
        if not _log.isEnabledFor(logging.DEBUG):
            return
        first = next(
            (d for d in issues if d.severity == Severity.ERROR),
            issues[0] if issues else None,
        )
        fields: dict[str, str | int | None] = {
            "stage": stage,
            "outcome": "failed" if failed else "completed",
            "format": self.format,
            "mode": mode,
            "version": self.version,
            "diagnostics": len(issues),
            "repaired": sum(d.action == Action.REPAIRED for d in issues),
            "discarded": sum(d.action == Action.DISCARDED for d in issues),
            "rejected": sum(d.action == Action.REJECTED for d in issues),
        }
        if first:
            fields.update(
                code=first.code,
                category=first.category,
                tag=first.tag,
                account=first.account_index,
                entry=first.entry_index,
                line=first.line,
                column=first.column,
                resource=first.resource,
            )
        summary = " ".join(
            f"{k}={v}"
            for k, v in fields.items()
            if v is not None and k not in ("stage", "outcome")
        )
        _log.debug(
            "%s %s %s", stage, fields["outcome"], summary, extra={"ofxkit": fields}
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadOptions(_Options):
    date_format: str | None = None

    def __post_init__(self) -> None:
        if self.strict and self.date_format:
            raise ValueError("Custom dates require compatible or recover mode")


@dataclass(frozen=True, slots=True, kw_only=True)
class WriteOptions(_Options):
    def __post_init__(self) -> None:
        if self.mode == ParseMode.RECOVER:
            raise ValueError("Recovery is only available on import")


@dataclass(slots=True)
class ParseContext:
    config: ReadOptions
    diagnostics: list[Diagnostic] = field(default_factory=list)
    account_index: int | None = None
    listing_count: int = 0
    listing_group: object = field(default_factory=object)

    @property
    def strict(self) -> bool:
        return self.config.strict

    @property
    def fail_fast(self) -> bool:
        return self.config.mode != ParseMode.RECOVER

    def warn(self, message: str, tag: str, code: ErrorCode) -> None:
        if self.fail_fast:
            raise ParseError(
                message,
                code=code,
                path=(tag.upper(),),
                account_index=self.account_index,
            ) from None
        self.diagnostics.append(
            Diagnostic(
                code=code,
                message=message,
                tag=tag.upper(),
                account_index=self.account_index,
                action=Action.REPAIRED,
                path=(tag.upper(),),
            )
        )
