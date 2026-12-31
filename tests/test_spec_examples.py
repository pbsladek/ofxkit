from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO

import pytest

from ofxkit import (
    AccountKind,
    BankStatement,
    BankTransaction,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    dump,
    load,
    loads,
)
from ofxkit.models import SecurityId

from .support import bank, open_file


def test_mixed_report_roundtrip() -> None:
    with open_file("synthetic/mixed.ofx") as stream:
        report = load(stream, mode="compatible")
    buffer = BytesIO()
    dump(report, buffer, mode="compatible")
    for parsed in (report, loads(buffer.getvalue(), mode="compatible")):
        checking, card = parsed.accounts
        assert (checking.kind, card.kind) == (AccountKind.BANK, AccountKind.CREDIT_CARD)
        assert isinstance(checking.statement, BankStatement)
        assert isinstance(card.statement, BankStatement)
        assert checking.statement.balance_date == datetime(2026, 4, 4, 11, 20)
        check, cash = checking.statement.transactions
        assert check.amount is not None and cash.amount is not None
        (payment,) = card.statement.transactions
        assert check.fitid == payment.fitid == "0001"
        assert check.check_number == "007"
        assert cash.fitid == "0002"
        assert payment.amount == Decimal("5.00")
        assert (
            Decimal("100.00") + check.amount + cash.amount
            == checking.statement.balance
            == Decimal("67.66")
        )


def test_mixed_brokerage_records() -> None:
    with open_file("synthetic/brokerage.ofx") as stream:
        (account,) = load(stream, mode="compatible").accounts
    assert isinstance(account.statement, InvestmentStatement)
    trade, cash = account.statement.transactions
    (position,) = account.statement.positions
    assert isinstance(trade, InvestmentTransaction)
    assert isinstance(cash, BankTransaction)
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
        report = load(stream, format="qfx", mode="compatible")
    assert [d.code for d in report.diagnostics] == [
        "NONSTANDARD_DATE",
        "MISSING_INSTITUTION_ID",
    ]
    (account,) = report.accounts
    assert account.kind == AccountKind.CREDIT_CARD
    assert isinstance(account.statement, BankStatement)
    (entry,) = account.statement.transactions
    assert isinstance(entry.posted_date, datetime)
    assert entry.posted_date.utcoffset() == timedelta(hours=-5)
    assert entry.posted_date.replace(tzinfo=None) == datetime(2026, 4, 2, 11)
    assert entry.posted_date == datetime(2026, 4, 2, 16, tzinfo=UTC)
    assert entry.fitid == "001"
    assert entry.amount == account.statement.balance == Decimal("-42.50")


@pytest.mark.parametrize(
    "amount", ["<!--123-->-12.34", "-12.<!--99-->34", "<![CDATA[-12.34]]>"]
)
def test_comment_does_not_change_amount(amount: str) -> None:
    statement = loads(bank(amount=amount), mode="compatible").accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].amount == Decimal("-12.34")


@pytest.mark.parametrize("strict", [True, False])
def test_destination_is_never_used_as_source(strict: bool) -> None:
    with open_file("synthetic/brokerage.ofx", "r") as stream:
        source = stream.read()
    start = source.index("<INVACCTFROM>")
    end = source.index("</INVACCTFROM>") + len("</INVACCTFROM>")
    (account,) = loads(
        source[:start] + source[end:], mode="compatible" if strict else "recover"
    ).accounts
    assert account.account_id is None
    assert isinstance(account.statement, InvestmentStatement)
    _, cash = account.statement.transactions
    assert isinstance(cash, BankTransaction) and cash.account_to is not None
    assert cash.account_to.account_id == "DEST-DEMO"


@pytest.mark.parametrize(
    "amount", ["1,23.45", "1.2,3", "1_00.00", "2.3.4,50", "1 2 3 4.56", "<!--123-->"]
)
def test_invalid_grouping_is_rejected(amount: str) -> None:
    with pytest.raises(ParseError, match="Amount"):
        loads(bank(amount=amount), mode="compatible")
