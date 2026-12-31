"""Private source fragments. They are deliberately outside dataclass fields."""

from dataclasses import is_dataclass, replace
from typing import Self
from xml.etree.ElementTree import Element


class Preserved:
    __slots__ = ("_source",)
    _source: Element | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "_source", None)

    def __init_subclass__(cls) -> None:
        # Each dataclass installs its own __replace__ unless defined on that class.
        super().__init_subclass__()
        type.__setattr__(cls, "__replace__", cls._replace)

    def _replace(self, **changes: object) -> Self:
        if not is_dataclass(self):
            raise TypeError("Expected a dataclass")
        result = replace(self, **changes)
        object.__setattr__(result, "_source", self._source)
        return result


class ReportState[T](Preserved):
    __slots__ = ("_extensions", "_listing_group")
    _listing_group: object
    _extensions: tuple[T, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        self._extensions = ()
        self._listing_group = object()

    def _replace(self, **changes: object) -> Self:
        if "source" in changes:
            raise TypeError("Import history is read-only")
        result = super()._replace(**changes)
        retain_report(result, self._listing_group, self._extensions)
        return result


class ResponseState(Preserved):
    __slots__ = ("_listing",)
    _listing: tuple[object, int] | None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "_listing", None)

    def _replace(self, **changes: object) -> Self:
        result = super()._replace(**changes)
        object.__setattr__(result, "_listing", self._listing)
        return result


def retain_listing[T: ResponseState](
    record: T, source: Element, group: object, index: int
) -> T:
    object.__setattr__(record, "_listing", (group, index))
    return retain(record, source)


def retain_report[T](
    report: ReportState[T], group: object, extensions: tuple[T, ...]
) -> None:
    report._extensions = extensions
    report._listing_group = group


def retain[T: Preserved](record: T, source: Element | None) -> T:
    object.__setattr__(record, "_source", source)
    return record


def remainder(node: Element, *managed: str) -> Element:
    result = Element(node.tag)
    exclude = frozenset(managed)
    for child in node:
        if child.tag not in exclude and not any(
            item.tag in exclude for item in child.iter()
        ):
            result.append(child)
    return result


_FLAT_STATEMENT_FIELDS = frozenset(
    (
        "acctid",
        "accttype",
        "accttype2",
        "acctkey",
        "bankid",
        "branchid",
        "brokerid",
        "dtstart",
        "dtend",
    )
)


def statement_template(node: Element, *records: str) -> Element:
    groups = ("invtranlist", "invposlist", "banktranlist", "banktranlistp")
    result = Element(node.tag)
    exclude = frozenset(records)
    for item in node:
        if item.tag in _FLAT_STATEMENT_FIELDS:
            continue
        if item.tag in groups:
            result.append(remainder(item, *records))
        elif not any(n.tag in exclude for n in item.iter()):
            result.append(item)
    return result
