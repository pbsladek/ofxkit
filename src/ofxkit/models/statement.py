from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import Element

from .common import Diagnostic
from .investment import BrokerageBalance, InvestmentTransaction, Position
from .transaction import PendingTransaction, Transaction


@dataclass(slots=True, kw_only=True, repr=False)
class _Statement[T]:
    _source: Element | None = field(default=None, compare=False, repr=False)
    start_date: datetime | None = None
    end_date: datetime | None = None
    currency: str | None = None
    transactions: list[T] = field(default_factory=list)
    discarded_entries: list[Diagnostic] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True, kw_only=True, repr=False)
class Statement(_Statement[Transaction]):
    pending_as_of: datetime | None = None
    pending_transactions: list[PendingTransaction] = field(default_factory=list)
    balance: Decimal | None = None
    balance_date: datetime | None = None
    available_balance: Decimal | None = None
    available_balance_date: datetime | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class InvestmentStatement(_Statement[InvestmentTransaction | Transaction]):
    as_of: datetime | None = None
    positions: list[Position] = field(default_factory=list)
    available_cash: Decimal | None = None
    margin_balance: Decimal | None = None
    short_balance: Decimal | None = None
    buy_power: Decimal | None = None
    balances: list[BrokerageBalance] = field(default_factory=list)
