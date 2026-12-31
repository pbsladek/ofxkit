from decimal import InvalidOperation
from xml.etree.ElementTree import Element

from ..exceptions import ParseError
from ..models import (
    AccountRef,
    AccountType,
    Currency,
    Diagnostic,
    PendingTransaction,
    Statement,
    Transaction,
)
from .values import (
    InvalidTransactionAmount,
    Options,
    date_field,
    entries,
    first,
    number,
    parse_decimal,
    statement_template,
    text,
)


def account_ref(source: Element | None, kind: AccountType) -> AccountRef:
    return AccountRef(
        _source=source,
        kind=kind,
        account_id=text(source, "acctid"),
        routing_number=text(source, "bankid"),
        branch_id=text(source, "branchid"),
        account_type=text(source, "accttype") or text(source, "accttype2"),
        account_key=text(source, "acctkey"),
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


def parse_transaction(node: Element, options: Options) -> Transaction:
    required: dict[str, Element] = {}
    for field in node.iter():
        if field.tag in ("trnamt", "fitid", "dtposted"):
            if field.tag in required or field not in node or len(field):
                raise ParseError(f"Ambiguous transaction {field.tag}")
            required[field.tag] = field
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
    target = next((t for t in node.iter() if t.tag in ("bankacctto", "ccacctto")), None)
    if target is not None:
        destination = account_ref(
            target,
            AccountType.BANK if target.tag == "bankacctto" else AccountType.CREDIT_CARD,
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
    return Transaction(
        _source=node,
        id=identifier,
        posted_date=posted,
        amount=value,
        transaction_type=kind.lower() if kind else None,
        user_date=date_field(node, "dtuser", options),
        available_date=date_field(node, "dtavail", options),
        payee=payee.strip() or None if payee else None,
        memo=text(node, "memo") or text(node, "memo2"),
        correct_fitid=correction,
        correct_action=action,
        server_id=text(node, "srvrtid") or text(node, "srvrtid2"),
        payee_id=text(node, "payeeid") or text(node, "payeeid2"),
        extended_name=text(node, "extdname"),
        check_number=text(node, "checknum") or text(node, "chknum"),
        reference_number=text(node, "refnum"),
        account_to=destination,
        currency=_currency(node, "currency"),
        original_currency=_currency(node, "origcurrency"),
        sic=text(node, "sic"),
    )


def _pending(node: Element, options: Options) -> PendingTransaction:
    kind = text(node, "trntype")
    payee = text(node, "name")
    date = date_field(node, "dttran", options)
    amount = number(node, "trnamt")
    if not kind or not payee or date is None or amount is None:
        raise ParseError("Incomplete pending transaction")
    return PendingTransaction(
        _source=node,
        transaction_type=kind.lower(),
        transaction_date=date,
        amount=amount,
        payee=payee,
        expiration_date=date_field(node, "dtexpire", options),
        reference_number=text(node, "refnum"),
        extended_name=text(node, "extdname"),
        memo=text(node, "memo"),
        currency=_currency(node, "currency"),
        original_currency=_currency(node, "origcurrency"),
    )


def parse_statement(node: Element, options: Options) -> Statement:
    warnings: list[str] = []
    discarded: list[Diagnostic] = []
    currency = text(node, "curdef")
    if not currency and first(node, "curdef") is not None:
        options.warn(warnings, "Empty currency definition")
    pending = node.find("banktranlistp")
    ledger = first(node, "ledgerbal")
    available = first(node, "availbal")
    recover = None if options.fail_fast else warnings
    return Statement(
        _source=statement_template(node, "stmttrn", "stmttrnp"),
        currency=currency,
        start_date=date_field(node, "dtstart", options, warnings),
        end_date=date_field(node, "dtend", options, warnings),
        pending_as_of=date_field(pending, "dtasof", options, warnings),
        pending_transactions=entries(
            pending.iter("stmttrnp"), _pending, options, discarded
        )
        if pending is not None
        else [],
        balance=number(ledger, "balamt", recover),
        balance_date=date_field(ledger, "dtasof", options, warnings),
        available_balance=number(available, "balamt", recover),
        available_balance_date=date_field(available, "dtasof", options, warnings),
        transactions=entries(
            node.iter("stmttrn"), parse_transaction, options, discarded
        ),
        discarded_entries=discarded,
        warnings=warnings,
    )
