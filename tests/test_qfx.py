from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    BankAccount,
    BankStatement,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    ParseMode,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit._codec import reader
from ofxkit.editor import Editor
from ofxkit.enums import WriteMode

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
    report = loads(DUPLICATE, format="qfx", mode="compatible")
    assert any(
        d.code == "DUPLICATE_FITID" and d.entry_index == 1 for d in report.diagnostics
    )
    assert loads(LEGACY, format="qfx", mode="compatible").diagnostics == ()


def test_null_is_not_a_monetary_zero() -> None:
    with pytest.raises(ParseError, match="Amount"):
        loads(bank(amount="null"), mode="compatible")
    report = loads(bank(amount="-null"), mode="recover")
    assert (
        report.accounts[0].statement and not report.accounts[0].statement.transactions
    )
    assert "INVALID_TRANSACTION_AMOUNT" in {d.code for d in report.diagnostics}


def test_zero_posted_date_has_a_diagnostic() -> None:
    report = loads(bank(date="00000000"), mode="compatible")
    assert "ZERO_DATE" in {d.code for d in report.diagnostics}


def test_vendor_subtree_cannot_supply_standard_fields() -> None:
    extra = "<INTU.EXTRA><NAME>hidden</NAME><INTU.BID>hidden</INTU.BID><TRNAMT>89</TRNAMT></INTU.EXTRA>"
    source = QFX.replace("<NAME>", extra + "<NAME>").replace(BID, extra + BID)
    report = loads(source, format="qfx", mode="compatible")
    assert report.signon and report.signon.intuit_id == "00010"
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "Café & Tea"
    assert dumps(report, mode="compatible").count("<INTU.EXTRA>") == 2


def test_ambiguous_identifiers() -> None:
    with pytest.raises(ParseError, match="INTU.BID"):
        loads(QFX.replace(BID, BID + BID), mode="compatible")


def test_institution_extension() -> None:
    source = QFX.replace("</FI>", "<INTU.TEST>value</INTU.TEST></FI>")
    report = loads(source, format="qfx", mode="compatible")
    assert (
        ET.fromstring(dumps(report, mode="compatible")).findtext(".//FI/INTU.TEST")
        == "value"
    )


def test_sgml_preserves_intuit_ids() -> None:
    report = loads(LEGACY)
    assert report.signon and report.signon.intuit_id == "00010"
    assert "<INTU.BID>00010" in dumps(report)


def test_qfx_profile(tmp_path: Path) -> None:
    report = loads(QFX, format="qfx")
    assert report.qfx.institution_id == "00010" and report.qfx.user_id == "placeholder"
    assert report.institution and report.institution.id == "001"
    assert report.diagnostics == ()
    out = BytesIO()
    dump(report, out, format="qfx")
    assert load(out, format="qfx") == report
    path = tmp_path / "test.qfx"
    Editor.load(out, format="qfx").save(path)
    assert load(path, format="qfx") == report
    with pytest.raises(ParseError):
        load(path)


@pytest.mark.parametrize(
    "source,code,reason",
    [
        (DUPLICATE, "DUPLICATE_FITID", "FITID"),
        (QFX.replace("-1.25", "null"), "INVALID_TRANSACTION_AMOUNT", "TRNAMT"),
        (
            QFX.replace("20260402123456.123[-5:EST]", "00000000"),
            "INVALID_DATE",
            "DTPOSTED",
        ),
        (QFX.replace(BID, BID + BID), "DUPLICATE_IDENTIFIER", "INTU.BID"),
        (QFX.replace(BID, "<UNKNOWN>bad</UNKNOWN>"), "UNEXPECTED_FIELD", "SONRS"),
        (LEGACY.replace("DEBIT", "invalid"), "INVALID_ENUM_VALUE", "TRNTYPE"),
    ],
    ids=["duplicate", "amount", "date", "institution", "unknown", "type"],
)
def test_qfx_still_validates(source: str, code: str, reason: str) -> None:
    with pytest.raises(ParseError, match=reason) as caught:
        loads(source, format="qfx")
    assert caught.value.code == code


def test_extension_order_identity_and_private_diagnostics() -> None:
    block = "<INTU.CUSTOM><NAME>private</NAME></INTU.CUSTOM>"
    data = (
        QFX.replace("<FID>", block + "<FID>")
        .replace(BID, "<INTU.START>1</INTU.START>" + BID)
        .replace("<NAME>Café", "<INTU.NOTE>private</INTU.NOTE><NAME>Café")
    )
    report = loads(data, format="qfx")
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
    text = dumps(report, format="qfx")
    assert text.index("<INTU.CUSTOM>") < text.index("<FID>")
    assert text.index("<INTU.START>") < text.index(BID)
    assert loads(text, format="qfx").qfx == report.qfx
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions.clear()
    assert "<INTU.NOTE>" not in dumps(report, format="qfx")


