from dataclasses import fields, is_dataclass
from decimal import Decimal
from types import MemberDescriptorType


def _checked_slot(slot: MemberDescriptorType, optional: bool) -> property:
    def read(record: object) -> Decimal | None:
        value: Decimal | None = slot.__get__(record)
        return value

    def write(record: object, value: Decimal | None) -> None:
        if not isinstance(value, Decimal) and not (optional and value is None):
            raise TypeError(f"{slot.__name__} requires Decimal")
        slot.__set__(record, value)

    return property(read, write)


def checked_decimals[T](cls: type[T]) -> type[T]:
    """Validate financial slots on construction and assignment, leaving other slots unchanged."""
    if not is_dataclass(cls):
        raise TypeError("Expected a dataclass")
    for field in fields(cls):
        if field.type in (Decimal, Decimal | None):
            setattr(
                cls,
                field.name,
                _checked_slot(getattr(cls, field.name), field.type != Decimal),
            )
    return cls
