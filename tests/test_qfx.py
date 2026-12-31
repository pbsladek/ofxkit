from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    Statement,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit.editor import Editor
from ofxkit.parser import reader

from .support import FIXTURES, bank
from .test_investment_write import portfolio
from .test_standard import BODY, PENDING, SGML

QFX = (FIXTURES / "synthetic/bank.qfx").read_text()
BID = "<INTU.BID>00010</INTU.BID>"
LEGACY = SGML + BODY.replace("</SONRS>", BID + "</SONRS>")
DUPLICATE = QFX.replace(
    "</BANKTRANLIST>",
    QFX[QFX.index("<STMTTRN>") : QFX.index("</BANKTRANLIST>")] + "</BANKTRANLIST>",
)


def test_compatibility_diagnostics() -> None:
    report = loads(DUPLICATE, strict=False)
    assert any(d.code == "DUPLICATE_FITID" and d.index == 1 for d in report.diagnostics)
    assert loads(LEGACY, strict=False).diagnostics == []


def test_null_is_not_a_monetary_zero() -> None:
    with pytest.raises(ParseError, match="Amount"):
        loads(bank(amount="null"), strict=False)
    report = loads(bank(amount="-null"), strict=False, fail_fast=False)
    assert (
        report.accounts[0].statement and not report.accounts[0].statement.transactions
    )
    assert "INVALID_TRANSACTION_AMOUNT" in {d.code for d in report.diagnostics}


def test_zero_posted_date_has_a_diagnostic() -> None:
    report = loads(bank(date="00000000"), strict=False)
    assert "ZERO_DATE" in {d.code for d in report.diagnostics}


def test_vendor_subtree_cannot_supply_standard_fields() -> None:
    extra = "<INTU.EXTRA><NAME>hidden</NAME><INTU.BID>hidden</INTU.BID><TRNAMT>89</TRNAMT></INTU.EXTRA>"
    source = QFX.replace("<NAME>", extra + "<NAME>").replace(BID, extra + BID)
    report = loads(source, strict=False)
    assert report.signon and report.signon.intuit_id == "00010"
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].payee == "Café & Tea"
    assert dumps(report, strict=False).count("<INTU.EXTRA>") == 2


def test_ambiguous_identifiers() -> None:
    with pytest.raises(ParseError, match="INTU.BID"):
        loads(QFX.replace(BID, BID + BID), strict=False)


def test_institution_extension() -> None:
    source = QFX.replace("</FI>", "<INTU.TEST>value</INTU.TEST></FI>")
    report = loads(source, strict=False)
    assert (
        ET.fromstring(dumps(report, strict=False)).findtext(".//FI/INTU.TEST")
        == "value"
    )


def test_sgml_preserves_intuit_ids() -> None:
    report = loads(LEGACY)
    assert report.signon and report.signon.intuit_id == "00010"
    assert "<INTU.BID>00010" in dumps(report)


def test_qfx_profile(tmp_path: Path) -> None:
    report = loads(QFX, profile="qfx")
    assert report.qfx.institution_id == "00010" and report.qfx.user_id == "placeholder"
    assert report.institution and report.institution.id == "001"
    assert report.diagnostics == []
    out = BytesIO()
    dump(report, out, profile="qfx")
    assert load(out, profile="qfx") == report
    path = tmp_path / "test.qfx"
    Editor(out, profile="qfx").write(path)
    assert load(path, profile="qfx") == report
    with pytest.raises(ParseError):
        load(path)


@pytest.mark.parametrize(
    "source",
    [
        DUPLICATE,
        QFX.replace("-1.25", "null"),
        QFX.replace("20260402123456.123[-5:EST]", "00000000"),
        QFX.replace(BID, BID + BID),
        QFX.replace(BID, "<UNKNOWN>bad</UNKNOWN>"),
        LEGACY.replace("DEBIT", "invalid"),
    ],
)
def test_qfx_still_validates(source: str) -> None:
    with pytest.raises(ParseError):
        loads(source, profile="qfx", fail_fast=False)


