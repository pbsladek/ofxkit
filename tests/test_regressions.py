from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from io import BytesIO, StringIO
from pathlib import Path
from typing import BinaryIO, TextIO

import pytest

from ofxkit import (
    AccountKind,
    BankStatement,
    BankTransaction,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit._codec.dates import parse_date
from ofxkit.editor import Editor
from ofxkit.models import BankAccountRef

from .support import bank


def transaction(source: BinaryIO | TextIO) -> BankTransaction:
    statement = load(source, mode="compatible").accounts[0].statement
    assert isinstance(statement, BankStatement)
    return statement.transactions[0]


@pytest.mark.parametrize(
    "headers, codec",
    [
        ("\n\r\nOFXHEADER:100\r\nENCODING:USASCII\r\nCHARSET:1252\r\n", "cp1252"),
        (
            "OFXHEADER:100DATA:OFXSGMLVERSION:102SECURITY:NONEENCODING:USASCIICHARSET:1252COMPRESSION:NONEOLDFILEUID:NONENEWFILEUID:NONE",
            "cp1252",
        ),
        ("ENCODING:USASCII\nCHARSET:NONE\n\n", "cp1252"),
        ("ENCODING:NONE\nCHARSET:NONE\n\n", "utf-8"),
        ("ENCODING:USASCII\nCHARSET:8859-1\n", "iso-8859-1"),
        ('<?xml version="1.0" encoding="ISO-8859-1"?>', "iso-8859-1"),
        ('<?xml version="1.0" encoding="UTF-8"?><?OFX VERSION="203"?>', "utf-8-sig"),
        ("", "utf-8"),
        ("", "utf-16"),
        ("ENCODING:USASCII\nCHARSET:windows-1252\n", "cp1252"),
    ],
)
def test_statement_encodings(headers: str, codec: str) -> None:
    source = headers + bank("<NAME>Café</NAME>")
    assert transaction(BytesIO(source.encode(codec))).payee == "Café"


def test_unicode_text_and_cdata() -> None:
    source = "\ufeff\n<!-- ENCODING:UTF-8 -->" + bank(
        "<NAME><![CDATA[č <SHOP> & 東京]]></NAME>"
    )
    assert transaction(StringIO(source)).payee == "č <SHOP> & 東京"
    statement = loads(source, mode="compatible").accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "č <SHOP> & 東京"


def test_unsupported_encoding() -> None:
    with pytest.raises(ParseError, match="encoding"):
        load(BytesIO(b"ENCODING:bogus\n\n<OFX/>"))


def test_empty_tags() -> None:
    source = bank("<NAME/><MEMO /><DTAVAIL/><CHECKNUM/>").replace(
        "<OFX>", "<OFX><FI><ORG/><FID/></FI>"
    )
    report = load(StringIO(source), mode="compatible")
    account = report.accounts[0]
    assert report.institution is not None
    assert report.institution.id is report.institution.organization is None
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").institution
        == report.institution
    )
    assert isinstance(account.statement, BankStatement)
    (entry,) = account.statement.transactions
    assert entry.available_date is None
    assert entry.payee is entry.memo is entry.check_number is None


def test_transaction_fields() -> None:
    entry = transaction(
        StringIO(
            bank(
                "<DTUSER>20240331</DTUSER><DTAVAIL>20240402230000.123456[-4:EDT]</DTAVAIL>"
                "<CHKNUM>0003</CHKNUM><REFNUM>abc</REFNUM><SIC>5411</SIC>"
                "<CURRENCY><CURRATE>1.2345</CURRATE><CURSYM>CAD</CURSYM></CURRENCY>"
                "<BANKACCTTO><ACCTID>123</ACCTID><BANKID>987</BANKID></BANKACCTTO>"
            )
        )
    )
    assert entry.posted_date == date(2024, 4, 1)
    assert entry.user_date == date(2024, 3, 31)
    assert entry.available_date == datetime(2024, 4, 3, 3, 0, 0, 123456, tzinfo=UTC)
    assert entry.check_number == "0003"
    assert entry.reference_number == "abc"
    assert entry.merchant_category is not None and "Grocery" in entry.merchant_category
    assert entry.currency is not None
    assert entry.currency.symbol == "CAD"
    assert entry.currency.rate == Decimal("1.2345")
    assert entry.account_to is not None
    assert entry.account_to.account_id == "123"
    assert isinstance(entry.account_to, BankAccountRef)
    assert entry.account_to.routing_number == "987"


