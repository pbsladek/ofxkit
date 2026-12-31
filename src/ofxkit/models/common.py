from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from .._preservation import Preserved, ResponseState
from ..enums import AccountKind, BankAccountType
from ._checks import checked_decimals


@dataclass(slots=True, kw_only=True, repr=False)
class BankAccountRef(Preserved):
    kind: ClassVar[AccountKind] = AccountKind.BANK
    account_id: str | None = None
    routing_number: str | None = None
    branch_id: str | None = None
    account_type: BankAccountType | str | None = None
    account_key: str | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class CreditCardAccountRef(Preserved):
    kind: ClassVar[AccountKind] = AccountKind.CREDIT_CARD
    account_id: str | None = None
    account_key: str | None = None


type TransferDestination = BankAccountRef | CreditCardAccountRef


@checked_decimals
@dataclass(slots=True, kw_only=True, frozen=True)
class Currency:
    symbol: str | None
    rate: Decimal | None = None


@dataclass(slots=True, kw_only=True, frozen=True)
class Institution:
    organization: str | None = None
    id: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Status(Preserved):
    code: int
    severity: str | None = None
    message: str | None = None

    @property
    def success(self) -> bool:
        return self.code == 0


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class SignOn(Preserved):
    status: Status
    server_time: str | None = None
    language: str | None = None
    profile_updated: str | None = None
    intuit_id: str | None = None
    intuit_user_id: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Response(ResponseState):
    transaction_id: str | None = None
    status: Status | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class UnmatchedResponse(Response):
    """A response with no corresponding statement, such as a server error."""

    kind: AccountKind
