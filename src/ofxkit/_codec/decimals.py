import re
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

_NUMBER = re.compile(
    r"[+-]?(?:"
    r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+"
    r"|[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+"
    r"|[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]+)?"
    r"|[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+"
    r")(?:[eE][+-]?[0-9]+)?"
)


def parse_decimal(tag: Element) -> Decimal:
    if len(tag):
        raise InvalidOperation
    value = (tag.text or "").strip()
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


def format_decimal(value: Decimal, name: str) -> str:
    if not isinstance(value, Decimal):
        raise TypeError("Expected Decimal")
    if not value.is_finite():
        raise ValueError(f"Non-finite {name}")
    exponent = value.as_tuple().exponent
    if value.adjusted() >= 32 or not isinstance(exponent, int) or exponent < -32:
        raise ValueError(f"Out-of-range {name}")
    text = format(value, "f")
    if len(text) == 33 and text.startswith(("0.", "-0.")):
        text = text.replace("0.", ".", 1)
    if len(text) > 32:
        raise ValueError(f"Out-of-range {name}")
    return text