def test_extension_order_identity_and_private_diagnostics() -> None:
    block = "<INTU.CUSTOM><NAME>private</NAME></INTU.CUSTOM>"
    data = (
        QFX.replace("<FID>", block + "<FID>")
        .replace(BID, "<INTU.START>1</INTU.START>" + BID)
        .replace("<NAME>Café", "<INTU.NOTE>private</INTU.NOTE><NAME>Café")
    )
    report = loads(data, profile="qfx")
    assert [i.code for i in report.diagnostics] == ["UNKNOWN_VENDOR_EXTENSION"]
    first, second, third = report.qfx.extensions
    assert (
        first.path[-1] == "FI"
        and first.name == "INTU.CUSTOM"
        and first.children[0].value == "private"
    )
    assert second.path[-1] == "SONRS" and third.path[-1] == "STMTTRN"
    for obj in (
        report,
        report.qfx,
        report.signon,
        report.qfx.extensions,
        report.diagnostics,
    ):
        assert "private" not in repr(obj) and "00010" not in repr(obj)
    text = dumps(report, profile="qfx")
    assert text.index("<INTU.CUSTOM>") < text.index("<FID>")
    assert text.index("<INTU.START>") < text.index(BID)
    assert loads(text, profile="qfx").qfx == report.qfx
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.transactions.clear()
    assert "<INTU.NOTE>" not in dumps(report, profile="qfx")


@pytest.mark.parametrize("version", ["102", "103", "160", "203", "211", "220", "230"])
def test_full_qfx_portfolio(version: str) -> None:
    report = portfolio(version)
    assert report.signon
    report.signon = replace(
        report.signon, intuit_id="00053", intuit_user_id="placeholder"
    )
    data = dumps(report, profile="qfx")
    assert "<INTU.BID>00053" in data
    assert loads(data, profile="qfx") == report
    assert loads(str(Editor(data, profile="qfx")), profile="qfx") == report


@pytest.mark.parametrize("version", ["102", "230"])
def test_investment_extensions_follow_their_records(version: str) -> None:
    original = portfolio(version)
    assert original.signon
    original.signon = replace(original.signon, intuit_id="00053")
    source = dumps(original, profile="qfx")
    for tag in ("BUYMF", "POSMF", "MFINFO", "INVBANKTRAN"):
        extra = f"<INTU.EXTRA><FITID>{tag}</FITID></INTU.EXTRA>"
        source = source.replace(f"<{tag}>", f"<{tag}>{extra}", 1)
    report = loads(source, profile="qfx")
    assert report == original
    assert len(report.qfx.extensions) == 4
    statement = next(
        a.statement
        for a in report.accounts
        if isinstance(a.statement, InvestmentStatement)
    )
    statement.positions.reverse()
    report.securities.reverse()
    output = dumps(report, profile="qfx")
    assert loads(output, profile="qfx") == report
    for item in report.qfx.extensions:
        assert item.children[0].value == item.path[-1]
    assert loads(output, profile="qfx").qfx == report.qfx


def test_qfx_requires_explicit_institution_id_before_export(tmp_path: Path) -> None:
    data = QFX.replace(BID, "")
    report = loads(data, profile="qfx")
    assert report.qfx.institution_id is None
    assert [d.code for d in report.diagnostics] == ["MISSING_INSTITUTION_ID"]
    dest = tmp_path / "existing.qfx"
    dest.write_bytes(b"previous")
    with pytest.raises(ParseError, match="INTU.BID"):
        dump(report, dest, profile="qfx")
    assert dest.read_bytes() == b"previous"
    editor = Editor(QFX, profile="qfx")
    editor["sonrs"][0].del_tag("INTU.BID")
    with pytest.raises(ParseError, match="INTU.BID"):
        editor.write(dest)
    assert dest.read_bytes() == b"previous"


def test_profile_selection() -> None:
    unknown: Any = "auto"
    with pytest.raises(ValueError, match="profile"):
        loads(QFX, profile=unknown)
    with pytest.raises(ValueError, match="strict"):
        loads(QFX, strict=False, profile="qfx")
    with pytest.raises(ValueError, match="strict"):
        dumps(loads(QFX, profile="qfx"), strict=True, profile="ofx")
    with pytest.raises(ValueError, match="strict"):
        Editor(profile="compatibility", strict=False)
    assert loads(QFX, profile="compatibility") == loads(QFX, strict=False)


def test_compatibility_mislabeled_utf8_roundtrips() -> None:
    source = (
        LEGACY.replace("UTF-8", "USASCII")
        .replace("CHARSET:NONE", "CHARSET:1252")
        .replace("A &amp; B", "Café 東京")
    )
    report = loads(source.encode(), profile="compatibility")
    assert "ENCODING_MISMATCH" in {i.code for i in report.diagnostics}
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].payee == "Café 東京"
    out = BytesIO()
    dump(report, out, profile="qfx")
    assert b"ENCODING:UTF-8" in out.getvalue()
    assert loads(out.getvalue(), profile="qfx").accounts == report.accounts


