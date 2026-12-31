from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .. import _mcc
from .._preservation import Preserved
from ..enums import CorrectionAction, TransactionType
from ._checks import checked_decimals
from .common import Currency, TransferDestination


@checked_decimals
@dataclass(slots=True, kw_only=True, repr=False)
class BankTransaction(Preserved):
    fitid: str
    amount: Decimal
    posted_date: date | None
    type: TransactionType | str | None
    sub_account_fund: str | None = None
    payee: str | None = None
    memo: str | None = None
    user_date: date | None = None
    available_date: date | None = None
    reference_number: str | None = None
    check_number: str | None = None
    currency: Currency | None = None
    original_currency: Currency | None = None
    account_to: TransferDestination | None = None
    sic: str | None = None
    correction_fitid: str | None = None
    correct_action: CorrectionAction | None = None
    server_id: str | None = None
    payee_id: str | None = None
    extended_name: str | None = None

    @property
    def merchant_category(self) -> str | None:
        return _mcc.codes.get(self.sic or "", {}).get("combined description")


@checked_decimals
@dataclass(slots=True, kw_only=True, repr=False)
class PendingTransaction(Preserved):
    type: TransactionType | str
    transaction_date: date
    amount: Decimal
    payee: str
    expiration_date: date | None = None
    reference_number: str | None = None
    extended_name: str | None = None
    memo: str | None = None
    currency: Currency | None = None
    original_currency: Currency | None = None
