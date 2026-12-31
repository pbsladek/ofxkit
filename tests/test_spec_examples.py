from datetime import datetime
from decimal import Decimal
from io import StringIO

import pytest

from ofxkit import (
    AccountType,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    SecurityId,
    Statement,
    Transaction,
    dump,
    load,
    loads,
)

from .support import bank, open_file


def test_mixed_report_roundtrip() -> None:
    with open_file("synthetic/mixed.ofx") as stream:
        report = load(stream, strict=False)
    buffer = StringIO()
    dump(report, buffer, strict=False)
    for parsed in (report, loads(buffer.getvalue(), strict=False)):
        checking, card = parsed.accounts
        assert (checking.kind, card.kind) == (AccountType.BANK, AccountType.CREDIT_CARD)
        assert isinstance(checking.statement, Statement)
        assert isinstance(card.statement, Statement)
        assert checking.statement.balance_date == datetime(2026, 4, 4, 11, 20)
        check, cash = checking.statement.transactions
        assert check.amount is not None and cash.amount is not None
        (payment,) = card.statement.transactions
        assert check.id == payment.id == "0001"
        assert check.check_number == "007"
        assert cash.id == "0002"
        assert payment.amount == Decimal("5.00")
        assert (
            Decimal("100.00") + check.amount + cash.amount
            == checking.statement.balance
            == Decimal("67.66")
        )


def test_mixed_brokerage_records() -> None:
    with open_file("synthetic/brokerage.ofx") as stream:
        (account,) = load(stream, strict=False).accounts
    assert isinstance(account.statement, InvestmentStatement)
    trade, cash = account.statement.transactions
    (position,) = account.statement.positions
    assert isinstance(trade, InvestmentTransaction)
    assert isinstance(cash, Transaction)
    assert account.account_id == "BROKER-DEMO"
    assert cash.account_to is not None
    assert cash.account_to.account_id == "DEST-DEMO"
    assert cash.amount == Decimal("-10.00")
    assert (
        trade.units is not None
        and trade.unit_price is not None
        and trade.commission is not None
    )
    assert position.units is not None and position.unit_price is not None
    assert (
        -(trade.units * trade.unit_price + trade.commission)
        == trade.total
        == Decimal("-7.75")
    )
    assert position.security_id == trade.security_id == SecurityId(value="TEST-FUND")
    assert (
        position.market_value == position.units * position.unit_price == Decimal("8.25")
    )


def test_legacy_card() -> None:
    with open_file("synthetic/card.qfx") as stream:
        (account,) = load(stream, strict=False).accounts
    assert account.kind == AccountType.CREDIT_CARD
    assert isinstance(account.statement, Statement)
    (entry,) = account.statement.transactions
    assert entry.posted_date == datetime(2026, 4, 2, 16)
    assert entry.id == "001"
    assert entry.amount == account.statement.balance == Decimal("-42.50")


@pytest.mark.parametrize(
    "amount", ["<!--123-->-12.34", "-12.<!--99-->34", "<![CDATA[-12.34]]>"]
)
def test_comment_does_not_change_amount(amount: str) -> None:
    statement = loads(bank(amount=amount), strict=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].amount == Decimal("-12.34")


@pytest.mark.parametrize("strict", [True, False])
def test_destination_is_never_used_as_source(strict: bool) -> None:
    with open_file("synthetic/brokerage.ofx", "r") as stream:
        source = stream.read()
    start = source.index("<INVACCTFROM>")
    end = source.index("</INVACCTFROM>") + len("</INVACCTFROM>")
    (account,) = loads(
        source[:start] + source[end:], strict=False, fail_fast=strict
    ).accounts
    assert account.account_id is None
    assert isinstance(account.statement, InvestmentStatement)
    _, cash = account.statement.transactions
    assert isinstance(cash, Transaction) and cash.account_to is not None
    assert cash.account_to.account_id == "DEST-DEMO"


@pytest.mark.parametrize(
    "amount", ["1,23.45", "1.2,3", "1_00.00", "2.3.4,50", "1 2 3 4.56", "<!--123-->"]
)
def test_invalid_grouping_is_rejected(amount: str) -> None:
    with pytest.raises(ParseError, match="Amount"):
        loads(bank(amount=amount), strict=False)