def test_compatibility_recovers_legacy_encoding_without_charset() -> None:
    source = LEGACY.replace("ENCODING:UTF-8\r\nCHARSET:NONE\r\n", "").replace(
        "A &amp; B", "Café"
    )
    report = loads(source.encode("cp1252"), profile="compatibility")
    assert {"ENCODING_MISMATCH", "MISSING_HEADER"} <= {
        d.code for d in report.diagnostics
    }
    statement = report.accounts[0].statement
    assert (
        isinstance(statement, Statement) and statement.transactions[0].payee == "Café"
    )


def test_xml_recovery_diagnostics() -> None:
    source = " \n" + QFX.replace("Café &amp; Tea</NAME>", "Café & Tea").replace(
        "123456.123[-5:EST]", "1234[-5:EST]"
    )
    with pytest.raises(ParseError):
        loads(source, profile="qfx")
    report = loads(source, profile="compatibility")
    assert {
        "LEADING_WHITESPACE",
        "REPAIRED_END_TAG",
        "RECOVERED_MARKUP",
        "NONSTANDARD_DATE",
    } <= {i.code for i in report.diagnostics}
    assert "Café" not in repr(report.diagnostics)


@pytest.mark.parametrize(
    "bad",
    [
        '<INTU.TEST attr="value"/>',
        "<INTU.TEXT>before<FIELD>1</FIELD></INTU.TEXT>",
        "<INTU.BID>bad</INTU.BID>",
    ],
)
def test_reject_invalid_extension_in_transaction(bad: str) -> None:
    with pytest.raises(ParseError):
        loads(QFX.replace("<FITID>", bad + "<FITID>"), profile="qfx")


def test_qfx_rejects_unsupported_legacy_structures() -> None:
    with pytest.raises(ParseError):
        loads(LEGACY.replace("<FITID>", "<BAD>1</BAD><FITID>"), profile="qfx")
    assert loads(LEGACY.replace("<FITID>", "<BAD>1</BAD><FITID>")).accounts


def test_editor_cannot_bypass_transaction_validation() -> None:
    editor = Editor(QFX, profile="qfx")
    editor["stmttrn"][0].trnamt = "invalid"
    with pytest.raises(ParseError, match="TRNAMT"):
        str(editor)


def test_compatibility_refuses_undecodable_legacy_bytes() -> None:
    with pytest.raises(ParseError, match="encoding"):
        loads(b"OFXHEADER:100\n\n<OFX>\x81</OFX>", profile="compatibility")


def test_retirement_and_savings_fixture() -> None:
    source = FIXTURES / "synthetic/retirement.qfx"
    report = load(source, profile="qfx")
    assert not report.diagnostics
    assert load(source, profile="compatibility").diagnostics == []
    savings, plan = report.accounts
    assert savings.account_type == "SAVINGS"
    assert (
        isinstance(savings.statement, Statement) and savings.statement.currency == "EUR"
    )
    credit = savings.statement.transactions[0]
    assert credit.currency and credit.currency.rate == Decimal("0.95")
    assert isinstance(plan.statement, InvestmentStatement)
    trade = plan.statement.transactions[0]
    assert isinstance(trade, InvestmentTransaction) and trade.source_401k == "PRETAX"
    assert trade.id == credit.id == "001"
    output = dumps(report, profile="qfx")
    assert ET.fromstring(output).findtext(".//INV401KBAL/PRETAX") == "10.00"
    assert loads(output, profile="qfx") == report


def test_compatibility_index_after_discard() -> None:
    source = DUPLICATE.replace(
        "<STMTTRN>", "<STMTTRN><TRNAMT>null</TRNAMT></STMTTRN><STMTTRN>", 1
    )
    report = loads(source, profile="compatibility", fail_fast=False)
    assert [(i.code, i.account_index, i.index) for i in report.diagnostics] == [
        ("INVALID_TRANSACTION_AMOUNT", 0, 0),
        ("DUPLICATE_FITID", 0, 2),
    ]


@pytest.mark.parametrize("field", ["FID", "INTU.BID", "INTU.USERID"])
def test_conflicting_ids(field: str) -> None:
    source = QFX.replace(f"</{field}>", f"</{field}><{field}>conflict</{field}>")
    for profile in ("qfx", "compatibility"):
        with pytest.raises(ParseError) as exc:
            loads(source, profile=profile)
        assert "conflict" not in str(exc.value)