@pytest.mark.parametrize("version", ["102", "103", "160", "203", "211", "220", "230"])
def test_full_qfx_portfolio(version: str) -> None:
    report = portfolio(version)
    assert report.signon
    report.signon = replace(
        report.signon, intuit_id="00053", intuit_user_id="placeholder"
    )
    data = dumps(report, format="qfx")
    assert "<INTU.BID>00053" in data
    assert loads(data, format="qfx") == report
    assert loads(Editor.loads(data, format="qfx").dumps(), format="qfx") == report


@pytest.mark.parametrize("version", ["102", "230"])
def test_investment_extensions_follow_their_records(version: str) -> None:
    original = portfolio(version)
    assert original.signon
    original.signon = replace(original.signon, intuit_id="00053")
    source = dumps(original, format="qfx")
    for tag in ("BUYMF", "POSMF", "MFINFO", "INVBANKTRAN"):
        extra = f"<INTU.EXTRA><FITID>{tag}</FITID></INTU.EXTRA>"
        source = source.replace(f"<{tag}>", f"<{tag}>{extra}", 1)
    report = loads(source, format="qfx")
    assert report == original
    assert len(report.qfx.extensions) == 4
    statement = next(
        a.statement
        for a in report.accounts
        if isinstance(a.statement, InvestmentStatement)
    )
    statement.positions.reverse()
    report.securities.reverse()
    output = dumps(report, format="qfx")
    assert loads(output, format="qfx") == report
    for item in report.qfx.extensions:
        assert item.children[0].value == item.path[-1]
    assert loads(output, format="qfx").qfx == report.qfx


def test_qfx_requires_explicit_institution_id_before_export(tmp_path: Path) -> None:
    data = QFX.replace(BID, "")
    report = loads(data, format="qfx")
    assert report.qfx.institution_id is None
    assert [d.code for d in report.diagnostics] == ["MISSING_INSTITUTION_ID"]
    dest = tmp_path / "existing.qfx"
    dest.write_bytes(b"previous")
    with pytest.raises(ParseError, match="INTU.BID"):
        dump(report, dest, format="qfx", overwrite=True)
    assert dest.read_bytes() == b"previous"
    editor = Editor.loads(QFX, format="qfx")
    editor.findall("sonrs")[0].remove(editor.findall("INTU.BID")[0])
    with pytest.raises(ParseError, match="INTU.BID"):
        editor.save(dest, overwrite=True)
    assert dest.read_bytes() == b"previous"


def test_format_and_mode_selection() -> None:
    unknown: Any = "auto"
    with pytest.raises(ValueError):
        loads(QFX, format=unknown)
    with pytest.raises(ValueError):
        loads(QFX, mode=unknown)
    read_only: Any = "recover"
    with pytest.raises(ValueError):
        dumps(loads(QFX, format="qfx"), mode=read_only)
    with pytest.raises(ValueError):
        Editor(mode=read_only)
    assert loads(QFX, format="qfx", mode="compatible") == loads(QFX, format="qfx")


def test_compatibility_mislabeled_utf8_roundtrips() -> None:
    source = (
        LEGACY.replace("UTF-8", "USASCII")
        .replace("CHARSET:NONE", "CHARSET:1252")
        .replace("A &amp; B", "Café 東京")
    )
    report = loads(source.encode(), format="qfx", mode="compatible")
    assert "ENCODING_MISMATCH" in {i.code for i in report.diagnostics}
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "Café 東京"
    out = BytesIO()
    dump(report, out, format="qfx")
    assert b"ENCODING:UTF-8" in out.getvalue()
    assert loads(out.getvalue(), format="qfx").accounts == report.accounts


def test_compatibility_recovers_legacy_encoding_without_charset() -> None:
    source = LEGACY.replace("ENCODING:UTF-8\r\nCHARSET:NONE\r\n", "").replace(
        "A &amp; B", "Café"
    )
    report = loads(source.encode("cp1252"), format="qfx", mode="compatible")
    assert {"ENCODING_MISMATCH", "MISSING_HEADER"} <= {
        d.code for d in report.diagnostics
    }
    statement = report.accounts[0].statement
    assert (
        isinstance(statement, BankStatement)
        and statement.transactions[0].payee == "Café"
    )


