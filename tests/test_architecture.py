import inspect
from dataclasses import FrozenInstanceError
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path

import pytest

from ofxkit import (
    AccountType,
    Diagnostic,
    InvestmentStatement,
    InvestmentTransaction,
    Report,
    SecurityId,
    Statement,
    Status,
    Transaction,
    dump,
    dumps,
    load,
    loads,
)

from .support import FIXTURES, bank


def mixed() -> Report:
    return loads((FIXTURES / "synthetic/mixed.ofx").read_bytes(), strict=False)


def test_response_stays_with_bank_after_card_removal() -> None:
    report = mixed()
    report.accounts.pop()
    output = StringIO()
    dump(report, output, strict=False)
    assert "DEMO-STMT" in output.getvalue()
    assert "DEMO-CCSTMT" not in output.getvalue()


def test_edit_currency() -> None:
    report = mixed()
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.currency = "EUR"
    output = StringIO()
    dump(report, output, strict=False)
    assert "<CURDEF>EUR" in output.getvalue()


def test_investment_order_and_recovery() -> None:
    source = (
        "<OFX><INVSTMTRS><INVTRANLIST>"
        "<SELLMF><FITID>1</SELLMF>"
        "<INVBANKTRAN><STMTTRN><DTPOSTED>20240101<TRNAMT>2<FITID>2</STMTTRN></INVBANKTRAN>"
        "<BUYMF><UNITS>bad</BUYMF><BUYMF><FITID>3</BUYMF>"
        "</INVTRANLIST></INVSTMTRS></OFX>"
    )
    statement = loads(source, strict=False, fail_fast=False).accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert [t.id for t in statement.transactions] == ["1", "2", "3"]
    assert len(statement.discarded_entries) == 1


def test_missing_total_differs_from_zero() -> None:
    source = "<OFX><INVSTMTRS><BUYMF><UNITS>4</BUYMF><BUYMF><TOTAL>0</BUYMF></INVSTMTRS></OFX>"
    statement = loads(source, strict=False).accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    a, b = statement.transactions
    assert isinstance(a, InvestmentTransaction) and isinstance(b, InvestmentTransaction)
    assert a.total is None
    assert b.total == 0 and b.units is None


def test_absent_fields() -> None:
    assert Statement().balance is None
    assert InvestmentStatement().available_cash is None
    assert loads("<OFX/>", strict=False).first_account is None


def test_diagnostic_excludes_document() -> None:
    statement = (
        loads(
            bank("<MEMO>PRIVATE</MEMO>", amount="invalid"),
            strict=False,
            fail_fast=False,
        )
        .accounts[0]
        .statement
    )
    assert isinstance(statement, Statement)
    (issue,) = statement.discarded_entries
    assert "PRIVATE" not in repr(issue)
    assert issue.tag == "stmttrn"
    assert issue.index == 0


def test_account_reordering_keeps_metadata() -> None:
    report = mixed()
    bank_account, card = report.accounts
    report.accounts.reverse()
    assert report.first_account is card
    assert [account.response.transaction_id for account in report.accounts] == [
        "DEMO-CCSTMT",
        "DEMO-STMT",
    ]
    assert loads(dumps(report, strict=False), strict=False).accounts == [
        card,
        bank_account,
    ]
    report.accounts.clear()
    assert report.first_account is None


def test_investment_response() -> None:
    (account,) = load(FIXTURES / "synthetic/brokerage.ofx", strict=False).accounts
    assert account.response.transaction_id == "DEMO-INVSTMT"
    assert account.response.status == Status(code=0, severity="INFO")
    assert account.broker_id == "TEST"


def test_error_only_responses_stay_separate() -> None:
    report = load(FIXTURES / "error_message.ofx", strict=False)
    assert report.first_account is None
    (error,) = report.unmatched_responses
    assert error.kind is AccountType.BANK
    assert error.status and not error.status.success
    assert loads(dumps(report, strict=False), strict=False).unmatched_responses == [
        error
    ]
    report.accounts.extend(mixed().accounts)
    result = loads(dumps(report, strict=False), strict=False)
    assert result.unmatched_responses == [error]
    assert result.accounts == report.accounts