def test_correction_and_pending_in_qfx() -> None:
    source = QFX.replace(
        "</FITID>",
        "</FITID><CORRECTFITID>00</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>",
    ).replace("<LEDGERBAL>", PENDING + "<LEDGERBAL>")
    report = loads(source, profile="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].correct_fitid == "00"
    assert len(statement.pending_transactions) == 1
    assert loads(dumps(report, profile="qfx"), profile="qfx") == report


@pytest.mark.parametrize(
    "source",
    [
        QFX.replace("<OFX>", "<!DOCTYPE OFX><OFX>"),
        QFX.replace("UTF-8", "unicode_escape"),
        QFX.replace("Café", "\x00"),
    ],
)
def test_qfx_safety_limits(source: str) -> None:
    with pytest.raises(ParseError):
        loads(source, profile="qfx", fail_fast=False)
    with pytest.raises(ParseError):
        loads(source, profile="compatibility", fail_fast=False)


def test_qfx_metadata_is_not_an_ofx_field_source() -> None:
    source = QFX.replace(
        "<FITID>0001</FITID>", "<INTU.BLOCK><FITID>nested</FITID></INTU.BLOCK>"
    )
    with pytest.raises(ParseError, match="STMTTRN"):
        loads(source, profile="qfx")
    with pytest.raises(ParseError, match="FIT"):
        loads(source, profile="compatibility")


def test_repeated_extensions_stay_on_reordered_records() -> None:
    extra = "<INTU.EXTRA>one</INTU.EXTRA><INTU.EXTRA>two</INTU.EXTRA>"
    source = DUPLICATE.replace("<FITID>0001</FITID>", "<FITID>0002</FITID>" + extra, 1)
    report = loads(source, profile="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.transactions.reverse()
    output = dumps(report, profile="qfx")
    first, last = ET.fromstring(output).findall(".//STMTTRN")
    assert first.find("INTU.EXTRA") is None
    assert last.findtext("FITID") == "0002"
    assert [n.text for n in last.findall("INTU.EXTRA")] == ["one", "two"]


@pytest.mark.parametrize(
    "source,expected",
    [
        ("R&copy Shop", "R&copy Shop"),
        ("A &unknown; B", "A &unknown; B"),
        ("A &copy; B", "A © B"),
        ("A & B &amp; C", "A & B & C"),
        ("A & B <![CDATA[&copy;]]>", "A & B &copy;"),
    ],
)
def test_ampersands_are_not_html_shortcuts(source: str, expected: str) -> None:
    data = QFX.replace("Café &amp; Tea", source)
    report = loads(data, profile="compatibility")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].payee == expected
    assert "RECOVERED_MARKUP" in {issue.code for issue in report.diagnostics}
    assert (
        loads(dumps(report, profile="qfx"), profile="qfx").accounts == report.accounts
    )


def test_duplicated_sign_on_is_ambiguous() -> None:
    signon = QFX[QFX.index("<SONRS>") : QFX.index("</SONRS>") + 8]
    with pytest.raises(ParseError, match="sign-on"):
        loads(QFX.replace("</SONRS>", "</SONRS>" + signon), profile="compatibility")


def test_bounded_character_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_INPUT_SIZE", 64)
    with pytest.raises(ParseError, match="size"):
        loads("<OFX>" + "&" * 40 + "</OFX>", profile="compatibility")


def test_character_reference_with_comment() -> None:
    report = loads(
        QFX.replace("Café &amp; Tea", "Caf&#233;<!--ignored--> & Tea"),
        profile="compatibility",
    )
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].payee == "Café & Tea"


def test_signon_metadata_is_not_inferred_from_extensions() -> None:
    report = loads(
        QFX.replace(BID, "<INTU.OTHER>" + BID + "</INTU.OTHER>"), profile="qfx"
    )
    assert report.qfx.institution_id is None
    assert "MISSING_INSTITUTION_ID" in {i.code for i in report.diagnostics}
    with pytest.raises(ParseError, match="INTU.BID"):
        dumps(report, profile="qfx")


def test_vendor_credentials_are_not_replayed() -> None:
    source = QFX.replace(
        BID, BID + "<INTU.EXTRA><USERPASS>private</USERPASS></INTU.EXTRA>"
    )
    for profile in ("qfx", "compatibility"):
        with pytest.raises(ParseError, match="credential"):
            loads(source, profile=profile)


def test_nonstandard_header_repair_is_visible() -> None:
    for data in [
        LEGACY.replace("\r\n", ""),
        QFX.replace('VERSION="230"', "version=230"),
    ]:
        report = loads(data, profile="compatibility")
        assert "NONSTANDARD_HEADER" in {issue.code for issue in report.diagnostics}


def test_header_duplicates_are_not_silently_overwritten() -> None:
    with pytest.raises(ParseError, match="duplicate"):
        loads(
            LEGACY.replace("VERSION:102", "VERSION:102\r\nVERSION:103"),
            profile="compatibility",
        )
