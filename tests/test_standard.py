from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    AccountKind,
    BankAccount,
    BankStatement,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    SerializationError,
    ValidationError,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit.editor import Editor

from .support import FIXTURES

SGML = (
    "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\n"
    "ENCODING:UTF-8\r\nCHARSET:NONE\r\nCOMPRESSION:NONE\r\n"
    "OLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n"
)
DECL = '<?xml version="1.0" encoding="UTF-8"?>'
PI = '<?OFX OFXHEADER="200" VERSION="230" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>'
STATUS = "<STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
SIGNON = (
    f"<SIGNONMSGSRSV1><SONRS>{STATUS}<DTSERVER>20260404</DTSERVER>"
    "<LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>"
)
ENTRY = (
    "<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260402123456.123[-5:EST]</DTPOSTED>"
    "<TRNAMT>-1,25</TRNAMT><FITID>001</FITID><NAME>A &amp; B</NAME></STMTTRN>"
)
LEDGER = "<LEDGERBAL><BALAMT>0</BALAMT><DTASOF>20260403</DTASOF></LEDGERBAL>"
BANK = (
    f"<BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID>{STATUS}<STMTRS><CURDEF>USD</CURDEF>"
    "<BANKACCTFROM><BANKID>123456789</BANKID><ACCTID>01</ACCTID>"
    "<ACCTTYPE>CHECKING</ACCTTYPE><ACCTKEY>K</ACCTKEY></BANKACCTFROM>"
    f"<BANKTRANLIST><DTSTART>20260401</DTSTART><DTEND>20260403</DTEND>{ENTRY}</BANKTRANLIST>"
    f"{LEDGER}</STMTRS></STMTTRNRS></BANKMSGSRSV1>"
)
CARD = (
    f"<CREDITCARDMSGSRSV1><CCSTMTTRNRS><TRNUID>2</TRNUID>{STATUS}<CCSTMTRS>"
    "<CURDEF>USD</CURDEF><CCACCTFROM><ACCTID>02</ACCTID></CCACCTFROM>"
    f"<BANKTRANLIST><DTSTART>20260401</DTSTART><DTEND>20260403</DTEND>{ENTRY}</BANKTRANLIST>"
    f"{LEDGER}</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1>"
)
BODY = "<OFX>" + SIGNON + BANK + CARD + "</OFX>"
XML = DECL + PI + BODY


@pytest.mark.parametrize("version", ["102", "103", "160", "203", "211", "220", "230"])
def test_statement_versions(version: str, tmp_path: Path) -> None:
    header = (
        SGML.replace("102", version)
        if version.startswith("1")
        else DECL + PI.replace("230", version)
    )
    source = header + BODY
    report = loads(source)
    assert report.headers["VERSION"] == version
    assert report.headers["NEWFILEUID"] is None
    account, card = report.accounts
    assert isinstance(account, BankAccount)
    assert account.account_key == "K" and card.kind == AccountKind.CREDIT_CARD
    statement = account.statement
    assert isinstance(statement, BankStatement)
    (entry,) = statement.transactions
    assert entry.amount == Decimal("-1.25")
    assert (
        isinstance(entry.posted_date, datetime)
        and entry.posted_date.astimezone(UTC).hour == 17
    )
    buffer = BytesIO()
    dump(report, buffer)
    text = buffer.getvalue().decode()
    if version.startswith("2"):
        assert text.startswith(DECL + "\r\n" + PI.replace("230", version))
        assert ET.fromstring(text).findtext(".//NAME") == "A & B"
    else:
        assert text.startswith(header + "<OFX>") and "</NAME>" not in text
    assert load(buffer) == report
    editor = Editor.loads(source)
    editor.findall("stmttrn")[0].set_text("name", "Café & Tea")
    path = tmp_path / "edited.ofx"
    editor.save(path)
    assert Editor.load(path).findall("name")[0].text == "Café & Tea"
    assert load(path).headers == report.headers


@pytest.mark.parametrize(
    "header",
    [
        "",
        DECL,
        PI,
        PI + DECL,
        DECL + PI + PI,
        SGML + DECL + PI,
        DECL + PI.replace("200", "100"),
        DECL + PI.replace(' VERSION="230"', ""),
        DECL + PI.replace(' VERSION="230"', ' VERSION="230" VERSION="230"'),
        DECL + PI.replace("230", "999"),
        DECL + PI.replace("NONE", "TYPE1", 1),
        DECL + PI.replace('NEWFILEUID="NONE"', 'NEWFILEUID="+"'),
        SGML.replace("OFXSGML", "OFC"),
        SGML.rstrip(),
        SGML.replace("100", "100\r\nVERSION:102"),
        SGML.replace("CHARSET:NONE\r\n", ""),
        SGML.replace("102", "230"),
    ],
)
def test_invalid_envelope(header: str) -> None:
    with pytest.raises(ParseError):
        loads(header + BODY)