def test_xml_recovery_diagnostics() -> None:
    source = " \n" + QFX.replace("Café &amp; Tea</NAME>", "Café & Tea").replace(
        "123456.123[-5:EST]", "1234[-5:EST]"
    )
    with pytest.raises(ParseError):
        loads(source, format="qfx")
    report = loads(source, format="qfx", mode="compatible")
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
        loads(QFX.replace("<FITID>", bad + "<FITID>"), format="qfx")


def test_qfx_rejects_unsupported_legacy_structures() -> None:
    with pytest.raises(ParseError):
        loads(LEGACY.replace("<FITID>", "<BAD>1</BAD><FITID>"), format="qfx")
    assert loads(LEGACY.replace("<FITID>", "<BAD>1</BAD><FITID>")).accounts


def test_editor_cannot_bypass_transaction_validation() -> None:
    editor = Editor.loads(QFX, format="qfx")
    editor.findall("stmttrn")[0].set_text("trnamt", "invalid")
    with pytest.raises(ParseError, match="TRNAMT"):
        editor.dumps()


def test_compatibility_refuses_undecodable_legacy_bytes() -> None:
    with pytest.raises(ParseError, match="encoding"):
        loads(b"OFXHEADER:100\n\n<OFX>\x81</OFX>", mode="compatible")


def test_retirement_and_savings_fixture() -> None:
    source = FIXTURES / "synthetic/retirement.qfx"
    report = load(source, format="qfx")
    assert not report.diagnostics
    assert load(source, format="qfx", mode="compatible").diagnostics == ()
    savings, plan = report.accounts
    assert isinstance(savings, BankAccount)
    assert savings.account_type == "SAVINGS"
    assert (
        isinstance(savings.statement, BankStatement)
        and savings.statement.currency == "EUR"
    )
    credit = savings.statement.transactions[0]
    assert credit.currency and credit.currency.rate == Decimal("0.95")
    assert isinstance(plan.statement, InvestmentStatement)
    trade = plan.statement.transactions[0]
    assert isinstance(trade, InvestmentTransaction) and trade.source_401k == "PRETAX"
    assert trade.fitid == credit.fitid == "001"
    output = dumps(report, format="qfx")
    assert ET.fromstring(output).findtext(".//INV401KBAL/PRETAX") == "10.00"
    assert loads(output, format="qfx") == report


def test_compatibility_index_after_discard() -> None:
    source = DUPLICATE.replace(
        "<STMTTRN>", "<STMTTRN><TRNAMT>null</TRNAMT></STMTTRN><STMTTRN>", 1
    )
    report = loads(source, format="qfx", mode="recover")
    assert [(i.code, i.account_index, i.entry_index) for i in report.diagnostics] == [
        ("INVALID_TRANSACTION_AMOUNT", 0, 0),
        ("DUPLICATE_FITID", 0, 2),
    ]


@pytest.mark.parametrize("field", ["FID", "INTU.BID", "INTU.USERID"])
def test_conflicting_ids(field: str) -> None:
    source = QFX.replace(f"</{field}>", f"</{field}><{field}>conflict</{field}>")
    for mode in (ParseMode.STRICT, ParseMode.COMPATIBLE, ParseMode.RECOVER):
        with pytest.raises(ParseError) as exc:
            loads(
                source,
                format="qfx",
                mode=mode,
            )
        assert "conflict" not in str(exc.value)


