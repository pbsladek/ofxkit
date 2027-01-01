import inspect
from dataclasses import FrozenInstanceError
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest

from ofxkit import (
    AccountKind,
    BankStatement,
    BankTransaction,
    InvestmentAccount,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    Report,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit.models import SecurityId, Status

from .support import FIXTURES, bank


def mixed() -> Report:
    return loads((FIXTURES / "synthetic/mixed.ofx").read_bytes(), mode="compatible")


def test_response_stays_with_bank_after_card_removal() -> None:
    report = mixed()
    report.accounts.pop()
    output = BytesIO()
    dump(report, output, mode="compatible")
    assert "DEMO-STMT" in output.getvalue().decode()
    assert "DEMO-CCSTMT" not in output.getvalue().decode()


def test_edit_currency() -> None:
    report = mixed()
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.currency = "EUR"
    output = BytesIO()
    dump(report, output, mode="compatible")
    assert "<CURDEF>EUR" in output.getvalue().decode()


def test_investment_order_and_recovery() -> None:
    source = (
        "<OFX><INVSTMTRS><INVTRANLIST>"
        "<SELLMF><FITID>1</SELLMF>"
        "<INVBANKTRAN><STMTTRN><DTPOSTED>20240101<TRNAMT>2<FITID>2</STMTTRN></INVBANKTRAN>"
        "<BUYMF><UNITS>bad</BUYMF><BUYMF><FITID>3</BUYMF>"
        "</INVTRANLIST></INVSTMTRS></OFX>"
    )
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert [t.fitid for t in statement.transactions] == ["1", "2", "3"]
    assert report.discarded_count == 1


def test_missing_total_differs_from_zero() -> None:
    source = "<OFX><INVSTMTRS><BUYMF><UNITS>4</BUYMF><BUYMF><TOTAL>0</BUYMF></INVSTMTRS></OFX>"
    statement = loads(source, mode="compatible").accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    a, b = statement.transactions
    assert isinstance(a, InvestmentTransaction) and isinstance(b, InvestmentTransaction)
    assert a.total is None
    assert b.total == 0 and b.units is None


def test_absent_fields() -> None:
    assert BankStatement().balance is None
    assert InvestmentStatement().available_cash is None
    assert loads("<OFX/>", mode="compatible").first_account is None


def test_diagnostic_excludes_document() -> None:
    report = loads(bank("<MEMO>PRIVATE</MEMO>", amount="invalid"), mode="recover")
    assert isinstance(report.accounts[0].statement, BankStatement)
    (issue,) = [d for d in report.diagnostics if d.action == "discarded"]
    assert "PRIVATE" not in repr(issue)
    assert issue.tag == "TRNAMT" and issue.path == ("STMTTRN", "TRNAMT")
    assert issue.entry_index == 0


def test_account_reordering_keeps_metadata() -> None:
    report = mixed()
    bank_account, card = report.accounts
    report.accounts.reverse()
    assert report.first_account is card
    assert [account.response.transaction_id for account in report.accounts] == [
        "DEMO-CCSTMT",
        "DEMO-STMT",
    ]
    assert loads(dumps(report, mode="compatible"), mode="compatible").accounts == [
        card,
        bank_account,
    ]
    report.accounts.clear()
    assert report.first_account is None


def test_investment_response() -> None:
    (account,) = load(FIXTURES / "synthetic/brokerage.ofx", mode="compatible").accounts
    assert account.response.transaction_id == "DEMO-INVSTMT"
    assert account.response.status == Status(code=0, severity="INFO")
    assert isinstance(account, InvestmentAccount)
    assert account.broker_id == "TEST"


def test_error_only_responses_stay_separate() -> None:
    report = load(FIXTURES / "error_message.ofx", mode="compatible")
    assert report.first_account is None
    (error,) = report.unmatched_responses
    assert error.kind is AccountKind.BANK
    assert error.status and not error.status.success
    assert loads(
        dumps(report, mode="compatible"), mode="compatible"
    ).unmatched_responses == [error]
    report.accounts.extend(mixed().accounts)
    result = loads(dumps(report, mode="compatible"), mode="compatible")
    assert result.unmatched_responses == [error]
    assert result.accounts == report.accounts


def test_duplicate_security_ids_are_preserved() -> None:
    report = load(FIXTURES / "vanguard.ofx", mode="compatible")
    identifier = SecurityId(value="012345678", type="CUSIP")
    assert [sec.ticker for sec in report.find_securities(identifier)] == [
        "VFINX",
        "VFIAX",
    ]
    assert (
        report.find_securities(SecurityId(value=identifier.value, type="OTHER")) == []
    )


def test_missing_security_metadata() -> None:
    data = "<OFX><SECLIST><SECINFO><SECNAME>Unknown</SECNAME></SECINFO></SECLIST></OFX>"
    with pytest.raises(ParseError, match="UNIQUEID"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    assert report.securities == []
    (issue,) = [d for d in report.diagnostics if d.action == "discarded"]
    assert (issue.path[0], issue.tag, issue.account_index, issue.entry_index) == (
        "SECINFO",
        "UNIQUEID",
        None,
        0,
    )
    assert not report.is_complete


def test_investment_position_order() -> None:
    statement = (
        loads(
            "<OFX><INVSTMTRS><INVPOSLIST>"
            "<POSSTOCK><UNITS>3</POSSTOCK><POSMF><UNITS>0</POSMF>"
            "<POSSTOCK><UNITPRICE>4</POSSTOCK>"
            "</INVPOSLIST></INVSTMTRS></OFX>",
            mode="compatible",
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
        mode="compatible",
    )
    assert report.accounts == []


def test_frozen_values_and_editable_records() -> None:
    report = mixed()
    account = report.accounts[0]
    statement = account.statement
    assert isinstance(statement, BankStatement)
    entry = statement.transactions[0]
    status = account.response.status
    assert status is not None
    for obj in (report, account, statement, entry, status):
        assert not hasattr(obj, "__dict__")
    pytest.raises(FrozenInstanceError, setattr, status, "code", 1)
    pytest.raises(AttributeError, setattr, entry, "amout", Decimal("9.75"))
    entry.amount = Decimal("9.75")
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").accounts
        == report.accounts
    )


def test_transaction_signature() -> None:
    with pytest.raises(TypeError):
        inspect.signature(BankTransaction).bind("id", Decimal(0), None, "debit")
    for required in ("fitid", "amount", "posted_date", "type"):
        field = inspect.signature(BankTransaction).parameters[required]
        assert field.kind == inspect.Parameter.KEYWORD_ONLY
        assert field.default == inspect.Parameter.empty


def test_diagnostics_do_not_retain_source_values() -> None:
    source = bank(date="PRIVATE-DATE").replace(
        "<BANKTRANLIST>", "<BANKTRANLIST><DTSTART>PRIVATE-START</DTSTART>"
    )
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert [
        d.message
        for d in report.diagnostics
        if d.code == "INVALID_DATE" and d.action == "repaired"
    ] == ["Invalid dtstart"]
    (issue,) = [d for d in report.diagnostics if d.action == "discarded"]
    assert (issue.path, issue.entry_index, issue.message) == (
        ("STMTTRN", "DTPOSTED"),
        0,
        "Invalid dtposted",
    )


def test_io_paths_and_streams(tmp_path: Path) -> None:
    report = load(str(FIXTURES / "checking.ofx"), mode="compatible")
    buffer = BytesIO()
    dump(report, buffer, mode="compatible")
    buffer.seek(3)
    assert load(buffer, mode="compatible") == report
    assert buffer.tell() == 3
    path = tmp_path / "written.ofx"
    dump(report, str(path), mode="compatible")
    assert path.read_bytes() == buffer.getvalue()
    assert load(path, mode="compatible") == report


def test_signon_without_institution() -> None:
    report = loads(
        "<OFX><SONRS><STATUS><CODE>0</CODE></STATUS></SONRS></OFX>", mode="compatible"
    )
    assert report.signon is not None
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").signon
        == report.signon
    )
