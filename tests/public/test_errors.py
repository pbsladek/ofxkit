import logging
import traceback

import pytest

import ofxkit as ofx
from ofxkit.exceptions import StructureError, UnsupportedVersionError
from tests.test_qfx import BID, DUPLICATE, QFX
from tests.test_standard import BODY, SGML, XML


def test_strict_errors_agree_across_entry_points() -> None:
    data = XML.replace("-1,25", "PRIVATE")
    result = ofx.validate_data(data)
    assert [issue.account_index for issue in result.errors] == [0, 1]
    issue = result.errors[0]
    assert "decimal" in issue.message and "32" in issue.message
    assert issue.path[-2:] == ("STMTTRN", "TRNAMT")
    for read in (ofx.loads, ofx.Editor.loads):
        with pytest.raises(ofx.ValidationError) as caught:
            read(data)
        error = caught.value
        assert error.diagnostics == result.diagnostics
        assert str(issue) in str(error)
        assert "account 0" in str(error) and "entry 0" in str(error)
        assert "1 more" in str(error) and "PRIVATE" not in str(error)
    with pytest.raises(ofx.ValidationError) as raised:
        result.raise_for_errors()
    assert str(raised.value) == str(caught.value)


@pytest.mark.parametrize(
    "before,after,expected",
    [
        ("20260402123456.123[-5:EST]", "20260230", "calendar"),
        ("20260402123456.123[-5:EST]", "202604021234", "YYYYMMDD"),
        ("DEBIT", "PRIVATE", "CREDIT"),
        ("<NAME>Café", "<NAME>" + "x" * 1000, "characters"),
        ("<FITID>0001</FITID>", "", "Missing required FITID"),
        ("</FITID>", "</FITID><FITID>PRIVATE</FITID>", "Repeated FITID"),
        ("</FITID>", "</FITID><CORRECTFITID>1</CORRECTFITID>", "CORRECTACTION"),
        ("</FITID>", "</FITID><PRIVATE>secret</PRIVATE>", "position"),
    ],
)
def test_actionable_strict_rule(before: str, after: str, expected: str) -> None:
    data = QFX.replace(before, after)
    (issue,) = ofx.validate_data(data, format="qfx").errors
    assert expected in issue.message
    assert (issue.account_index, issue.entry_index) == (0, 0)
    assert "PRIVATE" not in repr(issue) and "secret" not in repr(issue)


def test_header_failure_is_structured() -> None:
    data = (SGML + BODY).replace("VERSION:102", "VERSION:PRIVATE")
    with pytest.raises(UnsupportedVersionError) as caught:
        ofx.loads(data)
    (issue,) = caught.value.diagnostics
    assert issue.tag == "VERSION" and issue.code == "UNSUPPORTED_VERSION"
    assert "102" in issue.message and "230" not in issue.message
    assert "PRIVATE" not in repr(issue)
    assert ofx.validate_data(data).errors == (issue,)
    (missing,) = ofx.validate_data(data.replace("CHARSET:NONE\r\n", "")).errors
    assert "CHARSET" in missing.message


@pytest.mark.parametrize(
    "malformed", ["<NAME>PRIVATE & text</NAME>", "<NAME>PRIVATE</STMTTRN>"]
)
def test_xml_failure_has_source_location(malformed: str) -> None:
    data = XML.replace("<NAME>A &amp; B</NAME>", "\r\n" + malformed, 1)
    with pytest.raises(StructureError) as caught:
        ofx.loads(data)
    (issue,) = caught.value.diagnostics
    assert issue.line == 2 and issue.column is not None and issue.column > 1
    assert "line 2" in str(caught.value) and "PRIVATE" not in repr(issue)
    assert ofx.validate_data(data).errors == (issue,)


def test_compatible_failure_preserves_context() -> None:
    data = DUPLICATE.replace("-1.25", "PRIVATE", 1)
    with pytest.raises(ofx.ParseError) as caught:
        ofx.loads(data, format="qfx", mode="compatible")
    (issue,) = caught.value.diagnostics
    assert issue.code == "INVALID_TRANSACTION_AMOUNT"
    assert (issue.account_index, issue.entry_index) == (0, 0)
    assert issue.path == ("STMTTRN", "TRNAMT")
    assert "PRIVATE" not in str(caught.value)


def test_qfx_warning_survives_an_independent_failure() -> None:
    data = QFX.replace(BID, "").replace("-1.25", "PRIVATE")
    result = ofx.validate_data(data, format="qfx")
    assert [item.code for item in result.warnings] == ["MISSING_INSTITUTION_ID"]
    assert result.warnings[0].path[-1] == "INTU.BID"
    assert (
        ofx.loads(QFX.replace(BID, ""), format="qfx", mode="compatible").diagnostics
        == result.warnings
    )
    with pytest.raises(ofx.ValidationError) as caught:
        result.raise_for_errors()
    assert caught.value.code == "INVALID_TRANSACTION_AMOUNT"
    assert "TRNAMT" in str(caught.value) and "more" not in str(caught.value)


