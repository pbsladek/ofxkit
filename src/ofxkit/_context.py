from dataclasses import dataclass, field

from .diagnostics import Diagnostic
from .enums import Action, FileFormat, ParseMode
from .exceptions import ParseError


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

    def warn(self, message: str, tag: str) -> None:
        if self.fail_fast:
            raise ParseError(message)
        self.diagnostics.append(
            Diagnostic(
                code="INVALID_FIELD",
                message=message,
                tag=tag,
                account_index=self.account_index,
                action=Action.REPAIRED,
                path=(tag.upper(),),
            )
        )