def test_correction_and_pending_in_qfx() -> None:
    source = QFX.replace(
        "</FITID>",
        "</FITID><CORRECTFITID>00</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>",
    ).replace("<LEDGERBAL>", PENDING + "<LEDGERBAL>")
    report = loads(source, format="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].correction_fitid == "00"
    assert len(statement.pending_transactions) == 1
    assert loads(dumps(report, format="qfx"), format="qfx") == report


@pytest.mark.parametrize(
    "source,code,reason",
    [
        (
            QFX.replace("<OFX>", "<!DOCTYPE OFX><OFX>"),
            "FORBIDDEN_DECLARATION",
            "declaration",
        ),
        (QFX.replace("UTF-8", "unicode_escape"), "INVALID_ENCODING", "encoding"),
        (QFX.replace("Café", "\x00"), "INVALID_CHARACTER", "Invalid character"),
    ],
    ids=["doctype", "codec", "null"],
)
def test_qfx_safety_limits(source: str, code: str, reason: str) -> None:
    for mode in ("strict", "compatible", "recover"):
        with pytest.raises(ParseError, match=reason) as caught:
            loads(source, format="qfx", mode=mode)
        assert caught.value.code == code
    for editor_mode in ("strict", "compatible"):
        with pytest.raises(ParseError, match=reason) as caught:
            Editor.loads(source, format="qfx", mode=editor_mode)
        assert caught.value.code == code


def test_qfx_metadata_is_not_an_ofx_field_source() -> None:
    source = QFX.replace(
        "<FITID>0001</FITID>", "<INTU.BLOCK><FITID>nested</FITID></INTU.BLOCK>"
    )
    with pytest.raises(ParseError, match="STMTTRN"):
        loads(source, format="qfx")
    with pytest.raises(ParseError, match="FIT"):
        loads(source, format="qfx", mode="compatible")


def test_repeated_extensions_stay_on_reordered_records() -> None:
    extra = "<INTU.EXTRA>one</INTU.EXTRA><INTU.EXTRA>two</INTU.EXTRA>"
    source = DUPLICATE.replace("<FITID>0001</FITID>", "<FITID>0002</FITID>" + extra, 1)
    report = loads(source, format="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions.reverse()
    output = dumps(report, format="qfx")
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
    report = loads(data, mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == expected
    assert "RECOVERED_MARKUP" in {issue.code for issue in report.diagnostics}
    assert loads(dumps(report, format="qfx"), format="qfx").accounts == report.accounts


def test_duplicated_sign_on_is_ambiguous() -> None:
    signon = QFX[QFX.index("<SONRS>") : QFX.index("</SONRS>") + 8]
    with pytest.raises(ParseError, match="sign-on"):
        loads(QFX.replace("</SONRS>", "</SONRS>" + signon), mode="compatible")


def test_bounded_character_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_INPUT_SIZE", 64)
    with pytest.raises(ParseError, match="size"):
        loads("<OFX>" + "&" * 40 + "</OFX>", mode="compatible")


def test_character_reference_with_comment() -> None:
    report = loads(
        QFX.replace("Café &amp; Tea", "Caf&#233;<!--ignored--> & Tea"),
        mode="compatible",
    )
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].payee == "Café & Tea"


def test_signon_metadata_is_not_inferred_from_extensions() -> None:
    report = loads(
        QFX.replace(BID, "<INTU.OTHER>" + BID + "</INTU.OTHER>"), format="qfx"
    )
    assert report.qfx.institution_id is None
    assert "MISSING_INSTITUTION_ID" in {i.code for i in report.diagnostics}
    with pytest.raises(ParseError, match="INTU.BID"):
        dumps(report, format="qfx")


def test_vendor_credentials_are_not_replayed() -> None:
    source = QFX.replace(
        BID, BID + "<INTU.EXTRA><USERPASS>private</USERPASS></INTU.EXTRA>"
    )
    for mode in (ParseMode.STRICT, ParseMode.COMPATIBLE, ParseMode.RECOVER):
        with pytest.raises(ParseError, match="credential"):
            loads(
                source,
                format="qfx",
                mode=mode,
            )


def test_nonstandard_header_repair_is_visible() -> None:
    for data in [
        LEGACY.replace("\r\n", ""),
        QFX.replace('VERSION="230"', "version=230"),
    ]:
        report = loads(data, mode="compatible")
        assert "NONSTANDARD_HEADER" in {issue.code for issue in report.diagnostics}


def test_header_duplicates_are_not_silently_overwritten() -> None:
    with pytest.raises(ParseError, match="duplicate"):
        loads(
            LEGACY.replace("VERSION:102", "VERSION:102\r\nVERSION:103"),
            mode="compatible",
        )


@pytest.mark.parametrize(
    "parent,extra,reason",
    [
        ("SONRS", "<INTU.USERID>other</INTU.USERID>", "INTU.USERID"),
        ("SONRS", "<INTU.BID>other</INTU.BID>", "INTU.BID"),
        ("FI", "<FID>other</FID>", "FID"),
        ("SONRS", "<FI><FID>other</FID></FI>", "institution"),
        ("SIGNONMSGSRSV1", "<SONRS><INTU.BID>other</INTU.BID></SONRS>", "sign-on"),
        (
            "STMTTRN",
            "<INTU.NOTE><EXTRA><USERPASS>other</USERPASS></EXTRA></INTU.NOTE>",
            "credential",
        ),
    ],
)
def test_compatible_editor_guards_qfx_before_and_after_edits(
    parent: str, extra: str, reason: str, tmp_path: Path
) -> None:
    original = Editor.loads(QFX, format="qfx", mode="compatible")
    path = tmp_path / "existing.qfx"
    original.save(path)
    before = path.read_bytes()
    assert load(path, format="qfx").qfx.institution_id == "00010"
    source = QFX.replace(f"</{parent}>", extra + f"</{parent}>", 1)
    assert source != QFX
    with pytest.raises(ParseError, match=reason) as error:
        Editor.loads(source, format="qfx", mode="compatible")
    assert "other" not in str(error.value)
    target = original.xml.find(f".//{parent}")
    assert target is not None
    inserted = ET.fromstring(extra)
    inserted.tag = inserted.tag.lower()
    target.append(inserted)
    assert not original.validate().valid
    with pytest.raises(ParseError, match=reason):
        original.save(path, overwrite=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("mode", [ParseMode.STRICT, ParseMode.COMPATIBLE])
@pytest.mark.parametrize("version", ["102", "103", "160"])
def test_same_extension_name_can_hold_text_and_children(
    version: str, mode: WriteMode
) -> None:
    extra = (
        "<INTU.EXTRA>first</INTU.EXTRA>"
        "<INTU.EXTRA><ITEM>second</ITEM><ITEM><NAME>third</NAME></ITEM></INTU.EXTRA>"
    )
    src = LEGACY.replace("VERSION:102", f"VERSION:{version}").replace(
        "</STMTTRN>", extra + "</STMTTRN>", 1
    )
    report = loads(src, format="qfx", mode=mode)
    first, second = report.qfx.extensions
    assert first.value == "first"
    assert second.children[0].value == "second"
    assert second.children[1].children[0].value == "third"
    editor = Editor.loads(src, format="qfx", mode=mode)
    for wire in (dumps(report, mode=mode), editor.dumps()):
        assert "<INTU.EXTRA>first</INTU.EXTRA>" in wire
        assert "<ITEM>second</ITEM>" in wire
        assert loads(wire, format="qfx").qfx == report.qfx


@pytest.mark.parametrize(
    "version,encoding,payee",
    [
        *(
            (v, enc, name)
            for v in ("102", "103", "160")
            for enc, name in (
                ("cp1252", "Café €"),
                ("iso-8859-1", "Crème"),
                ("utf-8", "東京"),
            )
        ),
        *(
            (v, enc, "東京 €")
            for v in ("203", "211", "220", "230")
            for enc in ("utf-8", "utf-8-sig", "utf-16", "utf-32")
        ),
    ],
)
def test_institution_and_vendor_text_survive_byte_encodings(
    version: str, encoding: str, payee: str
) -> None:
    from ofxkit import dump_bytes

    from .test_standard import DECL, PI

    if version.startswith("1"):
        header = SGML.replace("102", version)
        if encoding != "utf-8":
            charset = "1252" if encoding == "cp1252" else "ISO-8859-1"
            header = header.replace("UTF-8", "USASCII").replace(
                "CHARSET:NONE", "CHARSET:" + charset
            )
    else:
        header = DECL.replace(
            "UTF-8", encoding.removesuffix("-sig").upper()
        ) + PI.replace("230", version)
    fi = f"<FI><ORG>Demo {version}</ORG><FID>00{version}</FID></FI><INTU.BID>01{version}</INTU.BID>"
    body = BODY.replace("</SONRS>", fi + "</SONRS>").replace("A &amp; B", payee)
    body = body.replace(
        "</STMTTRN>", f"<INTU.EXTRA><NAME>{payee}</NAME></INTU.EXTRA></STMTTRN>", 1
    )
    data = (header + body).encode(encoding)
    report = load(BytesIO(data), format="qfx")
    assert report.source.encoding == encoding.replace("iso-8859-1", "iso8859-1")
    for wire in (dump_bytes(report), Editor.loads(data, format="qfx").dump_bytes()):
        result = loads(wire, format="qfx")
        assert result.institution and result.institution.id == "00" + version
        assert result.qfx.institution_id == "01" + version
        assert result.qfx.extensions[0].children[0].value == payee
        assert [e.payee for _, e in result.iter_transactions()] == [payee, payee]
    malformed = body.replace("</SONRS>", BID + "</SONRS>")
    with pytest.raises(ParseError, match="INTU.BID"):
        loads((header + malformed).encode(encoding), format="qfx")
