from decimal import Decimal, localcontext
from xml.etree.ElementTree import Element

from ..enums import ErrorCode
from ..exceptions import ValidationError


def _check_loan_payment(node: Element, loan: Element) -> None:
    with localcontext() as context:
        # The sum can span 32 integral and 31 fractional digits plus carry.
        context.prec = 70
        parts = Decimal(0)
        for part in loan:
            text = (
                part.findtext("ESCRWTOTAL", "")
                if part.tag == "ESCRWAMT"
                else part.text or ""
            )
            parts += Decimal(text.replace(",", "."))
        if parts != Decimal(node.findtext("TRNAMT", "").replace(",", ".")):
            raise ValidationError(
                "Loan payment components do not match TRNAMT",
                code=ErrorCode.INVALID_LOAN_PAYMENT,
            )


def validate_transaction(node: Element, allowed: frozenset[str]) -> None:
    name = node.tag
    if "LOANPMTINFO" in allowed and (loan := node.find("LOANPMTINFO")) is not None:
        _check_loan_payment(node, loan)
    if name == "STMTTRN" and node.findtext("TRNTYPE", "").strip() == "HOLD":
        raise ValidationError(
            "HOLD is only valid for pending transactions",
            code=ErrorCode.INVALID_PENDING_TRANSACTION,
        )
    if (
        name == "STMTTRNP"
        and node.find("DTEXPIRE") is not None
        and node.findtext("TRNTYPE", "").strip() != "HOLD"
    ):
        raise ValidationError(
            "DTEXPIRE requires a pending HOLD",
            code=ErrorCode.INVALID_PENDING_TRANSACTION,
        )
