from io import BytesIO, StringIO
from pathlib import Path

import pytest

import ofxkit as ofx
from ofxkit.enums import Action, FileFormat, OfxVersion
from tests.test_qfx import BID, QFX
from tests.test_standard import BODY, SGML


def statement(fmt: FileFormat) -> str:
    if fmt == FileFormat.QFX:
        return QFX
    return QFX.replace(BID, "").replace("<INTU.USERID>placeholder</INTU.USERID>", "")


@pytest.mark.parametrize("fmt", FileFormat)
@pytest.mark.parametrize(
    "before,after,code,field",
    [
        ("-1.25", "PRIVATE", "INVALID_TRANSACTION_AMOUNT", "TRNAMT"),
        ("20260402123456.123[-5:EST]", "PRIVATE", "INVALID_DATE", "DTPOSTED"),
        ("<FITID>0001</FITID>", "", "MISSING_TRANSACTION_ID", "FITID"),
        ("</FITID>", "</FITID><FITID>PRIVATE</FITID>", "DUPLICATE_FIELD", "FITID"),
        (
            "</FITID>",
            "</FITID><CORRECTFITID>PRIVATE</CORRECTFITID>",
            "INVALID_CORRECTION",
            "CORRECTACTION",
        ),
    ],
)
def test_entry_cause_survives_recovery(
    fmt: FileFormat, before: str, after: str, code: str, field: str
) -> None:
    data = statement(fmt).replace(before, after)
    result = ofx.validate_data(data, format=fmt)
    (issue,) = result.errors
    for read in (ofx.loads, ofx.Editor.loads):
        with pytest.raises(ofx.OfxError) as caught:
            read(data, format=fmt)
        assert caught.value.diagnostics == result.diagnostics
        assert caught.value.code == code
    with pytest.raises(ofx.ParseError) as caught_compatible:
        ofx.loads(data, mode="compatible", format=fmt)
    (compatible,) = caught_compatible.value.diagnostics
    report = ofx.loads(data, mode="recover", format=fmt)
    (lost,) = report.diagnostics
    assert report.discarded_count == 1
    for d in (issue, compatible, lost):
        assert d.code == code
        assert d.tag == field and d.path[-2:] == ("STMTTRN", field)
        assert (d.account_index, d.entry_index) == (0, 0)
        assert "PRIVATE" not in repr(d) and d.hint
        assert d.format is fmt and d.version is OfxVersion.V230
    assert issue.action is compatible.action is Action.REJECTED
    assert lost.action is Action.DISCARDED


@pytest.mark.parametrize("fmt", FileFormat)
def test_duplicate_header_consistent_for_streams_and_paths(
    fmt: FileFormat, tmp_path: Path
) -> None:
    data = SGML.replace("VERSION:102", "VERSION:102\r\nVERSION:102") + BODY
    path = tmp_path / "input"
    path.write_bytes(data.encode())
    expected = ofx.validate_data(data, format=fmt)
    (issue,) = expected.errors
    assert (
        issue.code == "DUPLICATE_HEADER" and issue.line == 4 and issue.tag == "VERSION"
    )
    assert expected == ofx.validate_data(data.encode(), format=fmt)
    for source in (path, BytesIO(data.encode()), StringIO(data)):
        assert ofx.validate(source, format=fmt) == expected
        for read in (ofx.load, ofx.Editor.load):
            with pytest.raises(ofx.ParseError) as caught:
                read(source, format=fmt)
            assert caught.value.diagnostics == expected.diagnostics


def test_collect_independent_qfx_errors() -> None:
    data = (
        QFX.replace(BID, BID + BID)
        .replace("-1.25", "PRIVATE")
        .replace("</FITID>", "</FITID>" + BID)
    )
    result = ofx.validate_data(data, format="qfx")
    assert [d.code for d in result.errors] == [
        "DUPLICATE_IDENTIFIER",
        "INVALID_TRANSACTION_AMOUNT",
        "MISPLACED_EXTENSION",
    ]
    assert result.errors[0].path[-2:] == ("SONRS", "INTU.BID")
    assert result.errors[-1].entry_index == 0 and result.errors[-1].account_index == 0
    assert "PRIVATE" not in repr(result)