def test_destination_is_not_the_source() -> None:
    source = bank(
        "<CCACCTTO><ACCTID>987</ACCTID></CCACCTTO><CHECKNUM>1</CHECKNUM><CHKNUM>2</CHKNUM>"
    )
    account = load(StringIO(source), mode="compatible").accounts[0]
    assert account.account_id is None
    assert isinstance(account.statement, BankStatement)
    (entry,) = account.statement.transactions
    assert entry.account_to is not None
    assert entry.account_to.kind == AccountKind.CREDIT_CARD
    assert entry.account_to.account_id == "987"
    assert entry.check_number == "1"
    assert entry.available_date is None


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "1+2", ""])
def test_invalid_amounts(amount: str) -> None:
    with pytest.raises(ParseError, match="Amount"):
        transaction(StringIO(bank(amount=amount)))


def test_recover_bad_investment_without_losing_next_entry() -> None:
    source = "<OFX><INVSTMTRS><INVTRANLIST><BUYMF><UNITS>oops</BUYMF><BUYMF><UNITS>2</BUYMF></INVTRANLIST><INVPOSLIST><POSMF><UNITS>oops</POSMF><POSMF><UNITS>3</POSMF></INVPOSLIST></INVSTMTRS></OFX>"
    report = load(StringIO(source), mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert report.discarded_count == 2
    (trade,) = statement.transactions
    assert isinstance(trade, InvestmentTransaction) and trade.units == 2
    assert [p.units for p in statement.positions] == [3]


def test_custom_date_format_is_local_to_parse() -> None:
    account = load(
        StringIO(bank(date="310124")), mode="compatible", date_format="%d%m%y"
    ).accounts[0]
    assert isinstance(account.statement, BankStatement)
    assert account.statement.transactions[0].posted_date == date(2024, 1, 31)
    with pytest.raises(ValueError):
        parse_date("310124")


def test_bank_and_card_round_trip(tmp_path: Path) -> None:
    source = bank(
        "<NAME>A &amp; B &lt;Shop&gt;</NAME><DTAVAIL>20240402</DTAVAIL>",
        "9007199254740993.01",
    )
    card = "<CCSTMTRS><CCACCTFROM><ACCTID>003</CCACCTFROM><LEDGERBAL><BALAMT>0<DTASOF>20240403</LEDGERBAL></CCSTMTRS>"
    report = load(
        StringIO(source.replace("</OFX>", card + "</OFX>")), mode="compatible"
    )
    assert isinstance(report.accounts[0].statement, BankStatement)
    report.accounts[0].statement.transactions[0].fitid = "edited"
    path = tmp_path / "mixed.ofx"
    dump(report, path, mode="compatible", tabs=1)
    with path.open("rb") as stream:
        checking, credit = load(stream, mode="compatible").accounts
    assert isinstance(checking.statement, BankStatement)
    (entry,) = checking.statement.transactions
    assert entry.fitid == "edited"
    assert entry.payee == "A & B <Shop>"
    assert entry.amount == Decimal("9007199254740993.01")
    assert entry.available_date == date(2024, 4, 2)
    assert credit.kind == AccountKind.CREDIT_CARD
    assert credit.account_id == "003"
    assert isinstance(credit.statement, BankStatement)
    assert credit.statement.balance == 0


def test_utility_edit(tmp_path: Path) -> None:
    document = Editor.loads(bank("<NAME>Store</NAME>"), mode="compatible")
    document.findall("stmttrn")[0].set_text("name", "Café & Co")
    path = tmp_path / "edit.qfx"
    document.save(path)
    with path.open("rb") as stream:
        assert transaction(stream).payee == "Café & Co"


def test_position_restored_after_failed_parse() -> None:
    stream = BytesIO(b"<OFX><STMTRS><STMTTRN></STMTTRN></STMTRS></OFX>")
    stream.seek(3)
    with pytest.raises(ParseError):
        load(stream)
    assert stream.tell() == 3


def test_invalid_availability_date_in_recovery_mode() -> None:
    source = bank("<DTAVAIL>20240431</DTAVAIL>")
    with pytest.raises(ParseError, match="dtavail"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert not statement.transactions
    assert report.discarded_count == 1


def test_bad_investment_balances() -> None:
    source = "<OFX><INVSTMTRS><INVBAL><AVAILCASH>Infinity<BUYPOWER>10</INVBAL></INVSTMTRS></OFX>"
    with pytest.raises(ParseError, match="availcash"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert (
        len([d.message for d in report.diagnostics if d.code == "INVALID_FIELD"]) == 1
    )
    assert statement.available_cash is None
    assert statement.buy_power == 10


def test_investment_write_does_not_truncate_file(tmp_path: Path) -> None:
    report = loads("<OFX><INVSTMTRS></INVSTMTRS></OFX>", mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    statement.transactions.append(InvestmentTransaction(type="invalid"))
    path = tmp_path / "existing.ofx"
    path.write_bytes(b"original")
    with pytest.raises(ValueError, match="investment"):
        dump(report, path, mode="compatible")
    assert path.read_bytes() == b"original"


def test_response_ids_and_encoding(tmp_path: Path) -> None:
    source = (
        "ENCODING:USASCII\nCHARSET:1252\n\n<OFX>"
        "<STMTTRNRS><TRNUID>1<STMTRS><BANKACCTFROM><ACCTID>1</BANKACCTFROM></STMTRS></STMTTRNRS>"
        "<STMTTRNRS><TRNUID>2<STATUS><CODE>0<SEVERITY>INFO<MESSAGE>Café</STATUS><STMTRS>"
        "<BANKACCTFROM><ACCTID>2</BANKACCTFROM></STMTRS></STMTTRNRS></OFX>"
    )
    path = tmp_path / "multiple.qfx"
    dump(loads(source, mode="compatible"), path, mode="compatible")
    output = path.read_bytes().decode("cp1252")
    assert output.count("<MESSAGE>Café") == 1
    assert output.count("<TRNUID>1") == output.count("<TRNUID>2") == 1


def test_edit_live_xml_tree() -> None:
    document = Editor.load(
        BytesIO(bank("<NAME>Shop</NAME>").encode()), mode="compatible"
    )
    assert document.xml is not None
    name = document.xml.find(".//NAME")
    assert name is not None
    name.text = "New & Used"
    statement = loads(document.dumps(), mode="compatible").accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "New & Used"


@pytest.mark.parametrize(
    "date", ["202402301130", "202401012400", "202401011260", "202401010900[25:TZ]"]
)
def test_bad_minute_timestamps(date: str) -> None:
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date=date), mode="compatible")


def test_partial_statement_recovery() -> None:
    data = bank().replace(
        "<BANKTRANLIST>",
        "<BANKTRANLIST><DTSTART>invalid</DTSTART><DTEND>202404021545</DTEND>",
    )
    with pytest.raises(ParseError, match="dtstart"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.start_date is None
    assert statement.end_date == datetime(2024, 4, 2, 15, 45)
    assert [d.message for d in report.diagnostics if d.code == "INVALID_FIELD"] == [
        "Invalid dtstart"
    ]
    assert len(statement.transactions) == 1


def test_invalid_exchange_rate() -> None:
    data = bank("<CURRENCY><CURRATE>1,23.4</CURRATE><CURSYM>USD</CURSYM></CURRENCY>")
    with pytest.raises(ParseError, match="currency rate"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions == []
    assert report.discarded_count == 1


def test_empty_broker_id() -> None:
    data = "<OFX><INVSTMTRS><INVACCTFROM><BROKERID/><ACCTID>EXAMPLE</ACCTID></INVACCTFROM></INVSTMTRS></OFX>"
    with pytest.raises(ParseError, match="brokerid"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    account = report.accounts[0]
    assert account.account_id == "EXAMPLE"
    assert [d.message for d in report.diagnostics if d.code == "INVALID_FIELD"] == [
        "Empty brokerid"
    ]


def test_bad_signon_code() -> None:
    with pytest.raises(ParseError, match="status code"):
        loads(
            "<OFX><SONRS><STATUS><CODE>invalid</CODE></STATUS></SONRS></OFX>",
            mode="compatible",
        )


def test_invalid_position_date() -> None:
    data = "<OFX><INVSTMTRS><INVPOSLIST><POSMF><DTPRICEASOF>invalid</POSMF><POSMF><UNITS>4</POSMF></INVPOSLIST></INVSTMTRS></OFX>"
    with pytest.raises(ParseError, match="posmf"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert report.discarded_count == 1
    assert [p.units for p in statement.positions] == [4]


def test_decimal_overflow_with_traps_disabled() -> None:
    with localcontext() as context:
        context.traps[InvalidOperation] = False
        with pytest.raises(ParseError, match="Amount"):
            loads(bank(amount="1e99999999999999999999999999"), mode="compatible")
