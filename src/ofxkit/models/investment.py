from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import Element


@dataclass(slots=True, kw_only=True, frozen=True)
class SecurityId:
    value: str
    type: str | None = None


@dataclass(slots=True, kw_only=True, frozen=True, repr=False)
class Security:
    _source: Element | None = field(default=None, compare=False, repr=False)
    id: SecurityId
    security_type: str = "otherinfo"
    option_type: str | None = None
    strike_price: Decimal | None = None
    expiration_date: datetime | None = None
    shares_per_contract: int | None = None
    debt_type: str | None = None
    par_value: Decimal | None = None
    name: str | None = None
    ticker: str | None = None
    memo: str | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class BrokerageBalance:
    _source: Element | None = field(default=None, compare=False, repr=False)
    name: str | None = None
    balance_type: str | None = None
    description: str | None = None
    value: Decimal | None = None


@dataclass(slots=True, kw_only=True, repr=False)
class InvestmentTransaction:
    _source: Element | None = field(default=None, compare=False, repr=False)
    transaction_type: str
    id: str | None = None
    server_id: str | None = None
    buy_type: str | None = None
    sell_type: str | None = None
    sell_reason: str | None = None
    option_buy_type: str | None = None
    option_sell_type: str | None = None
    option_action: str | None = None
    shares_per_contract: int | None = None
    sub_account_security: str | None = None
    sub_account_fund: str | None = None
    sub_account_from: str | None = None
    sub_account_to: str | None = None
    position_type: str | None = None
    old_units: Decimal | None = None
    new_units: Decimal | None = None
    numerator: Decimal | None = None
    denominator: Decimal | None = None
    reversal_fitid: str | None = None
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
    _source: Element | None = field(default=None, compare=False, repr=False)
    security_id: SecurityId | None = None
    units: Decimal | None = None
    unit_price: Decimal | None = None
    security_type: str = "posother"
    held_in_account: str | None = None
    position_type: str | None = None
    market_value: Decimal | None = None
    price_date: datetime | None = None
