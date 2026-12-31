from dataclasses import dataclass, field
from typing import ClassVar

from .._preservation import Preserved
from ..enums import AccountKind, BankAccountType
from .common import Institution, Response
from .statement import BankStatement, InvestmentStatement


@dataclass(slots=True, kw_only=True, repr=False)
class _Account(Preserved):
    institution: Institution | None = field(default=None, compare=False)
    account_id: str | None = None
    response: Response = field(default_factory=Response)
    description: str | None = None

    def __setattr__(self, key: str, value: object) -> None:
        if key == "statement" and value is not None:
            expected = (
                InvestmentStatement
                if isinstance(self, InvestmentAccount)
                else BankStatement
            )
            if not isinstance(value, expected):
                raise TypeError("Expected a statement matching the account type")
        object.__setattr__(self, key, value)


@dataclass(slots=True, kw_only=True, repr=False)
class BankAccount(_Account):
    kind: ClassVar[AccountKind] = AccountKind.BANK
    statement: BankStatement | None = None
    routing_number: str | None = None
    branch_id: str | None = None
    account_type: BankAccountType | str | None = None
    account_key: str | None = None

    @property
    def identity(self) -> AccountIdentity:
        return AccountIdentity(
            kind=self.kind,
            institution=self.institution,
            account_id=self.account_id,
            routing_number=self.routing_number,
            branch_id=self.branch_id,
            account_type=self.account_type,
        )


@dataclass(slots=True, kw_only=True, repr=False)
class CreditCardAccount(_Account):
    kind: ClassVar[AccountKind] = AccountKind.CREDIT_CARD
    statement: BankStatement | None = None
    account_key: str | None = None

    @property
    def identity(self) -> AccountIdentity:
        return AccountIdentity(
            kind=self.kind,
            institution=self.institution,
            account_id=self.account_id,
        )


@dataclass(slots=True, kw_only=True, repr=False)
class InvestmentAccount(_Account):
    kind: ClassVar[AccountKind] = AccountKind.INVESTMENT
    statement: InvestmentStatement | None = None
    broker_id: str | None = None

    @property
    def identity(self) -> AccountIdentity:
        return AccountIdentity(
            kind=self.kind,
            institution=self.institution,
            account_id=self.account_id,
            broker_id=self.broker_id,
        )


type Account = BankAccount | CreditCardAccount | InvestmentAccount


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class AccountIdentity:
    kind: AccountKind
    account_id: str | None
    institution: Institution | None = None
    routing_number: str | None = None
    branch_id: str | None = None
    broker_id: str | None = None
    account_type: str | None = None
