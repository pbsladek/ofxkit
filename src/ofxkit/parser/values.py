import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

from ..exceptions import ParseError
from ..models import Diagnostic, Issue, Profile

# UTC dates immediately after an inserted second (IERS Bulletin C 72).
_LEAP_BOUNDARIES = frozenset(
    [
        "19720701",
        "19730101",
        "19740101",
        "19750101",
        "19760101",
        "19770101",
        "19780101",
        "19790101",
        "19800101",
        "19810701",
        "19820701",
        "19830701",
        "19850701",
        "19880101",
        "19900101",
        "19910101",
        "19920701",
        "19930701",
        "19940701",
        "19960101",
        "19970701",
        "19990101",
        "20060101",
        "20090101",
        "20120701",
        "20150701",
        "20170101",
    ]
)
_ZONE = re.compile(r"\[([-+]?\d+(?:\.\d+)?)(?::[^\]]*)?\]$")
_DATE = re.compile(r"([0-9]{8})([0-9]{4}(?:[0-9]{2})?)?(?:\.([0-9]+))?")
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
    profile: Profile = "compatibility"
    diagnostics: list[Issue] = field(default_factory=list, compare=False)
    account_index: int | None = None
    fail_fast: bool = True
    custom_date_format: str | None = None

    @property
    def strict(self) -> bool:
        return self.profile != "compatibility"

    def warn(self, warnings: list[str], message: str) -> None:
        if self.fail_fast:
            raise ParseError(message)
        warnings.append(message)


class InvalidTransactionAmount(ParseError):
    pass


def value_of(tag: Element) -> str:
    value = tag.text or ""
    if len(tag):
        value += "".join(child.tail or "" for child in tag)
    return value.strip()


def first(parent: Element | None, name: str) -> Element | None:
    return next(parent.iter(name), None) if parent is not None else None


def text(parent: Element | None, name: str) -> str | None:
    tag = first(parent, name)
    return (value_of(tag) or None) if tag is not None else None


def parse_date(raw: str, custom_date_format: str | None = None) -> datetime | None:
    value = raw.strip()
    offset = timedelta(0)
    if value.endswith("]") and (zone := _ZONE.search(value)):
        hours = float(zone[1])
        if abs(hours) >= 24:
            raise ValueError("Invalid OFX timezone offset")
        offset = timedelta(hours=hours)
        value = value[: zone.start()].rstrip()
    match = _DATE.fullmatch(value)
    if match and match[3] and len(match[2] or "") != 6:
        raise ValueError("Fraction requires seconds")
    if match and not value.strip("0."):
        return None
    if custom_date_format and (not match or len(value) == 8):
        try:
            return datetime.strptime(value, custom_date_format) - offset
        except ValueError:
            if not match:
                raise
    if not match:
        raise ValueError("Invalid OFX date")
    day, clock, fraction = match.groups()
    clock = (clock or "").ljust(6, "0")
    second = int(clock[4:])
    result = (
        datetime(
            int(day[:4]),
            int(day[4:6]),
            int(day[6:]),
            int(clock[:2]),
            int(clock[2:4]),
            59 if second == 60 else second,
            int(fraction[:6].ljust(6, "0")) if fraction else 0,
        )
        - offset
    )
    if second == 60:
        result += timedelta(seconds=1)
        if (
            result.strftime("%Y%m%d") not in _LEAP_BOUNDARIES
            or result.hour
            or result.minute
            or result.second
        ):
            raise ValueError("Invalid leap second")
    return result


def parse_decimal(tag: Element) -> Decimal:
    if len(tag):
        raise InvalidOperation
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
    node: Element | None, name: str, options: Options, warnings: list[str] | None = None
) -> datetime | None:
    if raw := text(node, name):
        try:
            result = parse_date(raw, options.custom_date_format)
            if not options.strict:
                if result is None:
                    options.diagnostics.append(
                        Issue(code="ZERO_DATE", account_index=options.account_index)
                    )
                elif options.custom_date_format or len(raw.split("[", 1)[0]) not in (
                    8,
                    14,
                    18,
                ):
                    options.diagnostics.append(
                        Issue(
                            code="NONSTANDARD_DATE", account_index=options.account_index
                        )
                    )
            return result
        except (ValueError, OverflowError) as error:
            if warnings is None:
                raise ParseError(f"Invalid {name}") from error
            options.warn(warnings, f"Invalid {name}")
    return None


def number(
    node: Element | None, name: str, warnings: list[str] | None = None
) -> Decimal | None:
    if node is None:
        return None
    fields = node.iter(name)
    field = next(fields, None)
    if field is not None:
        try:
            if next(fields, None) is not None:
                raise InvalidOperation
            return parse_decimal(field)
        except InvalidOperation as error:
            if warnings is None:
                raise ParseError(f"Invalid {name} amount") from error
            warnings.append(f"Invalid {name} amount")
    return None


def entries[T](
    nodes: Iterable[Element],
    parse: Callable[[Element, Options], T],
    options: Options,
    discarded: list[Diagnostic],
) -> list[T]:
    records = []
    for index, node in enumerate(nodes):
        start = len(options.diagnostics)
        try:
            records.append(parse(node, options))
        except ParseError as error:
            if options.fail_fast:
                raise ParseError(f"{node.tag} at index {index}: {error}") from error
            discarded.append(Diagnostic(tag=node.tag, index=index, error=str(error)))
            code = (
                "INVALID_TRANSACTION_AMOUNT"
                if isinstance(error, InvalidTransactionAmount)
                else "DISCARDED_ENTRY"
            )
            options.diagnostics.append(
                Issue(
                    code=code,
                    severity="error",
                    account_index=options.account_index,
                )
            )
        if len(options.diagnostics) > start:
            for position in range(start, len(options.diagnostics)):
                issue = options.diagnostics[position]
                options.diagnostics[position] = replace(issue, index=index)
    return records


def remainder(node: Element, *managed: str) -> Element:
    result = Element(node.tag)
    exclude = frozenset(managed)
    for child in node:
        if child.tag not in exclude and not any(
            item.tag in exclude for item in child.iter()
        ):
            result.append(child)
    return result


def statement_template(node: Element, *records: str) -> Element:
    groups = ("invtranlist", "invposlist", "banktranlist", "banktranlistp")
    result = Element(node.tag)
    exclude = frozenset(records)
    for item in node:
        if item.tag in groups:
            result.append(remainder(item, *records))
        elif not any(n.tag in exclude for n in item.iter()):
            result.append(item)
    return result