@pytest.mark.parametrize(
    "old,new",
    [
        (STATUS, ""),
        (SIGNON, ""),
        (LEDGER, ""),
        (BANK + CARD, CARD + BANK),
        (BANK, BANK + BANK),
        ("</FITID>", ""),
        ("DEBIT", "UNKNOWN"),
        ("20260401", "20260230"),
        ("[-5:EST]", "[+13]"),
        ("[-5:EST]", " [-5:EST]"),
        ("20260401", "202604010930"),
        ("20260401", "00000000"),
        (".123[", ".123456["),
        ("-1,25", "1,234.56"),
        ("-1,25", "1E3"),
        ("-1,25", "null"),
        ("-1,25", "9" * 33),
        ("USD", "BAD"),
        ("123456789", "1234567890"),
        ("INFO", "OK"),
        ("001", " "),
        ("A &amp; B", "A & B"),
        ("A &amp; B", "A" * 33),
        ("A &amp; B", "<MEMO>wrong</MEMO>"),
        ("<NAME>", "<UNKNOWN>1</UNKNOWN><NAME>"),
        ("<OFX>", "<OFX attr='1'>"),
        ("<OFX>", "<OFX>oops"),
        ("</FITID>", "</FITID><CORRECTACTION>DELETE</CORRECTACTION>"),
        (
            "</STMTTRN>",
            (
                "<CURRENCY><CURRATE>1</CURRATE><CURSYM>GBP</CURSYM></CURRENCY>"
                "<ORIGCURRENCY><CURRATE>1</CURRATE><CURSYM>GBP</CURSYM></ORIGCURRENCY></STMTTRN>"
            ),
        ),
        (ENTRY, ENTRY + ENTRY),
    ],
)
def test_invalid_xml_statement(old: str, new: str) -> None:
    source = XML.replace(old, new, 1)
    assert source != XML
    with pytest.raises(ParseError):
        loads(source)
    with pytest.raises(ParseError):
        Editor.loads(source)


def test_compatibility_is_explicit() -> None:
    sample = FIXTURES / "anzcc.ofx"
    with pytest.raises(ParseError):
        load(sample)
    assert load(sample, mode="compatible").accounts
    with pytest.raises(ParseError):
        dumps(loads("<OFX/>", mode="compatible"))
    assert loads("<OFX/>", mode="compatible").accounts == []


def test_legacy_mixed_end_tags_and_unknown_extension() -> None:
    source = SGML + BODY.replace("</FITID>", "", 1).replace(
        "<NAME>", "<PRIVATE><NAME>Ignore</NAME></PRIVATE><NAME>", 1
    )
    assert loads(source) == loads(SGML + BODY)


def test_legacy_extensions_are_excluded_from_cross_field_checks() -> None:
    newer = "<LOANPMTINFO><PRINAMT>invalid</PRINAMT></LOANPMTINFO>"
    body = BODY.replace("<NAME>", newer + "<NAME>", 1)
    assert loads(SGML + body) == loads(SGML + BODY)
    with pytest.raises(ParseError):
        loads(DECL + PI + body)


@pytest.mark.parametrize("action", ["DELETE", "REPLACE"])
def test_corrections(action: str) -> None:
    correction = (
        f"<CORRECTFITID>old</CORRECTFITID><CORRECTACTION>{action}</CORRECTACTION>"
    )
    report = loads(
        XML.replace(
            "</FITID>",
            "</FITID>" + correction + "<SRVRTID>server</SRVRTID><PAYEEID>01</PAYEEID>",
        ).replace("</NAME>", "</NAME><EXTDNAME>Extended</EXTDNAME>")
    )
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    (entry,) = statement.transactions
    assert (entry.correction_fitid, entry.correct_action) == ("old", action)
    assert (entry.server_id, entry.payee_id, entry.extended_name) == (
        "server",
        "01",
        "Extended",
    )
    assert loads(dumps(report)) == report


def test_strict_output_order_and_exact_decimal() -> None:
    report = loads(XML)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].amount = Decimal("1E-8")
    report.accounts.reverse()
    text = dumps(report)
    assert "<TRNAMT>0.00000001</TRNAMT>" in text
    assert text.index("<BANKMSGSRSV1>") < text.index("<CREDITCARDMSGSRSV1>")
    assert report.accounts[0].kind == AccountKind.CREDIT_CARD


