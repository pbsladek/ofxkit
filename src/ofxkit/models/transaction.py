from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .. import mcc
from .common import AccountRef, Currency


@dataclass(slots=True, kw_only=True, repr=False)
class Transaction:
    id: str
    amount: Decimal
    posted_date: datetime | None
    transaction_type: str | None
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

    @property
    def merchant_category(self) -> str | None:
        return mcc.codes.get(self.sic or "", {}).get("combined description")
