from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class AccountType(StrEnum):
    BANK = "bank"
    CREDIT_CARD = "credit_card"
    INVESTMENT = "investment"


@dataclass(slots=True, kw_only=True, repr=False)
class AccountRef:
    kind: AccountType
    account_id: str | None = None
    routing_number: str | None = None
    branch_id: str | None = None
    account_type: str | None = None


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
    code: int
    severity: str | None = None
    message: str | None = None

    @property
    def success(self) -> bool:
        return self.code == 0


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Signon:
    status: Status
    server_time: str | None = None
    language: str | None = None
    profile_updated: str | None = None
    intuit_id: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Response:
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