def test_writer_validates_before_replacing(tmp_path: Path) -> None:
    report = loads(XML)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    target = tmp_path / "existing.ofx"
    target.write_text("keep")
    statement.balance = Decimal("1E-31")
    assert ET.fromstring(dumps(report)).findtext(".//BALAMT") == "." + "0" * 30 + "1"
    for value in (
        Decimal("1E+999999"),
        Decimal("-1E-31"),
        Decimal("1E-32"),
        Decimal("1E-999999"),
    ):
        statement.balance = value
        with pytest.raises(SerializationError, match="Out-of-range BALAMT"):
            dump(report, target, overwrite=True)
        assert target.read_text() == "keep"
    statement.balance = None
    statement.balance_date = None
    with pytest.raises(ValidationError, match="STMTRS"):
        dump(report, target, overwrite=True)
    assert target.read_text() == "keep"
    editor = Editor.loads(XML)
    editor.findall("stmtrs")[0].remove(editor.findall("ledgerbal")[0])
    with pytest.raises(ValidationError, match="STMTRS"):
        editor.save(target, overwrite=True)
    assert target.read_text() == "keep"


def test_brokerage_is_checked() -> None:
    with pytest.raises(ParseError):
        loads(XML.replace(ENTRY, "<BUYMF/>"))
    report = load(FIXTURES / "fidelity.ofx")
    assert report.accounts[0].kind == AccountKind.INVESTMENT


PENDING = (
    "<BANKTRANLISTP><DTASOF>20260403</DTASOF><STMTTRNP><TRNTYPE>HOLD</TRNTYPE>"
    "<DTTRAN>20260402</DTTRAN><DTEXPIRE>20260404</DTEXPIRE><TRNAMT>9.25</TRNAMT>"
    "<REFNUM>23</REFNUM><NAME>Shop</NAME><EXTDNAME>Extended</EXTDNAME><MEMO>Pending</MEMO>"
    "<ORIGCURRENCY><CURRATE>1.05</CURRATE><CURSYM>EUR</CURSYM></ORIGCURRENCY>"
    "</STMTTRNP></BANKTRANLISTP>"
)


def test_pending_transactions_are_separate() -> None:
    source = XML.replace(LEDGER, PENDING + LEDGER)
    report = loads(source)
    for account in report.accounts:
        statement = account.statement
        assert isinstance(statement, BankStatement)
        assert len(statement.transactions) == 1
        (pending,) = statement.pending_transactions
        assert pending.type == "hold" and pending.amount == Decimal("9.25")
        assert pending.expiration_date and pending.expiration_date.day == 4
        assert pending.original_currency and pending.original_currency.symbol == "EUR"
    assert loads(dumps(report)) == report
    with pytest.raises(ParseError, match="DTEXPIRE"):
        loads(source.replace("HOLD", "POS"))
    with pytest.raises(ParseError, match="HOLD"):
        loads(XML.replace("DEBIT", "HOLD"))
    with pytest.raises(ParseError):
        loads(source.replace('VERSION="230"', 'VERSION="211"'))
    with pytest.raises(ParseError, match="pending"):
        loads(source.replace("<NAME>Shop</NAME>", ""), mode="compatible")


def test_loan_breakdown_and_escrow_total() -> None:
    loan = (
        "<LOANPMTINFO><PRINAMT>1.00</PRINAMT><INTAMT>0.15</INTAMT>"
        "<ESCRWAMT><ESCRWTOTAL>0.10</ESCRWTOTAL><ESCRWTAX>0.10</ESCRWTAX></ESCRWAMT></LOANPMTINFO>"
    )
    data = (
        XML.replace("CHECKING", "CREDITLINE")
        .replace("-1,25", "1.25")
        .replace("<FITID>", loan + "<FITID>", 1)
    )
    output = dumps(loads(data))
    assert "<ESCRWTAX>0.10</ESCRWTAX>" in output
    assert loads(output).accounts
    with pytest.raises(ParseError, match="TRNAMT"):
        loads(data.replace("0.15", "0.14"))


def test_actual_leap_second_in_local_time() -> None:
    data = XML.replace("20260402123456.123[-5:EST]", "20161231185960.123[-5:EST]")
    statement = loads(data).accounts[0].statement
    assert isinstance(statement, BankStatement)
    posted = statement.transactions[0].posted_date
    assert (
        isinstance(posted, datetime)
        and posted.astimezone(UTC).isoformat() == "2017-01-01T00:00:00.123000+00:00"
    )
    with pytest.raises(ParseError):
        loads(data.replace("185960", "175960"))