@pytest.mark.parametrize("fmt", FileFormat)
@pytest.mark.parametrize(
    "before,after,code",
    [
        ("DEBIT", "PRIVATE", ofx.ErrorCode.INVALID_ENUM_VALUE),
        (
            "20260402123456.123[-5:EST]",
            "20260402123456.1234",
            ofx.ErrorCode.INVALID_DATE_PRECISION,
        ),
        ("[-5:EST]", "[+30]", ofx.ErrorCode.INVALID_TIMEZONE),
        ("<CODE>0", "<CODE>PRIVATE", ofx.ErrorCode.INVALID_INTEGER),
        ("<BALAMT>0.00", "<BALAMT>PRIVATE", ofx.ErrorCode.INVALID_DECIMAL),
        ("CHECKING", "PRIVATE", ofx.ErrorCode.INVALID_ACCOUNT_TYPE),
        ("Café &amp; Tea", "", ofx.ErrorCode.EMPTY_FIELD),
        ("Café &amp; Tea", "X" * 1000, ofx.ErrorCode.FIELD_TOO_LONG),
        ("DEBIT", "HOLD", ofx.ErrorCode.INVALID_PENDING_TRANSACTION),
        ("</FITID>", "</FITID><TRNAMT>2</TRNAMT>", ofx.ErrorCode.DUPLICATE_FIELD),
        (
            "</NAME>",
            "</NAME><CURRENCY><CURRATE>PRIVATE</CURRATE><CURSYM>USD</CURSYM></CURRENCY>",
            ofx.ErrorCode.INVALID_CURRENCY_RATE,
        ),
    ],
)
def test_common_strict_codes(
    fmt: FileFormat, before: str, after: str, code: ofx.ErrorCode
) -> None:
    data = statement(fmt).replace(before, after, 1)
    result = ofx.validate_data(data, format=fmt)
    (issue,) = result.errors
    assert issue.code is code and issue.category is code.category
    assert issue.hint == code.hint and "PRIVATE" not in repr(issue)
    assert result == ofx.validate(data.encode(), format=fmt)
    with pytest.raises(ofx.ValidationError) as caught:
        result.raise_for_errors()
    assert caught.value.code is code and caught.value.category is issue.category
    assert caught.value.hint == issue.hint


@pytest.mark.parametrize(
    "before,after,code",
    [
        ("SECURITY:NONE", "SECURITY:TYPE1", "UNSUPPORTED_SECURITY"),
        ("COMPRESSION:NONE", "COMPRESSION:PRIVATE", "UNSUPPORTED_COMPRESSION"),
        ("ENCODING:UTF-8", "ENCODING:PRIVATE", "INVALID_ENCODING"),
        ("DATA:OFXSGML", "DATA:PRIVATE", "INVALID_HEADER"),
        ("CHARSET:NONE\r\n", "", "MISSING_HEADER"),
    ],
)
def test_invalid_header_byte_text_parity(before: str, after: str, code: str) -> None:
    data = SGML.replace(before, after) + BODY
    result = ofx.validate_data(data)
    assert result == ofx.validate_data(data.encode())
    (issue,) = result.errors
    assert issue.code == code and issue.category is ofx.ErrorCategory.HEADER
    assert "PRIVATE" not in repr(issue)


@pytest.mark.parametrize(
    "replacement,code",
    [
        ("<INTU.BID/>", "INVALID_IDENTIFIER"),
        (BID + BID, "DUPLICATE_IDENTIFIER"),
        (BID + '<INTU.PRIVATE attr="secret"/>', "INVALID_EXTENSION"),
        (
            BID + "<INTU.PRIVATE><USERPASS>secret</USERPASS></INTU.PRIVATE>",
            "FORBIDDEN_CREDENTIAL",
        ),
    ],
)
def test_qfx_classification_in_reader_and_editor(replacement: str, code: str) -> None:
    data = QFX.replace(BID, replacement)
    for mode in ("strict", "compatible"):
        for read in (ofx.loads, ofx.Editor.loads):
            with pytest.raises(ofx.OfxError) as caught:
                read(data, format="qfx", mode=mode)
            assert caught.value.code == code
            assert "PRIVATE" not in repr(caught.value.diagnostics)
            assert "secret" not in str(caught.value)
    with pytest.raises(ofx.OfxError) as recovered:
        ofx.loads(data, format="qfx", mode="recover")
    assert recovered.value.code == code


