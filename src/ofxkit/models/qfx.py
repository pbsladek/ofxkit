from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class QfxExtension:
    """A vendor element and its original location within the document."""

    name: str
    path: tuple[str, ...]
    index: int
    value: str | None
    children: tuple[QfxExtension, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class QfxMetadata:
    institution_id: str | None = None
    user_id: str | None = None
    extensions: tuple[QfxExtension, ...] = ()
