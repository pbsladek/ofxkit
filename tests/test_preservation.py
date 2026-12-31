from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

import ofxkit
from ofxkit import BankStatement, ParseError, dumps, loads

from .test_standard import BODY, ENTRY, SGML, XML


def test_optional_fields_follow_the_edited_record() -> None:
    payee = (
        "<PAYEE><NAME>First</NAME><ADDR1>Example</ADDR1><CITY>Town</CITY>"
        "<STATE>CA</STATE><POSTALCODE>00000</POSTALCODE><PHONE>0</PHONE></PAYEE>"
    )
    entry = ENTRY.replace("<NAME>A &amp; B</NAME>", payee)
    extension = (
        "<OFXEXTENSION><OFXELEMENT><TAGNAME>TEST</TAGNAME>"
        "<TAGVALUE>Red &amp; Blue</TAGVALUE></OFXELEMENT></OFXEXTENSION>"
    )
    source = (
        XML.replace("<STMTRS>", extension + "<STMTRS>")
        .replace(ENTRY, entry + ENTRY.replace("001", "002"), 1)
        .replace("</STMTRS>", "<MKTGINFO>Example</MKTGINFO></STMTRS>")
    )
    report = loads(source)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    first, second = statement.transactions
    first.amount = Decimal("0.00")
    first.payee = "New & Updated"
    second.payee = None
    statement.transactions.reverse()
    output = dumps(report)
    assert loads(output) == report
    root = ET.fromstring(output)
    assert root.findtext(".//STMTRS/MKTGINFO") == "Example"
    assert root.findtext(".//OFXELEMENT/TAGVALUE") == "Red & Blue"
    two, one = root.findall(".//STMTRS/BANKTRANLIST/STMTTRN")
    assert two.find("NAME") is two.find("PAYEE") is None
    assert one.findtext("PAYEE/NAME") == first.payee
    assert one.findtext("PAYEE/ADDR1") == "Example"
    assert one.find("NAME") is None
    statement.transactions.remove(first)
    assert "<PAYEE>" not in dumps(report)


def test_qfx_mixed_closing_tags_and_extensions() -> None:
    data = SGML.replace("UTF-8", "USASCII").replace(
        "CHARSET:NONE", "CHARSET:1252"
    ) + BODY.replace("</SONRS>", "<INTU.BID>00123<INTU.USERID>DEMO</SONRS>").replace(
        "<NAME>A &amp; B</NAME>", "<NAME>Café<INTU.EXTRA>1", 1
    )
    report = loads(data.encode("cp1252"), mode="compatible")
    assert report.signon and report.signon.intuit_id == "00123"
    assert report.signon.intuit_user_id == "DEMO"
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "Café"
    text = dumps(report, mode="compatible")
    assert "<INTU.EXTRA>1" in text
    assert loads(text, mode="compatible") == report
    with pytest.raises(ParseError):
        dumps(report)


def test_qfx_xml_partial_instructions_and_vendor_metadata() -> None:
    from .test_standard import DECL

    source = (
        " \n"
        + DECL
        + '\n<?ofx ofxheader="200" version=230?>'
        + BODY.replace(
            "</SONRS>",
            "<INTU.BID>00020</INTU.BID><INTU.USERID>placeholder</INTU.USERID></SONRS>",
        ).replace(
            "</CCSTMTRS>",
            "<INTU.INFO><INTU.FIELD>extra</INTU.FIELD></INTU.INFO></CCSTMTRS>",
        )
    )
    with pytest.raises(ParseError):
        loads(source)
    report = loads(source, mode="compatible")
    assert report.headers["VERSION"] == "230"
    assert report.signon and report.signon.intuit_id == "00020"
    text = dumps(report, mode="compatible")
    assert "<INTU.FIELD>extra</INTU.FIELD>" in text
    assert loads(text, mode="compatible").accounts == report.accounts
    with pytest.raises(ParseError):
        loads(
            source.replace("version=230", "version=230 VERSION=203"), mode="compatible"
        )


def test_secure_signon_and_discarded_records() -> None:
    source = XML.replace("<LANGUAGE>", "<USERKEY>private</USERKEY><LANGUAGE>").replace(
        "</SONRS>",
        "<SESSCOOKIE>private</SESSCOOKIE><ACCESSKEY>private</ACCESSKEY></SONRS>",
    )
    result = dumps(loads(source))
    assert "private" not in result
    recovered = loads(XML.replace(ENTRY, ENTRY.replace("-1,25", "bad")), mode="recover")
    result = dumps(recovered, allow_data_loss=True)
    assert "<STMTTRN>" not in result
    assert "bad" not in result


