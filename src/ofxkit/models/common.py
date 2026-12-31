from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from xml.etree.ElementTree import Element


class AccountType(StrEnum):
    BANK = "bank"
    CREDIT_CARD = "credit_card"
    INVESTMENT = "investment"


@dataclass(slots=True, kw_only=True, repr=False)
class AccountRef:
    _source: Element | None = field(default=None, compare=False, repr=False)
    kind: AccountType
    account_id: str | None = None
    routing_number: str | None = None
    branch_id: str | None = None
    account_type: str | None = None
    account_key: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True)
class Currency:
    symbol: str | None
    rate: Decimal | None = None


@dataclass(slots=True, kw_only=True, frozen=True)
class Institution:
    organization: str | None = None
    id: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Status:
    _source: Element | None = field(default=None, compare=False, repr=False)
    code: int
    severity: str | None = None
    message: str | None = None

    @property
    def success(self) -> bool:
        return self.code == 0


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Signon:
    _source: Element | None = field(default=None, compare=False, repr=False)
    status: Status
    server_time: str | None = None
    language: str | None = None
    profile_updated: str | None = None
    intuit_id: str | None = None
    intuit_user_id: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Response:
    _source: Element | None = field(default=None, compare=False, repr=False)
    transaction_id: str | None = None
    status: Status | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class UnmatchedResponse(Response):
    """A response with no corresponding statement, such as a server error."""

    kind: AccountType


@dataclass(slots=True, kw_only=True, frozen=True)
class Diagnostic:
    """A rejected record's tag, zero-based source index and safe error message."""

    tag: str
    index: int
    error: str