def test_invalid_date_precision_and_custom_formats() -> None:
    with pytest.raises(ValueError, match="compatible"):
        loads(XML, date_format="%d%m%Y")
    report = loads(XML)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement) and statement.end_date
    statement.end_date = datetime.combine(
        statement.end_date, datetime.min.time()
    ).replace(microsecond=1)
    with pytest.raises(ValueError, match="millisecond"):
        dumps(report)


def test_multiple_account_services_in_one_listing() -> None:
    services = (
        "<SIGNUPMSGSRSV1><ACCTINFOTRNRS><TRNUID>1</TRNUID>"
        + STATUS
        + "<ACCTINFORS><DTACCTUP>20260101</DTACCTUP><ACCTINFO><DESC>Mine</DESC>"
        "<CCACCTINFO><CCACCTFROM><ACCTID>1</ACCTID></CCACCTFROM>"
        "<SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST><SVCSTATUS>ACTIVE</SVCSTATUS></CCACCTINFO>"
        "<BANKACCTINFO><BANKACCTFROM><BANKID>123</BANKID><ACCTID>2</ACCTID><ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM>"
        "<SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST><SVCSTATUS>ACTIVE</SVCSTATUS></BANKACCTINFO>"
        "</ACCTINFO></ACCTINFORS></ACCTINFOTRNRS></SIGNUPMSGSRSV1>"
    )
    accounts = loads(XML.replace(BANK + CARD, services)).accounts
    assert [(a.account_id, a.description) for a in accounts] == [
        ("1", "Mine"),
        ("2", "Mine"),
    ]


def test_xml_byte_encoding_and_markup() -> None:
    with pytest.raises(ParseError, match="encoding"):
        loads(XML.encode("utf-16"))
    assert loads(XML.encode("utf-8-sig")) == loads(
        XML.replace("UTF-8", "UTF-16").encode("utf-16")
    )
    assert loads(XML.replace(' encoding="UTF-8"', "").encode()) == loads(XML)
    assert loads(XML.replace("A &amp; B", "<![CDATA[<?OFX marker?>]]>")).accounts
    for source in (
        XML.replace("TRNAMT", "trnamt"),
        XML.replace("<OFX>", "<!DOCTYPE OFX><OFX>"),
        XML.replace("OFX>", "OTHER>"),
        SGML,
    ):
        with pytest.raises(ParseError):
            loads(source)


def test_strict_output_is_compatible_with_tolerant_reader() -> None:
    report = loads(XML)
    text = dumps(report)
    assert loads(text, mode="compatible") == report
    assert Editor.loads(text, mode="compatible").findall("name")[0].text == "A & B"
    assert "<NAME>A &amp; B" in Editor.loads(text).dumps()
    for key, value in [("DATA", "OFXSGML"), ("NEWFILEUID", 'bad"key')]:
        report = loads(XML)
        report.headers[key] = value
        with pytest.raises(ValueError):
            dumps(report, mode="compatible")


def test_invalid_correction_and_missing_amount_in_compatibility_mode() -> None:
    with pytest.raises(ParseError, match="correction"):
        loads(
            XML.replace("<FITID>", "<CORRECTACTION>DELETE</CORRECTACTION><FITID>"),
            mode="compatible",
        )
    with pytest.raises(ParseError, match="Amount"):
        loads(XML.replace("<TRNAMT>-1,25</TRNAMT>", ""), mode="compatible")


def test_empty_security_response() -> None:
    response = f"<SECLISTMSGSRSV1><SECLISTTRNRS><TRNUID>1</TRNUID>{STATUS}<SECLISTRS/></SECLISTTRNRS></SECLISTMSGSRSV1>"
    report = loads(XML.replace(BANK + CARD, response))
    assert report.securities == []
    assert "<SECLISTRS></SECLISTRS>" in dumps(report)


@pytest.mark.parametrize(
    "sample",
    [
        "bank_medium.ofx",
        "multiple_accounts.ofx",
        "multiple_accounts2.ofx",
        "signon_success.ofx",
        "error_message.ofx",
        "signon_success_no_message.ofx",
        "signon_fail.ofx",
    ],
)
def test_strict_fixture_roundtrip(sample: str) -> None:
    report = load(FIXTURES / sample)
    assert loads(dumps(report)) == report


