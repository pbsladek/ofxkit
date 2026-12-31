from decimal import InvalidOperation
from xml.etree.ElementTree import Element

from .._codec.decimals import parse_decimal
from .._context import ParseContext
from .._preservation import retain, statement_template
from ..enums import AccountKind, BankAccountType, CorrectionAction, TransactionType
from ..exceptions import ParseError, StructureError
from ..models import (
    BankAccountRef,
    BankStatement,
    BankTransaction,
    CreditCardAccountRef,
    Currency,
    PendingTransaction,
    TransferDestination,
)
from .values import (
    InvalidTransactionAmount,
    check_account_fields,
    check_singletons,
    date_field,
    entries,
    first,
    number,
    text,
)


def bank_type(value: str | None) -> BankAccountType | str | None:
    return (
        BankAccountType(value)
        if value is not None and value in BankAccountType
        else value
    )


def account_ref(source: Element | None, kind: AccountKind) -> TransferDestination:
    if kind == AccountKind.CREDIT_CARD:
        return retain(
            CreditCardAccountRef(
                account_id=text(source, "acctid"), account_key=text(source, "acctkey")
            ),
            source,
        )
    return retain(
        BankAccountRef(
            account_id=text(source, "acctid"),
            routing_number=text(source, "bankid"),
            branch_id=text(source, "branchid"),
            account_type=bank_type(
                text(source, "accttype") or text(source, "accttype2")
            ),
            account_key=text(source, "acctkey"),
        ),
        source,
    )


def _currency(node: Element, name: str) -> Currency | None:
    if (currency := first(node, name)) is not None:
        try:
            return Currency(
                symbol=text(currency, "cursym"), rate=number(currency, "currate")
            )
        except ParseError as error:
            raise ParseError("Invalid currency rate") from error
    return None


def _kind(value: str) -> TransactionType | str:
    name = value.lower()
    return TransactionType(name) if name in TransactionType else name


_POSTED_FIELDS = frozenset(
    ("trnamt", "fitid", "dtposted", "trntype", "correctfitid", "correctaction")
)
_PENDING_FIELDS = frozenset(("trnamt", "dttran", "trntype", "name", "dtexpire"))
_OPTIONAL_FIELDS = frozenset(
    ("memo", "memo2", "currency", "origcurrency", "refnum", "dtuser", "dtavail")
)


def _transaction_fields(node: Element, names: frozenset[str]) -> dict[str, Element]:
    required: dict[str, Element] = {}
    for field in node.iter():
        if field.tag in names:
            if field.tag in required or field not in node or len(field):
                raise ParseError(f"Ambiguous transaction {field.tag}")
            required[field.tag] = field
    return required


def parse_transaction(node: Element, options: ParseContext) -> BankTransaction:
    required = _transaction_fields(node, _POSTED_FIELDS)
    if not options.strict:
        check_singletons(node, _OPTIONAL_FIELDS)
    amount = required.get("trnamt")
    if amount is None:
        raise InvalidTransactionAmount("Missing Transaction Amount")
    try:
        value = parse_decimal(amount)
    except InvalidOperation as error:
        raise InvalidTransactionAmount("Invalid Transaction Amount") from error
    if not text(node, "dtposted"):
        raise ParseError("Missing Transaction Date")
    posted = date_field(node, "dtposted", options)
    identifier = text(node, "fitid")
    if not identifier:
        raise ParseError("Missing FIT id")
    destination = None
    targets = (t for t in node.iter() if t.tag in ("bankacctto", "ccacctto"))
    target = next(targets, None)
    if target is not None:
        if target not in node or next(targets, None) is not None:
            raise ParseError("Ambiguous transfer destination")
        check_account_fields(target)
        destination = account_ref(
            target,
            AccountKind.BANK if target.tag == "bankacctto" else AccountKind.CREDIT_CARD,
        )
    kind = text(node, "trntype")
    payee = (
        node.findtext("name")
        or node.findtext("payee/name")
        or node.findtext("payee2/name")
    )
    correction = text(node, "correctfitid")
    action = text(node, "correctaction")
    if (correction is None) != (action is None) or action not in (
        None,
        "DELETE",
        "REPLACE",
    ):
        raise ParseError("Invalid transaction correction")
    return retain(
        BankTransaction(
            fitid=identifier,
            posted_date=posted,
            amount=value,
            type=_kind(kind) if kind else None,
            user_date=date_field(node, "dtuser", options),
            available_date=date_field(node, "dtavail", options),
            payee=payee.strip() or None if payee else None,
            memo=text(node, "memo") or text(node, "memo2"),
            correction_fitid=correction,
            correct_action=CorrectionAction(action) if action else None,
            server_id=text(node, "srvrtid") or text(node, "srvrtid2"),
            payee_id=text(node, "payeeid") or text(node, "payeeid2"),
            extended_name=text(node, "extdname"),
            check_number=text(node, "checknum") or text(node, "chknum"),
            reference_number=text(node, "refnum"),
            account_to=destination,
            currency=_currency(node, "currency"),
            original_currency=_currency(node, "origcurrency"),
            sic=text(node, "sic"),
        ),
        node,
    )


def _pending(node: Element, options: ParseContext) -> PendingTransaction:
    if not options.strict:
        _transaction_fields(node, _PENDING_FIELDS)
        check_singletons(node, _OPTIONAL_FIELDS)
    kind = text(node, "trntype")
    payee = text(node, "name")
    date = date_field(node, "dttran", options)
    amount = number(node, "trnamt")
    if not kind or not payee or date is None or amount is None:
        raise ParseError("Incomplete pending transaction")
    return retain(
        PendingTransaction(
            type=_kind(kind),
            transaction_date=date,
            amount=amount,
            payee=payee,
            expiration_date=date_field(node, "dtexpire", options),
            reference_number=text(node, "refnum"),
            extended_name=text(node, "extdname"),
            memo=text(node, "memo"),
            currency=_currency(node, "currency"),
            original_currency=_currency(node, "origcurrency"),
        ),
        node,
    )


def parse_statement(node: Element, options: ParseContext) -> BankStatement:

    currency = text(node, "curdef")
    if not currency and first(node, "curdef") is not None:
        options.warn("Empty currency definition", "curdef")
    pending = node.find("banktranlistp")
    pending_entries = pending.findall("stmttrnp") if pending is not None else []
    if not options.strict and (
        first(pending, "stmttrn") is not None
        or pending_entries != list(node.iter("stmttrnp"))
    ):
        raise StructureError("Ambiguous BANKTRANLISTP contents")
    ledger = first(node, "ledgerbal")
    available = first(node, "availbal")

    return retain(
        BankStatement(
            currency=currency,
            start_date=date_field(node, "dtstart", options, optional=True),
            end_date=date_field(node, "dtend", options, optional=True),
            pending_as_of=date_field(pending, "dtasof", options, optional=True),
            pending_transactions=entries(pending_entries, _pending, options),
            balance=number(ledger, "balamt", options),
            balance_date=date_field(ledger, "dtasof", options, optional=True),
            available_balance=number(available, "balamt", options),
            available_balance_date=date_field(
                available, "dtasof", options, optional=True
            ),
            transactions=entries(node.iter("stmttrn"), parse_transaction, options),
        ),
        statement_template(node, "stmttrn", "stmttrnp"),
    )