def test_service_status_depends_on_service() -> None:
    from .test_standard import BANK, CARD, STATUS

    header = f"<SIGNUPMSGSRSV1><ACCTINFOTRNRS><TRNUID>1</TRNUID>{STATUS}<ACCTINFORS><DTACCTUP>20260101</DTACCTUP><ACCTINFO>"
    footer = "</ACCTINFO></ACCTINFORS></ACCTINFOTRNRS></SIGNUPMSGSRSV1>"
    card = "<CCACCTINFO><CCACCTFROM><ACCTID>1</ACCTID></CCACCTFROM><SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST><SVCSTATUS>REJECTED</SVCSTATUS></CCACCTINFO>"
    presentment = "<PRESACCTINFO><PRESACCTFROM><BILLPUB>Demo</BILLPUB><BILLERID>0</BILLERID><ACCTID>1</ACCTID></PRESACCTFROM><SVCSTATUS>REJECTED</SVCSTATUS></PRESACCTINFO>"
    for version in ("203", "211", "220", "230"):
        source = XML.replace('VERSION="230"', f'VERSION="{version}"')
        with pytest.raises(ParseError, match="SVCSTATUS"):
            loads(source.replace(BANK + CARD, header + card + footer))
        report = loads(source.replace(BANK + CARD, header + presentment + footer))
        assert "<SVCSTATUS>REJECTED</SVCSTATUS>" in dumps(report)


def test_legacy_alternate_fields() -> None:
    source = SGML.replace("102", "160") + BODY.replace("ACCTTYPE", "ACCTTYPE2").replace(
        "CHECKING", "CMA"
    ).replace("</STMTTRN>", "<MEMO2>original</MEMO2></STMTTRN>")
    report = loads(source)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].memo = "updated"
    result = dumps(report)
    assert "<ACCTTYPE2>CMA" in result and "<MEMO2>updated" in result
    assert loads(result) == report
    with pytest.raises(ParseError, match="ACCTTYPE"):
        loads(source.replace("ACCTTYPE2", "ACCTTYPE"))
    assert loads(source.replace("USD", "DEM")).accounts
    with pytest.raises(ParseError, match="CURDEF"):
        loads(XML.replace("USD", "DEM"))


def test_banking_qfx_metadata_and_timestamp() -> None:
    from .support import FIXTURES

    source = (FIXTURES / "synthetic/bank.qfx").read_bytes()
    with pytest.raises(ParseError):
        loads(source)
    report = loads(source, mode="compatible")
    assert report.signon and report.signon.intuit_id == "00010"
    assert report.signon.intuit_user_id == "placeholder"
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    entry = statement.transactions[0]
    assert entry.payee == "Café & Tea"
    entry.memo = "reviewed"
    text = dumps(report, mode="compatible")
    assert "20260402123456.123[-5:EST]" in text
    assert entry.posted_date
    entry.posted_date = entry.posted_date.replace(day=3)
    assert "<DTPOSTED>20260403123456.123[-5]" in dumps(report, mode="compatible")


def test_loan_remaining_payments_are_digits() -> None:
    from .test_standard import BANK, CARD, STATUS

    loan = (
        f"<SIGNUPMSGSRSV1><ACCTINFOTRNRS><TRNUID>1</TRNUID>{STATUS}<ACCTINFORS>"
        "<DTACCTUP>20260101</DTACCTUP><ACCTINFO><LOANACCTINFO>"
        "<LOANACCTFROM><LOANACCTID>01</LOANACCTID><LOANACCTTYPE>AUTO</LOANACCTTYPE></LOANACCTFROM>"
        "<LOANINITBAL>100</LOANINITBAL><LOANFREQ>MONTHLY</LOANFREQ><DTLOANSTART>20260101</DTLOANSTART>"
        "<PRINBAL><BALAMT>100</BALAMT><DTASOF>20260101</DTASOF></PRINBAL>"
        "<LOANIRATE><LOANINTRATE>0</LOANINTRATE><RATETYPE>FIXED</RATETYPE><DTASOF>20260101</DTASOF></LOANIRATE>"
        "<LOANPMT><PMTAMT>10</PMTAMT><DTPMTDUE>20260201</DTPMTDUE></LOANPMT>"
        "<LOANRMNPMTS>10</LOANRMNPMTS><SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST>"
        "<SVCSTATUS>ACTIVE</SVCSTATUS></LOANACCTINFO></ACCTINFO></ACCTINFORS></ACCTINFOTRNRS></SIGNUPMSGSRSV1>"
    )
    source = XML.replace(BANK + CARD, loan)
    assert "<LOANRMNPMTS>10</LOANRMNPMTS>" in dumps(loads(source))
    with pytest.raises(ParseError, match="LOANRMNPMTS"):
        loads(source.replace("10</LOANRMNPMTS>", "1O</LOANRMNPMTS>"))


