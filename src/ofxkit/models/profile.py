from dataclasses import dataclass
from typing import Literal

type Profile = Literal["ofx", "qfx", "compatibility"]


def resolve_profile(profile: Profile | None, strict: bool | None) -> Profile:
    if profile is None:
        return "compatibility" if strict is False else "ofx"
    if profile not in ("ofx", "qfx", "compatibility"):
        raise ValueError("Unknown OFX profile")
    if strict is not None:
        raise ValueError("Specify either profile or strict")
    return profile


@dataclass(frozen=True, slots=True, kw_only=True)
class Issue:
    """A value-free import diagnostic. Account and record indices are zero-based."""

    code: str
    severity: Literal["warning", "error"] = "warning"
    account_index: int | None = None
    index: int | None = None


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