def test_debug_logs_are_opt_in_and_value_free(caplog: pytest.LogCaptureFixture) -> None:
    ofx.loads(XML)
    assert not caplog.records
    caplog.set_level(logging.DEBUG, logger="ofxkit")
    data = QFX.replace("-1.25", "PRIVATE")
    ofx.validate_data(data, format="qfx")
    assert "mode=strict" in caplog.text and "format=qfx" in caplog.text
    assert "INVALID_TRANSACTION_AMOUNT" in caplog.text
    ofx.loads(data, format="qfx", mode="recover")
    assert "discarded=1" in caplog.text
    ofx.dumps(ofx.loads(XML))
    assert "serialize" in caplog.text
    assert "PRIVATE" not in caplog.text and "DEMO" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize(
    "data",
    [
        QFX.replace("<CODE>0", "<CODE>PRIVATE"),
        QFX.replace("20260401", "PRIVATE"),
        QFX.replace("20260402123456.123[-5:EST]", "PRIVATE"),
    ],
)
def test_traceback_omits_rejected_values(data: str) -> None:
    with pytest.raises(ofx.ParseError) as caught:
        ofx.loads(data, format="qfx", mode="compatible", date_format="%d%m%y")
    assert "PRIVATE" not in "".join(traceback.format_exception(caught.value))


def test_exclusive_fields_and_misplaced_known_fields() -> None:
    data = QFX.replace("</NAME>", "</NAME><PAYEE/>")
    (exclusive,) = ofx.validate_data(data, format="qfx").errors
    assert "only one of NAME or PAYEE" in exclusive.message
    (misplaced,) = ofx.validate_data(
        data.replace("<PAYEE/>", "<LEDGERBAL/>"), format="qfx"
    ).errors
    assert misplaced.code == "UNEXPECTED_FIELD" and "LEDGERBAL" in misplaced.message
    (extension,) = ofx.validate_data(QFX).errors
    assert 'format="qfx"' in extension.message


def test_mismatched_tags_only_name_known_fields() -> None:
    data = QFX.replace("<NAME>Café &amp; Tea</NAME>", "<NAME>PRIVATE</SECRET>")
    (closing,) = ofx.validate_data(data, format="qfx").errors
    assert "Expected </NAME>" in closing.message
    assert (closing.line, closing.column) == (29, 14)
    (unknown,) = ofx.validate_data(
        data.replace("<NAME>", "<PRIVATE>"), format="qfx"
    ).errors
    assert "PRIVATE" not in repr(unknown) and "SECRET" not in repr(unknown)
    assert unknown.line == 29


def test_security_index_locates_the_rejected_record() -> None:
    from tests.test_investment_write import portfolio

    data = ofx.dumps(portfolio("230"))
    start = data.index("<DEBTINFO>")
    broken = data[:start] + data[start:].replace("<UNIQUEID>000001", "<UNIQUEID>", 1)
    (issue,) = ofx.validate_data(broken).errors
    assert issue.entry_index == 1 and issue.account_index is None
    assert issue.path[-3:] == ("SECINFO", "SECID", "UNIQUEID")
    assert "nonempty" in issue.message


def test_serialization_and_editor_diagnostics(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="ofxkit")
    report = ofx.loads(QFX.replace("-1.25", "PRIVATE"), mode="recover", format="qfx")
    with pytest.raises(ofx.SerializationError) as caught:
        ofx.dumps(report)
    assert caught.value.diagnostics == ofx.validate(report).errors
    assert "serialize failed" in caplog.text and "INCOMPLETE_REPORT" in caplog.text
    doc = ofx.Editor.loads(QFX, format="qfx")
    item = doc.find("STMTTRN")
    assert item is not None
    item.set_text("TRNAMT", "PRIVATE")
    (issue,) = doc.validate().errors
    assert issue.tag == "TRNAMT" and "PRIVATE" not in repr(issue)
    assert "editor.serialize failed" in caplog.text and "PRIVATE" not in caplog.text


def test_compatible_balance_failure_locates_account() -> None:
    data = XML.replace("<BALAMT>0", "<BALAMT>PRIVATE", 1)
    with pytest.raises(ofx.ParseError) as caught:
        ofx.loads(data, mode="compatible")
    (issue,) = caught.value.diagnostics
    assert (
        issue.tag == "BALAMT" and issue.account_index == 0 and issue.entry_index is None
    )


def test_missing_dates_on_large_statement() -> None:
    entry = QFX[QFX.index("<STMTTRN>") : QFX.index("</BANKTRANLIST>")]
    data = QFX.replace(entry, entry * 256).replace("<DTSTART>20260401</DTSTART>", "")
    (issue,) = ofx.validate_data(data, format="qfx").errors
    assert "Missing required DTSTART" in issue.message and issue.path[-2:] == (
        "BANKTRANLIST",
        "DTSTART",
    )


def test_truncated_xml_and_stray_closing_tag() -> None:
    (truncated,) = ofx.validate_data(XML.removesuffix("</OFX>")).errors
    assert "Missing closing tag" in truncated.message
    assert (truncated.line, truncated.column) == (1, len(XML) - len("</OFX>") + 1)
    (extra,) = ofx.validate_data(XML + "\n</PRIVATE>").errors
    assert "Unexpected closing tag" in extra.message and "PRIVATE" not in repr(extra)
    assert (extra.line, extra.column) == (2, 1)


def test_missing_investment_dates_with_mixed_trades() -> None:
    from tests.test_investment_write import portfolio

    data = ofx.dumps(portfolio("230"))
    start = data.index("<INVTRANLIST>")
    end = data.index("</INVTRANLIST>", start)
    data = data[:start] + "<INVTRANLIST><SELLMF/><BUYMF/>" + data[end:]
    (issue,) = ofx.validate_data(data).errors
    assert issue.tag == "INVTRANLIST"
    assert "Missing required DTSTART, DTEND" in issue.message
