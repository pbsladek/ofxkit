import re
from collections import defaultdict, deque
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from html import escape
from xml.etree.ElementTree import Element

from .parser.reader import MAX_DEPTH, check_text
from .parser.standard import XML_START, field_order
from .parser.values import parse_date

type Value = Element | datetime | Decimal | str | int | None
_ALIASES = {
    "ACCTTYPE2": "ACCTTYPE",
    "MEMO2": "MEMO",
    "PAYEEID2": "PAYEEID",
    "SRVRTID2": "SRVRTID",
    "MESSAGE2": "MESSAGE",
    "CHKNUM": "CHECKNUM",
}
_TAG = re.compile(r"[A-Z_][A-Z0-9_.-]*")


def child(source: Element | None, name: str) -> Element | None:
    return source.find(name) if source is not None else None


def _amount(value: Decimal, name: str) -> str:
    if not value.is_finite():
        raise ValueError(f"Non-finite {name}")
    exponent = value.as_tuple().exponent
    if value.adjusted() >= 32 or not isinstance(exponent, int) or exponent < -32:
        raise ValueError(f"Out-of-range {name}")
    text = format(value, "f")
    if len(text) > 32:
        raise ValueError(f"Out-of-range {name}")
    return text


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

    def date(self, name: str, date: datetime, source: Element | None) -> str:
        if date.utcoffset() is not None:
            date = date.astimezone(UTC).replace(tzinfo=None)
        if self.strict and date.microsecond % 1000:
            raise ValueError(f"OFX requires millisecond precision for {name}")
        if source is not None and (raw := source.findtext(name.lower())) and "[" in raw:
            try:
                if parse_date(raw) == date:
                    return raw.strip()
            except ValueError, OverflowError:
                pass
        value = (
            f"{date.year:04d}{date.month:02d}{date.day:02d}"
            f"{date.hour:02d}{date.minute:02d}{date.second:02d}.{date.microsecond:06d}"
        )
        return value if date.microsecond % 1000 else value[:-3]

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
                node.text = _amount(value, key)
            elif isinstance(value, datetime):
                node.text = self.date(key, value, source)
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
def _tags(tag: str) -> tuple[str, str]:
    name = tag.upper()
    if not _TAG.fullmatch(name):
        raise ValueError("Invalid OFX element")
    return f"<{name}>", f"</{name}>"


def _render(
    lines: list[str],
    node: Element,
    depth: int,
    tabs: int,
    xml: bool,
    qualified: bool = False,
) -> None:
    if depth >= MAX_DEPTH:
        raise ValueError("OFX nesting depth limit exceeded")
    if node.attrib:
        raise ValueError("Unexpected attributes in OFX element")
    indent = "\t" * (depth + tabs)
    start, end = _tags(node.tag)
    if qualified:
        start, end = XML_START, "</ofx:OFX>"
    if not len(node) and depth:
        text = node.text or ""
        if node.tag.islower():
            text = text.strip()
        check_text(text)
        close = end if xml or not text else ""
        lines.append(indent + start + escape(text, quote=False) + close)
        return
    if (node.text or "").strip():
        raise ValueError("Mixed OFX content")
    lines.append(indent + start)
    for item in node:
        _render(lines, item, depth + 1, tabs, xml)
    lines.append(indent + end)


def render(root: Element, tabs: int, xml: bool, qualified: bool) -> str:
    lines: list[str] = []
    _render(lines, root, 0, tabs, xml, qualified)
    return "\r\n".join(lines)
