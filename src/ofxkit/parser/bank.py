from decimal import Decimal, InvalidOperation

from bs4 import Tag

from ..exceptions import ParseError
from ..models import (
    AccountRef,
    AccountType,
    Currency,
    Diagnostic,
    Statement,
    Transaction,
)
from .values import Options, date_field, entries, number, parse_decimal, text, value_of


def account_ref(source: Tag | None, kind: AccountType) -> AccountRef:
    return AccountRef(
        kind=kind,
        account_id=text(source, "acctid"),
        routing_number=text(source, "bankid"),
        branch_id=text(source, "branchid"),
        account_type=text(source, "accttype"),
    )


def _currency(node: Tag, name: str) -> Currency | None:
    if currency := node.find(name):
        try:
            return Currency(
                symbol=text(currency, "cursym"), rate=number(currency, "currate")
            )
        except ParseError as error:
            raise ParseError("Invalid currency rate") from error
    return None


def parse_transaction(node: Tag, options: Options) -> Transaction:
    amount = node.find("trnamt")
    if amount is None:
        raise ParseError("Missing Transaction Amount")
    try:
        # Some banks send explicit null markers for non-monetary rate changes.
        value = (
            Decimal(0)
            if value_of(amount) in ("null", "-null")
            else parse_decimal(amount)
        )
    except InvalidOperation as error:
        raise ParseError("Invalid Transaction Amount") from error
    if not text(node, "dtposted"):
        raise ParseError("Missing Transaction Date")
    posted = date_field(node, "dtposted", options)
    identifier = text(node, "fitid")
    if not identifier:
        raise ParseError("Missing FIT id")
    destination = None
    if target := node.find(["bankacctto", "ccacctto"]):
        destination = account_ref(
            target,
            AccountType.BANK
            if target.name == "bankacctto"
            else AccountType.CREDIT_CARD,
        )
    kind = text(node, "trntype")
    return Transaction(
        id=identifier,
        posted_date=posted,
        amount=value,
        transaction_type=kind.lower() if kind else None,
        user_date=date_field(node, "dtuser", options),
        available_date=date_field(node, "dtavail", options),
        payee=text(node, "name"),
        memo=text(node, "memo"),
        check_number=text(node, "checknum") or text(node, "chknum"),
        reference_number=text(node, "refnum"),
        account_to=destination,
        currency=_currency(node, "currency"),
        original_currency=_currency(node, "origcurrency"),
        sic=text(node, "sic"),
    )


def parse_statement(node: Tag, options: Options) -> Statement:
    warnings: list[str] = []
    discarded: list[Diagnostic] = []
    currency = text(node, "curdef")
    if node.find("curdef") and not currency:
        options.warn(warnings, "Empty currency definition")
    ledger = node.find("ledgerbal")
    available = node.find("availbal")
    recover = None if options.fail_fast else warnings
    return Statement(
        currency=currency,
        start_date=date_field(node, "dtstart", options, warnings),
        end_date=date_field(node, "dtend", options, warnings),
        balance=number(ledger, "balamt", recover),
        balance_date=date_field(ledger, "dtasof", options, warnings),
        available_balance=number(available, "balamt", recover),
        available_balance_date=date_field(available, "dtasof", options, warnings),
        transactions=entries(
            node.find_all("stmttrn"), parse_transaction, options, discarded
        ),
        discarded_entries=discarded,
        warnings=warnings,
    )
