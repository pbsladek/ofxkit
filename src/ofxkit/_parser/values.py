from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

from .._codec.dates import has_standard_date_shape, parse_date
from .._codec.decimals import parse_decimal
from .._context import ParseContext
from ..diagnostics import Diagnostic
from ..enums import Action, Severity
from ..exceptions import ParseError, StructureError


class InvalidTransactionAmount(ParseError):
    code = "INVALID_TRANSACTION_AMOUNT"


_ACCOUNT_FIELDS = frozenset(
    ("acctid", "bankid", "branchid", "brokerid", "acctkey", "accttype", "accttype2")
)


def check_singletons(
    node: Element, names: frozenset[str], *, descendants: bool = False
) -> None:
    seen: set[str] = set()
    for child in node.iter() if descendants else node:
        if child.tag in names:
            if child.tag in seen:
                raise StructureError(
                    f"Ambiguous {child.tag.upper()} in {node.tag.upper()}"
                )
            seen.add(child.tag)


def check_account_fields(node: Element) -> None:
    check_singletons(node, _ACCOUNT_FIELDS)
    if node.tag.endswith(("from", "to")):
        for field in node.iter():
            if field.tag in _ACCOUNT_FIELDS and (field not in node or len(field)):
                raise StructureError(
                    f"Ambiguous {field.tag.upper()} in {node.tag.upper()}"
                )
    if node.find("accttype") is not None and node.find("accttype2") is not None:
        raise StructureError("Ambiguous ACCTTYPE and ACCTTYPE2")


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


def date_field(
    node: Element | None, name: str, options: ParseContext, *, optional: bool = False
) -> date | None:
    if raw := text(node, name):
        try:
            result = parse_date(raw, options.config.date_format)
            if not options.strict:
                if result is None:
                    options.diagnostics.append(
                        Diagnostic(
                            code="ZERO_DATE",
                            action=Action.REPAIRED,
                            tag=name,
                            path=(name.upper(),),
                            account_index=options.account_index,
                        )
                    )
                elif not _standard_date(raw, result, options.config.date_format):
                    options.diagnostics.append(
                        Diagnostic(
                            code="NONSTANDARD_DATE",
                            action=Action.REPAIRED,
                            tag=name,
                            path=(name.upper(),),
                            account_index=options.account_index,
                        )
                    )
            return result
        except (ValueError, OverflowError) as error:
            if not optional:
                raise ParseError(f"Invalid {name}") from error
            options.warn(f"Invalid {name}", name)
    return None


def _standard_date(raw: str, parsed: date, custom_format: str | None) -> bool:
    if not has_standard_date_shape(raw):
        return False
    if custom_format and len(raw) == 8:
        try:
            return parse_date(raw) == parsed
        except ValueError:
            return False
    return True


def number(
    node: Element | None, name: str, context: ParseContext | None = None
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
            if context is None:
                raise ParseError(f"Invalid {name} amount") from error
            context.warn(f"Invalid {name} amount", name)
    return None


def entries[T](
    nodes: Iterable[Element],
    parse: Callable[[Element, ParseContext], T],
    options: ParseContext,
) -> list[T]:
    records = []
    for index, node in enumerate(nodes):
        start = len(options.diagnostics)
        try:
            records.append(parse(node, options))
        except ParseError as error:
            if options.fail_fast:
                raise ParseError(
                    f"{node.tag} at index {index}: {error}", code=error.code
                ) from error

            code = (
                "INVALID_TRANSACTION_AMOUNT"
                if isinstance(error, InvalidTransactionAmount)
                else "DISCARDED_ENTRY"
            )
            options.diagnostics.append(
                Diagnostic(
                    code=code,
                    severity=Severity.ERROR,
                    message=str(error),
                    action=Action.DISCARDED,
                    tag=node.tag,
                    account_index=options.account_index,
                )
            )
        if len(options.diagnostics) > start:
            for position in range(start, len(options.diagnostics)):
                issue = options.diagnostics[position]
                options.diagnostics[position] = replace(
                    issue, entry_index=index, path=(node.tag.upper(), *issue.path)
                )
    return records