def test_duplicate_security_ids_are_preserved() -> None:
    report = load(FIXTURES / "vanguard.ofx", strict=False)
    identifier = SecurityId(value="012345678", type="CUSIP")
    assert [sec.ticker for sec in report.find_securities(identifier)] == [
        "VFINX",
        "VFIAX",
    ]
    assert (
        report.find_securities(SecurityId(value=identifier.value, type="OTHER")) == []
    )


def test_missing_security_metadata() -> None:
    report = loads(
        "<OFX><SECLIST><SECINFO><SECNAME>Unknown</SECNAME></SECINFO></SECLIST></OFX>",
        strict=False,
    )
    assert report.securities == []


def test_investment_position_order() -> None:
    statement = (
        loads(
            "<OFX><INVSTMTRS><INVPOSLIST>"
            "<POSSTOCK><UNITS>3</POSSTOCK><POSMF><UNITS>0</POSMF>"
            "<POSSTOCK><UNITPRICE>4</POSSTOCK>"
            "</INVPOSLIST></INVSTMTRS></OFX>",
            strict=False,
        )
        .accounts[0]
        .statement
    )
    assert isinstance(statement, InvestmentStatement)
    assert [position.units for position in statement.positions] == [3, 0, None]
    assert [position.unit_price for position in statement.positions] == [None, None, 4]


def test_unknown_account_info_does_not_create_a_statement() -> None:
    report = loads(
        "<OFX><ACCTINFORS><ACCTINFO><DESC>Unknown</DESC></ACCTINFO></ACCTINFORS></OFX>",
        strict=False,
    )
    assert report.accounts == []


def test_frozen_values_and_editable_records() -> None:
    report = mixed()
    account = report.accounts[0]
    statement = account.statement
    assert isinstance(statement, Statement)
    entry = statement.transactions[0]
    status = account.response.status
    assert status is not None
    for obj in (report, account, statement, entry, status):
        assert not hasattr(obj, "__dict__")
    pytest.raises(FrozenInstanceError, setattr, status, "code", 1)
    pytest.raises(AttributeError, setattr, entry, "amout", Decimal("9.75"))
    entry.amount = Decimal("9.75")
    assert loads(dumps(report, strict=False), strict=False).accounts == report.accounts


def test_transaction_signature() -> None:
    with pytest.raises(TypeError):
        inspect.signature(Transaction).bind("id", Decimal(0), None, "debit")
    for required in ("id", "amount", "posted_date", "transaction_type"):
        field = inspect.signature(Transaction).parameters[required]
        assert field.kind == inspect.Parameter.KEYWORD_ONLY
        assert field.default == inspect.Parameter.empty


def test_diagnostics_do_not_retain_source_values() -> None:
    source = bank(date="PRIVATE-DATE").replace(
        "<BANKTRANLIST>", "<BANKTRANLIST><DTSTART>PRIVATE-START</DTSTART>"
    )
    statement = loads(source, strict=False, fail_fast=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.warnings == ["Invalid dtstart"]
    assert statement.discarded_entries == [
        Diagnostic(tag="stmttrn", index=0, error="Invalid dtposted")
    ]


def test_io_paths_and_streams(tmp_path: Path) -> None:
    report = load(str(FIXTURES / "checking.ofx"), strict=False)
    buffer = BytesIO()
    dump(report, buffer, strict=False)
    buffer.seek(3)
    assert load(buffer, strict=False) == report
    assert buffer.tell() == 3
    path = tmp_path / "written.ofx"
    dump(report, str(path), strict=False)
    assert path.read_bytes() == buffer.getvalue()
    assert load(path, strict=False) == report


def test_signon_without_institution() -> None:
    report = loads(
        "<OFX><SONRS><STATUS><CODE>0</CODE></STATUS></SONRS></OFX>", strict=False
    )
    assert report.signon is not None
    assert loads(dumps(report, strict=False), strict=False).signon == report.signon