@pytest.mark.parametrize(
    "markup",
    [
        '<INTU.NOTE attr="value"/>',
        "<INTU.NOTE>mixed<OTHER>value</OTHER></INTU.NOTE>",
        "<é/>",
    ],
)
def test_unsupported_vendor_markup_cannot_be_exported(markup: str) -> None:
    report = loads(XML.replace("</STMTRS>", markup + "</STMTRS>"), mode="compatible")
    with pytest.raises(ValueError):
        dumps(report, mode="compatible")


def test_wrapping_legacy_records_checks_output_depth() -> None:
    from ofxkit._codec.reader import MAX_DEPTH

    extra = "<EXTRA>" * (MAX_DEPTH - 2) + "value" + "</EXTRA>" * (MAX_DEPTH - 2)
    report = loads("<OFX><STMTRS>" + extra + "</STMTRS></OFX>", mode="compatible")
    with pytest.raises(ValueError, match="depth"):
        dumps(report, mode="compatible")


def test_preserve_repeated_image_details_and_pending_entries() -> None:
    from .test_standard import LEDGER, PENDING

    image = (
        "<IMAGEDATA><IMAGETYPE>TRANSACTION</IMAGETYPE><IMAGEREF>front</IMAGEREF>"
        "<IMAGEREFTYPE>OPAQUE</IMAGEREFTYPE><IMAGEDELAY>0</IMAGEDELAY></IMAGEDATA>"
    )
    source = XML.replace(
        "</STMTTRN>", image + image.replace("front", "back") + "</STMTTRN>", 1
    )
    source = source.replace(
        LEDGER, PENDING.replace("<ORIGCURRENCY>", image + "<ORIGCURRENCY>") + LEDGER, 1
    )
    report = loads(source)
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].memo = "updated"
    statement.pending_transactions[0].memo = "edited"
    data = dumps(report)
    assert loads(data) == report
    root = ET.fromstring(data)
    assert [e.text for e in root.findall(".//STMTTRN/IMAGEDATA/IMAGEREF")] == [
        "front",
        "back",
    ]
    assert root.findtext(".//STMTTRNP/IMAGEDATA/IMAGEREF") == "front"


def test_listing_edits_and_removal() -> None:
    from ofxkit import Report

    from .test_standard import BANK, CARD, STATUS

    response = f"<ACCTINFOTRNRS><TRNUID>1</TRNUID>{STATUS}"
    info = "<CCACCTINFO><CCACCTFROM><ACCTID>1</ACCTID></CCACCTFROM><SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST><SVCSTATUS>ACTIVE</SVCSTATUS></CCACCTINFO>"
    source = XML.replace(
        BANK + CARD,
        f"<SIGNUPMSGSRSV1>{response}</ACCTINFOTRNRS>{response}<ACCTINFORS><DTACCTUP>20260101</DTACCTUP><ACCTINFO>{info}{info}</ACCTINFO></ACCTINFORS></ACCTINFOTRNRS></SIGNUPMSGSRSV1>",
    )
    report = loads(source)
    report.accounts[0].description = "Changed"
    with pytest.raises(ValueError, match="description"):
        dumps(report)
    report.accounts.pop()
    assert loads(dumps(report)) == report
    with pytest.raises(ofxkit.SerializationError, match="listing"):
        dumps(Report(accounts=report.accounts))
    report.accounts.clear()
    assert "<ACCTINFO>" not in dumps(report)


def test_custom_date_is_converted_before_export() -> None:
    from .support import bank

    report = loads(bank(date="040126[-5]"), mode="compatible", date_format="%d%m%y")
    assert "<DTPOSTED>20260104000000.000[-5]" in dumps(report, mode="compatible")
