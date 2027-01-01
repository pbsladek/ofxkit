from enum import StrEnum
from typing import Literal

from ._codes import ErrorCategory, ErrorCode

__all__ = [
    "AccountKind",
    "Action",
    "BankAccountType",
    "CorrectionAction",
    "ErrorCategory",
    "ErrorCode",
    "FileFormat",
    "Format",
    "InvestmentType",
    "Mode",
    "OfxVersion",
    "ParseMode",
    "PositionType",
    "SecurityType",
    "Severity",
    "TransactionType",
    "WriteMode",
]


class OfxVersion(StrEnum):
    V102 = "102"
    V103 = "103"
    V160 = "160"
    V203 = "203"
    V211 = "211"
    V220 = "220"
    V230 = "230"

    @property
    def is_xml(self) -> bool:
        return self.value.startswith("2")

    @property
    def supports_pending(self) -> bool:
        return self in (OfxVersion.V220, OfxVersion.V230)


class FileFormat(StrEnum):
    OFX = "ofx"
    QFX = "qfx"


class ParseMode(StrEnum):
    STRICT = "strict"
    COMPATIBLE = "compatible"
    RECOVER = "recover"


class Severity(StrEnum):
    WARNING = "warning"
    ERROR = "error"


class Action(StrEnum):
    RETAINED = "retained"
    REPAIRED = "repaired"
    DISCARDED = "discarded"
    REJECTED = "rejected"


class AccountKind(StrEnum):
    BANK = "bank"
    CREDIT_CARD = "credit_card"
    INVESTMENT = "investment"


class BankAccountType(StrEnum):
    CD = "CD"
    CHECKING = "CHECKING"
    CMA = "CMA"
    CREDITLINE = "CREDITLINE"
    MONEYMRKT = "MONEYMRKT"
    SAVINGS = "SAVINGS"


class TransactionType(StrEnum):
    ATM = "atm"
    CASH = "cash"
    CHECK = "check"
    CREDIT = "credit"
    DEBIT = "debit"
    DEP = "dep"
    DIRECTDEBIT = "directdebit"
    DIRECTDEP = "directdep"
    DIV = "div"
    FEE = "fee"
    HOLD = "hold"
    INT = "int"
    OTHER = "other"
    PAYMENT = "payment"
    POS = "pos"
    REPEATPMT = "repeatpmt"
    SRVCHG = "srvchg"
    XFER = "xfer"


class InvestmentType(StrEnum):
    BUYDEBT = "buydebt"
    BUYMF = "buymf"
    BUYOPT = "buyopt"
    BUYOTHER = "buyother"
    BUYSTOCK = "buystock"
    CLOSUREOPT = "closureopt"
    INCOME = "income"
    INVEXPENSE = "invexpense"
    JRNLFUND = "jrnlfund"
    JRNLSEC = "jrnlsec"
    MARGININTEREST = "margininterest"
    REINVEST = "reinvest"
    RETOFCAP = "retofcap"
    SELLDEBT = "selldebt"
    SELLMF = "sellmf"
    SELLOPT = "sellopt"
    SELLOTHER = "sellother"
    SELLSTOCK = "sellstock"
    SPLIT = "split"
    TRANSFER = "transfer"


class CorrectionAction(StrEnum):
    DELETE = "DELETE"
    REPLACE = "REPLACE"


class SecurityType(StrEnum):
    STOCKINFO = "stockinfo"
    MFINFO = "mfinfo"
    DEBTINFO = "debtinfo"
    OPTINFO = "optinfo"
    OTHERINFO = "otherinfo"


class PositionType(StrEnum):
    POSSTOCK = "posstock"
    POSMF = "posmf"
    POSDEBT = "posdebt"
    POSOPT = "posopt"
    POSOTHER = "posother"


type Format = Literal["ofx", "qfx"] | FileFormat
type Mode = Literal["strict", "compatible", "recover"] | ParseMode
type WriteMode = Literal["strict", "compatible", ParseMode.STRICT, ParseMode.COMPATIBLE]
