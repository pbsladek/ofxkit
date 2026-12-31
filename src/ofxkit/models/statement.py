from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .._preservation import Preserved
from ._checks import checked_decimals
from .banking import BankTransaction, PendingTransaction
from .investment import BrokerageBalance, InvestmentTransaction, Position


@dataclass(slots=True, kw_only=True, repr=False)
class _Statement[T: BankTransaction | InvestmentTransaction](Preserved):
    start_date: date | None = None
    end_date: date | None = None
    currency: str | None = None
    transactions: list[T] = field(default_factory=list)

    def find_transactions(self, *, fitid: str) -> list[T]:
        return [entry for entry in self.transactions if entry.fitid == fitid]


@checked_decimals
@dataclass(slots=True, kw_only=True, repr=False)
class BankStatement(_Statement[BankTransaction]):
    pending_as_of: date | None = None
    pending_transactions: list[PendingTransaction] = field(default_factory=list)
    balance: Decimal | None = None
    balance_date: date | None = None
    available_balance: Decimal | None = None
    available_balance_date: date | None = None


@checked_decimals
@dataclass(slots=True, kw_only=True, repr=False)
class InvestmentStatement(_Statement[InvestmentTransaction | BankTransaction]):
    as_of: date | None = None
    positions: list[Position] = field(default_factory=list)
    available_cash: Decimal | None = None
    margin_balance: Decimal | None = None
    short_balance: Decimal | None = None
    buy_power: Decimal | None = None
    balances: list[BrokerageBalance] = field(default_factory=list)


type Statement = BankStatement | InvestmentStatement