def test_header_size_and_missing_root() -> None:
    with pytest.raises(ParseError, match="header size"):
        loads("A" * 65537 + "<OFX/>")
    with pytest.raises(ParseError, match="root"):
        loads("", mode="compatible")


def test_sgml_space_escape_and_literal_cdata() -> None:
    statement = (
        loads(SGML + BODY.replace("A &amp; B", "A&nbsp;B<![CDATA[&nbsp;]]>"))
        .accounts[0]
        .statement
    )
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "A\xa0B&nbsp;"


def test_investment_reversal() -> None:
    data = (
        DECL
        + PI
        + "<OFX>"
        + SIGNON
        + (
            f"<INVSTMTMSGSRSV1><INVSTMTTRNRS><TRNUID>1</TRNUID>{STATUS}"
            "<INVSTMTRS><DTASOF>20260201</DTASOF><CURDEF>USD</CURDEF><INVACCTFROM>"
            "<BROKERID>TEST</BROKERID><ACCTID>1</ACCTID></INVACCTFROM>"
            "<INVTRANLIST><DTSTART>20250101</DTSTART><DTEND>20260201</DTEND>"
            "<BUYSTOCK><INVBUY><INVTRAN><FITID>02</FITID><DTTRADE>20250102</DTTRADE>"
            "<REVERSALFITID>01</REVERSALFITID></INVTRAN><SECID><UNIQUEID>TEST</UNIQUEID>"
            "<UNIQUEIDTYPE>CUSIP</UNIQUEIDTYPE></SECID><UNITS>5</UNITS><UNITPRICE>2.00</UNITPRICE>"
            "<TOTAL>-10.00</TOTAL><SUBACCTSEC>CASH</SUBACCTSEC><SUBACCTFUND>CASH</SUBACCTFUND>"
            "</INVBUY><BUYTYPE>BUY</BUYTYPE></BUYSTOCK></INVTRANLIST></INVSTMTRS>"
            "</INVSTMTTRNRS></INVSTMTMSGSRSV1></OFX>"
        )
    )
    statement = loads(data).accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    (entry,) = statement.transactions
    assert isinstance(entry, InvestmentTransaction)
    assert entry.reversal_fitid == "01"
    for invalid in (
        data.replace("<BUYTYPE>BUY</BUYTYPE>", ""),
        data.replace("2.00", "-2.00"),
        data.replace("<DTTRADE>20250102</DTTRADE>", ""),
    ):
        with pytest.raises(ParseError):
            loads(invalid)


def test_editor_rejects_unmodeled_sgml_extensions_before_editing() -> None:
    source = SGML + BODY.replace("<NAME>", "<EXTRA>private</EXTRA><NAME>", 1)
    with pytest.raises(ParseError):
        Editor.loads(source)
    assert Editor.loads(source, mode="compatible").findall("extra")[0].text == "private"


def test_rules_cover_reachable_fields_for_each_version() -> None:
    from ofxkit._validation import rules as standard

    for version in ("102", "103", "160", "203", "211", "220", "230"):
        seen: set[str] = set()
        queued = {"OFX"}
        while queued:
            name = queued.pop()
            seen.add(name)
            if name in standard._tables()["children"]:
                _, allowed = standard._children(name, version)
                assert allowed, (version, name)
                queued.update(allowed - seen)
            else:
                assert standard._field(name, version), (version, name)


@pytest.mark.parametrize("tag", ["LEDGERBAL", "AVAILBAL"])
@pytest.mark.parametrize("statement_tag", ["STMTRS", "CCSTMTRS"])
def test_partial_balance_preserves_date(tag: str, statement_tag: str) -> None:
    from ofxkit import validate

    statement = BANK if statement_tag == "STMTRS" else CARD
    partial = LEDGER.replace("LEDGERBAL", tag).replace(">0<", "><")
    data = statement.replace(LEDGER, (LEDGER if tag == "AVAILBAL" else "") + partial)
    report = loads(DECL + PI + "<OFX>" + SIGNON + data + "</OFX>", mode="recover")
    assert [issue.tag for issue in report.diagnostics] == ["balamt"]
    wire = dumps(report, mode="compatible")
    balance = ET.fromstring(wire).find(f".//{statement_tag}/{tag}")
    assert balance is not None
    assert balance.findtext("DTASOF") == "20260403"
    assert balance.find("BALAMT") is None
    assert loads(wire, mode="recover").accounts == report.accounts
    assert not validate(report).valid
    with pytest.raises(ValidationError, match=tag):
        dumps(report)
