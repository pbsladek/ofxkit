from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import Element

from .. import mcc
from .common import AccountRef, Currency


@dataclass(slots=True, kw_only=True, repr=False)
class Transaction:
    _source: Element | None = field(default=None, compare=False, repr=False)
    id: str
    amount: Decimal
    posted_date: datetime | None
    transaction_type: str | None
    sub_account_fund: str | None = None
    payee: str | None = None
    memo: str | None = None
    user_date: datetime | None = None
    available_date: datetime | None = None
    reference_number: str | None = None
    check_number: str | None = None
    currency: Currency | None = None
    original_currency: Currency | None = None
    account_to: AccountRef | None = None
    sic: str | None = None
    correct_fitid: str | None = None
    correct_action: str | None = None
    server_id: str | None = None
    payee_id: str | None = None
    extended_name: str | None = None

    @property
    def merchant_category(self) -> str | None:
        return mcc.codes.get(self.sic or "", {}).get("combined description")


@dataclass(slots=True, kw_only=True, repr=False)
class PendingTransaction:
    _source: Element | None = field(default=None, compare=False, repr=False)
    transaction_type: str
    transaction_date: datetime
    amount: Decimal
    payee: str
    expiration_date: datetime | None = None
    reference_number: str | None = None
    extended_name: str | None = None
    memo: str | None = None
    currency: Currency | None = None
    original_currency: Currency | None = None