def test_qfx_extension_warnings_and_strict_validation() -> None:
    data = QFX.replace("</NAME>", "</NAME>" + BID)
    report = ofx.loads(data, format="qfx", mode="compatible")
    doc = ofx.Editor.loads(data, format="qfx", mode="compatible")
    assert [d.code for d in doc.diagnostics] == [
        "MISPLACED_EXTENSION",
        "UNKNOWN_VENDOR_EXTENSION",
    ]
    assert report.diagnostics == doc.diagnostics
    assert doc.validate().errors == ofx.validate_data(data, format="qfx").errors
    assert ofx.validate(report).errors == doc.validate().errors


def test_qfx_limits_and_credential_priority() -> None:
    data = QFX.replace("</NAME>", "</NAME>" + BID * 110)
    result = ofx.validate_data(data, format="qfx")
    assert len(result.errors) == 100 and all(
        d.code == "MISPLACED_EXTENSION" for d in result.errors
    )
    data = data.replace(
        "</STMTTRN>", "<INTU.X><USERPASS>PRIVATE</USERPASS></INTU.X></STMTTRN>"
    )
    (issue,) = ofx.validate_data(data, format="qfx").errors
    assert issue.code == "FORBIDDEN_CREDENTIAL"


def test_structured_logging_omits_untrusted_names_and_values(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    import logging

    caplog.set_level(logging.DEBUG, logger="ofxkit")
    path = tmp_path / "PRIVATE_FILE"
    path.write_text(QFX.replace("</NAME>", '</NAME><INTU.PRIVATE key="secret"/>'))
    result = ofx.validate(path, format="qfx")
    (issue,) = result.errors
    assert issue.tag == "INTU.*" and issue.entry_index == 0
    record = caplog.records[-1]
    info = vars(record)["ofxkit"]
    assert (info["stage"], info["mode"], info["format"], info["version"]) == (
        "parse",
        "strict",
        "qfx",
        "230",
    )
    assert (info["account"], info["entry"], info["rejected"]) == (0, 0, 1)
    assert info["code"] == "INVALID_EXTENSION"
    for private in ("PRIVATE", "secret", "DEMO", "00010", "placeholder"):
        assert private not in repr((record.args, info, issue))
    (limit,) = ofx.validate_data(b"x" * 65537).errors
    assert (
        limit.code is ofx.ErrorCode.RESOURCE_LIMIT and limit.resource == "header_size"
    )
    assert "resource=header_size" in caplog.text


def test_early_export_errors_locate_original_account_and_entry() -> None:
    from decimal import Decimal

    from tests.test_standard import XML

    report = ofx.loads(XML)
    report.accounts.reverse()
    (bank,) = report.bank_accounts
    assert bank.statement
    trn = bank.statement.transactions[0]
    trn.amount = Decimal("NaN")
    (issue,) = ofx.validate(report).errors
    assert issue.code == "INVALID_TRANSACTION_AMOUNT" and issue.tag == "TRNAMT"
    assert (issue.account_index, issue.entry_index) == (1, 0)
    trn.amount = Decimal(1)
    trn.fitid = ""
    with pytest.raises(ofx.SerializationError) as caught:
        ofx.dumps(report)
    assert caught.value.code == "MISSING_TRANSACTION_ID"
    assert caught.value.diagnostics == ofx.validate(report).errors


def test_editor_accessors_use_the_same_field_codes() -> None:
    from decimal import Decimal

    doc = ofx.Editor.loads(QFX, format="qfx")
    trn = doc.find("STMTTRN")
    assert trn
    trn.set_text("TRNAMT", "PRIVATE")
    with pytest.raises(ofx.ParseError) as caught:
        trn.get_decimal("TRNAMT")
    (issue,) = caught.value.diagnostics
    assert (
        issue.tag == "TRNAMT"
        and issue.version is OfxVersion.V230
        and issue.format is FileFormat.QFX
    )
    assert issue.code == doc.validate().errors[0].code == "INVALID_TRANSACTION_AMOUNT"
    with pytest.raises(ofx.ParseError) as invalid:
        trn.set_decimal("TRNAMT", Decimal("Infinity"))
    assert invalid.value.code == issue.code
    trn.remove_field("FITID")
    with pytest.raises(ofx.ParseError) as missing:
        trn.require("FITID")
    assert missing.value.code == "MISSING_TRANSACTION_ID"


@pytest.mark.parametrize("version", OfxVersion)
@pytest.mark.parametrize("fmt", FileFormat)
def test_amount_diagnostics_for_all_wire_versions(
    version: OfxVersion, fmt: FileFormat
) -> None:
    from tests.test_standard import DECL, PI

    header = (
        DECL + PI.replace("230", version.value)
        if version.is_xml
        else SGML.replace("102", version.value)
    )
    body = BODY.replace("-1,25", "PRIVATE", 1)
    if fmt is FileFormat.QFX:
        body = body.replace("</SONRS>", BID + "</SONRS>")
    data = header + body
    invalid = ofx.validate_data(data, format=fmt)
    assert invalid == ofx.validate_data(data.encode(), format=fmt)
    (issue,) = invalid.errors
    assert issue.code is ofx.ErrorCode.INVALID_TRANSACTION_AMOUNT
    assert issue.format is fmt and issue.version is version
    assert (issue.tag, issue.account_index, issue.entry_index) == ("TRNAMT", 0, 0)
    assert ofx.validate_data(data.replace("PRIVATE", "1.25"), format=fmt).valid


def test_error_catalog() -> None:
    import re

    catalog = (Path(__file__).parents[2] / "docs/errors.md").read_text()
    rows = re.findall(
        r"^\| `([A-Z_]+)` \| (.+) \|$",
        catalog[catalog.index("## General") :],
        re.MULTILINE,
    )
    assert len(rows) == len(ofx.ErrorCode)
    for name, hint in rows:
        code = ofx.ErrorCode(name)
        assert code.name == name and code.hint == hint.replace("`", "")
        assert isinstance(code.category, ofx.ErrorCategory)
        section = catalog.split("## " + code.category.value.capitalize() + "\n", 1)[
            1
        ].split("\n## ", 1)[0]
        assert f"`{name}`" in section


def test_failed_encoding_has_one_failure_event(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    report = ofx.loads(SGML + BODY)
    report.headers.update(ENCODING="USASCII", CHARSET="1252")
    next(report.iter_transactions())[1].memo = "PRIVATE 🎵"
    caplog.set_level(logging.DEBUG, logger="ofxkit")
    (issue,) = ofx.validate(report).errors
    assert issue.format is FileFormat.OFX and issue.version is OfxVersion.V102
    assert issue.code is ofx.ErrorCode.INVALID_ENCODING
    (record,) = [r for r in caplog.records if r.name == "ofxkit"]
    assert (
        vars(record)["ofxkit"]["outcome"] == "failed"
        and "PRIVATE" not in record.getMessage()
    )


def test_cross_field_validation_and_empty_identifiers() -> None:
    data = QFX.replace(
        "</FITID>",
        "</FITID><CORRECTFITID>1</CORRECTFITID><CORRECTACTION>BAD</CORRECTACTION>",
    )
    (correction,) = ofx.validate_data(data, format="qfx").errors
    assert correction.code == "INVALID_CORRECTION" and correction.tag == "CORRECTACTION"
    data = QFX.replace("<FID>001", "<FID>")
    for mode in ("strict", "compatible"):
        for read in (ofx.loads, ofx.Editor.loads):
            with pytest.raises(ofx.OfxError) as caught:
                read(data, format="qfx", mode=mode)
            assert caught.value.code == "INVALID_IDENTIFIER"


def test_ambiguous_account_is_not_recoverable() -> None:
    source = QFX[
        QFX.index("<BANKACCTFROM>") : QFX.index("</BANKACCTFROM>")
        + len("</BANKACCTFROM>")
    ]
    data = QFX.replace(source, source + source)
    for mode in ("strict", "compatible", "recover"):
        with pytest.raises(ofx.OfxError) as caught:
            ofx.loads(data, format="qfx", mode=mode)
        (issue,) = caught.value.diagnostics
        assert issue.code == "AMBIGUOUS_ACCOUNT" and issue.account_index == 0
        assert issue.action is Action.REJECTED


def test_editor_depth_limit_is_classified() -> None:
    doc = ofx.Editor.loads(QFX, format="qfx")
    node = doc.find("STMTTRN")
    assert node
    for _ in range(64):
        node = node.add("ITEM")
    (issue,) = doc.validate().errors
    assert issue.code == "RESOURCE_LIMIT" and issue.resource == "depth"
