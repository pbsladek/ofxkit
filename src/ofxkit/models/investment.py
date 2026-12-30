from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(slots=True, kw_only=True, frozen=True)
class SecurityId:
    value: str
    type: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Security:
    id: SecurityId
    name: str | None = None
    ticker: str | None = None
    memo: str | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class BrokerageBalance:
    name: str | None = None
    description: str | None = None
    value: Decimal | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class InvestmentTransaction:
    transaction_type: str
    id: str | None = None
    trade_date: datetime | None = None
    settlement_date: datetime | None = None
    memo: str | None = None
    security_id: SecurityId | None = None
    income_type: str | None = None
    units: Decimal | None = None
    unit_price: Decimal | None = None
    commission: Decimal | None = None
    fees: Decimal | None = None
    total: Decimal | None = None
    transfer_action: str | None = None
    source_401k: str | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class Position:
    security_id: SecurityId | None = None
    units: Decimal | None = None
    unit_price: Decimal | None = None
    market_value: Decimal | None = None
    price_date: datetime | None = None
