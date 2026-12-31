from datetime import datetime
from decimal import Decimal

import pytest

from ofxkit import BankStatement, ParseError, dumps, loads
from ofxkit._codec import reader

from .support import bank


def test_normalized_inputs_skip_legacy_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_fallback(text: str) -> None:
        pytest.fail("Well-formed OFX should use the XML reader")

    monkeypatch.setattr(reader, "_legacy_tree", unexpected_fallback)
    report = loads(bank("<NAME>A &amp; B</NAME>"), mode="compatible")
    sgml = dumps(report, mode="compatible")
    assert loads(sgml, mode="compatible").accounts == report.accounts
    assert loads(sgml.encode(), mode="compatible").accounts == report.accounts


@pytest.mark.parametrize(
    "field,expected",
    [
        ("A & B", "A & B"),
        ("A&#128;B", "A€B"),
        ("A &copy; B", "A © B"),
        ("A\r\nB", "A\r\nB"),
        ("A\rB", "A\rB"),
        ("A<OTHER>ignore</OTHER>B", "AB"),
        ("<![CDATA[A & B]]><!--ignore-->C", "A & BC"),
    ],
)
def test_field_text_is_preserved(field: str, expected: str) -> None:
    statement = (
        loads(bank(f"<MEMO>{field}</MEMO>"), mode="compatible").accounts[0].statement
    )
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].memo == expected


def test_legacy_recovery_and_cdata() -> None:
    extra = "<NAME>A & B</NAME><MEMO><![CDATA[One < Two]]><!--ignore--></MEMO>"
    report = loads(bank(extra), mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    (entry,) = statement.transactions
    assert (entry.payee, entry.memo) == ("A & B", "One < Two")
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").accounts
        == report.accounts
    )
    duplicate = bank(extra + "<TRNAMT>2</TRNAMT>")
    with pytest.raises(ParseError, match="Ambiguous"):
        loads(duplicate, mode="compatible")
    report = loads(duplicate, mode="recover")
    recovered = report.accounts[0].statement
    assert recovered is not None and not recovered.transactions
    assert report.discarded_count == 1


def test_default_namespace_keeps_statement_fields() -> None:
    source = bank().replace("<OFX>", '<OFX xmlns="urn:ofx">')
    assert loads(source, mode="compatible") == loads(bank(), mode="compatible")


def test_legacy_parser_checks_recovered_depth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_DEPTH", 2)
    with pytest.raises(ParseError, match="depth"):
        loads("<OFX><A x='<'><A x='<'>&</A></A></OFX>", mode="recover")


@pytest.mark.parametrize("source", ["<OTHER/>", "<OFX><OFX/></OFX>"])
def test_xml_root_validation(source: str) -> None:
    with pytest.raises(ParseError, match="root"):
        loads(source, mode="compatible")


@pytest.mark.parametrize(
    "stamp", ["20240101240000", "20240101240000.000", "20240101235960"]
)
def test_reject_out_of_range_clock(stamp: str) -> None:
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date=stamp), mode="compatible")


def test_date_output_precision() -> None:
    report = loads(bank(date="00010102030405.000006"), mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    (txn,) = statement.transactions
    assert txn.posted_date == datetime(1, 1, 2, 3, 4, 5, 6)
    assert "<DTPOSTED>00010102030405.000006\r\n" in dumps(report, mode="compatible")
    txn.posted_date = datetime(2026, 1, 1, 0, 0, 0, 1000)
    assert "<DTPOSTED>20260101000000.001\r\n" in dumps(report, mode="compatible")


def test_large_sgml_preserves_transaction_order_and_total() -> None:
    count = 1000
    rows = "".join(
        f"<STMTTRN><DTPOSTED>20260302<TRNAMT>{i}.23<FITID>{i:04}</STMTTRN>"
        for i in range(count)
    )
    source = f"<OFX><STMTRS><BANKTRANLIST>{rows}</BANKTRANLIST></STMTRS></OFX>"
    report = loads(source, mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert [entry.fitid for entry in statement.transactions] == [
        f"{i:04}" for i in range(count)
    ]
    assert sum(entry.amount for entry in statement.transactions) == Decimal("499730.00")
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").accounts
        == report.accounts
    )
