import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from bs4.element import CData, NavigableString, Tag

from ..exceptions import ParseError
from ..models import Diagnostic

_NUMBER = re.compile(
    r"[+-]?(?:"
    r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+"
    r"|[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+"
    r"|[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]+)?"
    r"|[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+"
    r")(?:[eE][+-]?[0-9]+)?"
)


@dataclass(slots=True, frozen=True, kw_only=True)
class Options:
    fail_fast: bool = True
    custom_date_format: str | None = None

    def warn(self, warnings: list[str], message: str) -> None:
        if self.fail_fast:
            raise ParseError(message)
        warnings.append(message)


def value_of(tag: Tag) -> str:
    return "".join(
        str(child) for child in tag.contents if type(child) in (NavigableString, CData)
    ).strip()


def text(parent: Tag | None, name: str) -> str | None:
    tag = parent.find(name) if parent else None
    return (value_of(tag) or None) if tag else None


def parse_date(raw: str, custom_date_format: str | None = None) -> datetime | None:
    value = raw.strip()
    if value.startswith("00000000"):
        return None
    zone = re.search(r"\[([-+]?\d+(?:\.\d+)?)(?::[^\]]*)?\]$", value)
    offset = timedelta()
    if zone:
        hours = float(zone[1])
        if abs(hours) >= 24:
            raise ValueError("Invalid OFX timezone offset")
        offset = timedelta(hours=hours)
        value = value[: zone.start()].rstrip()
    if custom_date_format and not re.fullmatch(r"\d{14}(?:\.\d*)?", value):
        return datetime.strptime(value, custom_date_format) - offset
    match = re.fullmatch(r"(\d{8})(\d{4}(?:\d{2})?)?(?:\.(\d*))?", value)
    if not match:
        raise ValueError("Invalid OFX date")
    date = datetime.strptime(match[1] + (match[2] or "").ljust(6, "0"), "%Y%m%d%H%M%S")
    fraction = (match[3] or "")[:6].ljust(6, "0")
    return date.replace(microsecond=int(fraction)) - offset


def parse_decimal(tag: Tag) -> Decimal:
    value = value_of(tag)
    if not _NUMBER.fullmatch(value):
        raise InvalidOperation
    value = value.replace(" ", "")
    if "," in value and "." in value:
        grouping = "," if value.rfind(",") < value.rfind(".") else "."
        value = value.replace(grouping, "")
    amount = Decimal(value.replace(",", "."))
    if not amount.is_finite():
        raise InvalidOperation
    return amount


def date_field(
    node: Tag | None, name: str, options: Options, warnings: list[str] | None = None
) -> datetime | None:
    if raw := text(node, name):
        try:
            return parse_date(raw, options.custom_date_format)
        except (ValueError, OverflowError) as error:
            if warnings is None:
                raise ParseError(f"Invalid {name}") from error
            options.warn(warnings, f"Invalid {name}")
    return None


def number(
    node: Tag | None, name: str, warnings: list[str] | None = None
) -> Decimal | None:
    if node and (field := node.find(name)):
        try:
            return parse_decimal(field)
        except InvalidOperation as error:
            if warnings is None:
                raise ParseError(f"Invalid {name} amount") from error
            warnings.append(f"Invalid {name} amount")
    return None


def entries[T](
    nodes: Iterable[Tag],
    parse: Callable[[Tag, Options], T],
    options: Options,
    discarded: list[Diagnostic],
) -> list[T]:
    records = []
    for index, node in enumerate(nodes):
        try:
            records.append(parse(node, options))
        except ParseError as error:
            if options.fail_fast:
                raise ParseError(f"{node.name} at index {index}: {error}") from error
            discarded.append(Diagnostic(tag=node.name, index=index, error=str(error)))
    return records
