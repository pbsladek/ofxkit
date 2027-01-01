import re
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from functools import lru_cache
from html import escape
from xml.etree.ElementTree import Element

from .._codec.dates import format_date
from .._codec.decimals import format_decimal
from .._codec.reader import MAX_DEPTH, check_text
from .._codes import decimal_code
from .._validation.rules import XML_START, field_order
from ..enums import ErrorCode
from ..exceptions import SerializationError, StructureError

type Value = Element | date | Decimal | str | int | None
_ALIASES = {
    "ACCTTYPE2": "ACCTTYPE",
    "MEMO2": "MEMO",
    "PAYEEID2": "PAYEEID",
    "SRVRTID2": "SRVRTID",
    "MESSAGE2": "MESSAGE",
    "CHKNUM": "CHECKNUM",
}
_TAG = re.compile(r"[A-Z_][A-Z0-9_.-]*")


def render_entries[T](
    items: Iterable[T], build: Callable[[T], Element]
) -> Iterator[Element]:
    for index, item in enumerate(items):
        try:
            yield build(item)
        except SerializationError as error:
            error.diagnostics = tuple(
                replace(d, entry_index=index) for d in error.diagnostics
            )
            raise


def child(source: Element | None, name: str) -> Element | None:
    return source.find(name) if source is not None else None


def _vendor_order(source: Element, children: list[Element]) -> list[Element]:
    ordinary = []
    vendor: dict[str, deque[Element]] = defaultdict(deque)
    for item in children:
        name = item.tag.upper()
        if name.startswith("INTU."):
            vendor[name].append(item)
        else:
            ordinary.append(item)
    result: list[Element] = []
    offset = 0
    for index, item in enumerate(source):
        if item.tag.startswith("intu.") and (items := vendor[item.tag.upper()]):
            stop = min(len(ordinary), offset + index - len(result))
            result.extend(ordinary[offset:stop])
            offset = stop
            result.append(items.popleft())
    result.extend(ordinary[offset:])
    for items in vendor.values():
        result.extend(items)
    return result


class Builder:
    def __init__(self, version: str, strict: bool) -> None:
        self.version = version
        self.strict = strict

    def node(
        self,
        tag: str,
        source: Element | None = None,
        omit: tuple[str, ...] = (),
        /,
        **fields: Value,
    ) -> Element:
        result = Element(tag)
        children: list[Element] = []
        vendor = False
        if source is not None:
            for item in source:
                if item.tag in omit:
                    continue
                key = item.tag.upper()
                if key.startswith("INTU."):
                    vendor = True
                if key in fields:
                    continue
                if (alias := _ALIASES.get(key)) and alias in fields:
                    fields[key] = fields.pop(alias)
                else:
                    children.append(item)
        for key, value in fields.items():
            if value is None or value == "":
                continue
            if isinstance(value, Element):
                children.append(value)
                continue
            node = Element(key)
            if isinstance(value, Decimal):
                try:
                    node.text = format_decimal(value, key)
                except ValueError as error:
                    raise SerializationError(
                        str(error), code=decimal_code(key), path=(tag, key)
                    ) from None
            elif isinstance(value, date):
                raw = source.findtext(key.lower()) if source is not None else None
                try:
                    node.text = format_date(value, strict=self.strict, original=raw)
                except SerializationError as error:
                    raise SerializationError(
                        error.args[0], code=error.code, path=(tag, key)
                    ) from None
            else:
                node.text = str(value)
            children.append(node)
        order = field_order(tag, self.version)
        children.sort(key=lambda item: order.get(item.tag.upper(), len(order)))
        if vendor and source is not None:
            children = _vendor_order(source, children)
        result.extend(children)
        return result


@lru_cache(maxsize=512)
def _tags(tag: str) -> tuple[str, str, bool]:
    name = tag.upper()
    if not _TAG.fullmatch(name):
        raise ValueError("Invalid OFX element")
    return f"<{name}>", f"</{name}>", name.startswith("INTU.")


def _render(
    lines: list[str],
    node: Element,
    depth: int,
    tabs: int,
    explicit_end: bool,
    qualified: bool = False,
) -> None:
    if depth >= MAX_DEPTH:
        raise StructureError(
            "OFX nesting depth limit exceeded",
            code=ErrorCode.RESOURCE_LIMIT,
            resource="depth",
        )
    if (node.tail or "").strip():
        raise ValueError("Mixed OFX content")
    if node.attrib:
        raise ValueError("Unexpected attributes in OFX element")
    indent = "\t" * (depth + tabs)
    start, end, vendor = _tags(node.tag)
    explicit_end = explicit_end or vendor
    if qualified:
        start, end = XML_START, "</ofx:OFX>"
    if not len(node) and depth:
        text = node.text or ""
        if node.tag.islower():
            text = text.strip()
        check_text(text)
        close = end if explicit_end or not text else ""
        escaped = escape(text, quote=False).replace("\r", "&#13;")
        lines.append(indent + start + escaped + close)
        return
    if (node.text or "").strip():
        raise ValueError("Mixed OFX content")
    lines.append(indent + start)
    for item in node:
        _render(lines, item, depth + 1, tabs, explicit_end)
    lines.append(indent + end)


def render(root: Element, tabs: int, xml: bool, qualified: bool) -> str:
    lines: list[str] = []
    _render(lines, root, 0, tabs, xml, qualified)
    return "\r\n".join(lines)
