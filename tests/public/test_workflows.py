from copy import replace
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from typing import Any

import pytest

import ofxkit as ofx
from tests.test_qfx import DUPLICATE, QFX
from tests.test_standard import XML


def test_import_history_cannot_be_cleared() -> None:
    report = ofx.loads(QFX.replace("-1.25", "null"), format="qfx", mode="recover")
    pytest.raises(AttributeError, setattr, report, "diagnostics", ())
    pytest.raises(AttributeError, setattr, report, "source", ofx.Report().source)
    pytest.raises(AttributeError, delattr, report, "source")
    pytest.raises(FrozenInstanceError, setattr, report.source, "diagnostics", ())
    pytest.raises(TypeError, replace, report, source=ofx.Report().source)
    assert report.source.discarded_count == 1
    copied = replace(report, accounts=report.accounts.copy())
    assert copied.source is report.source
    assert not copied.source.is_complete
    with pytest.raises(ofx.SerializationError):
        ofx.dump_bytes(copied)


def test_copy_and_reject_invalid_models() -> None:
    note = "<INTU.NOTE>demo</INTU.NOTE>"
    report = ofx.loads(QFX.replace("<NAME>", note + "<NAME>"), format="qfx")
    txn = next(report.iter_transactions())[1]
    wrong: Any = 1.0
    with pytest.raises(TypeError):
        replace(txn, amount=wrong)
    with pytest.raises(TypeError):
        txn.amount = wrong
    wrong = ofx.BankStatement()
    with pytest.raises(TypeError):
        ofx.InvestmentAccount(statement=wrong)
    copied = replace(report)
    statement = copied.accounts[0].statement
    assert isinstance(statement, ofx.BankStatement)
    statement.transactions[0] = replace(txn, memo="New")
    assert note in ofx.dumps(copied)


def test_remember_selected_format() -> None:
    report = ofx.loads(QFX, format="qfx")
    assert ofx.validate(report).valid
    assert not ofx.validate(report, format="ofx").valid
    assert ofx.loads(ofx.dump_bytes(report), format="qfx") == report
    assert report.source.format is ofx.FileFormat.QFX
    assert report.source.encoding == "utf-8"


def test_accumulate_independent_errors() -> None:
    result = ofx.validate_data(DUPLICATE.replace("-1.25", "BAD"), format="qfx")
    assert not result.valid and not result.warnings
    errors = [e for e in result.errors if e.tag == "TRNAMT"]
    assert [e.entry_index for e in errors] == [0, 1]
    assert all(e.account_index == 0 and "STMTTRN" in e.path for e in errors)
    assert "BAD" not in repr(errors)
    with pytest.raises(ofx.ValidationError):
        result.raise_for_errors()


def test_typed_headers() -> None:
    headers = ofx.Headers.for_version(ofx.OfxVersion.V230)
    assert (
        headers.is_xml
        and not headers.is_sgml
        and headers.version is ofx.OfxVersion.V230
    )
    assert ofx.Report(headers=headers).headers is headers
    report = ofx.loads(XML)
    assert report.headers.version is ofx.OfxVersion.V230
    report.headers = ofx.Headers.for_version(ofx.OfxVersion.V102)
    assert report.headers.is_sgml and report.source.version is ofx.OfxVersion.V230


def test_lookup() -> None:
    report = ofx.loads(DUPLICATE, mode="compatible", format="qfx")
    (account,) = report.bank_accounts
    assert report.find_accounts(account_id=account.account_id) == [account]
    assert account.identity.account_id == account.account_id
    assert account.statement
    assert len(account.statement.find_transactions(fitid="0001")) == 2


def test_local_time_and_precision() -> None:
    raw = "20260402233000.000[-5:EST]"
    report = ofx.loads(QFX.replace("20260402123456.123[-5:EST]", raw), format="qfx")
    account, entry = next(report.iter_transactions())
    assert isinstance(entry.posted_date, datetime)
    assert entry.posted_date.date() == date(2026, 4, 2)
    assert entry.posted_date.utcoffset() == timedelta(hours=-5)
    assert entry.posted_date.astimezone(UTC).day == 3
    assert account.statement and type(account.statement.start_date) is date
    out = ofx.dumps(report)
    assert raw in out and "<DTSTART>20260401</DTSTART>" in out


def test_editor_order_and_typed_values() -> None:
    doc = ofx.Editor.loads(QFX, format="qfx")
    item = doc.find("STMTTRN")
    assert item is not None
    item.set_text("DTUSER", "20260401")
    assert doc.validate().valid
    assert item.get_decimal("TRNAMT") == Decimal("-1.25")
    item.set_decimal("TRNAMT", Decimal("1.23"))
    assert item.require("TRNAMT").text == "1.23"
    assert item.get_datetime("DTUSER") == date(2026, 4, 1)
    item.remove_field("DTUSER")
    assert item.get_datetime("DTUSER") is None
    assert ofx.validate_data(doc.dump_bytes(), format="qfx").valid


def test_text_destination_is_rejected() -> None:
    dest: Any = StringIO()
    with pytest.raises(TypeError):
        ofx.dump(ofx.loads(XML), dest)
    assert dest.getvalue() == ""


@pytest.mark.parametrize("version", list(ofx.OfxVersion))
def test_headers_round_trip_by_version(version: ofx.OfxVersion) -> None:
    report = ofx.loads(XML)
    report.headers = ofx.Headers.for_version(version)
    assert report.headers.is_sgml != version.is_xml
    assert version.supports_pending == (version.value in {"220", "230"})
    assert report.headers.encoding == "UTF-8"
    assert report.headers.charset is None
    assert ofx.loads(ofx.dump_bytes(report)).headers == report.headers


def test_validation_preserves_caller_indices() -> None:
    report = ofx.loads(XML)
    report.accounts.reverse()
    (card,) = report.credit_card_accounts
    card.account_id = "01"
    assert report.find_accounts(account_id="01") == report.accounts
    assert report.find_accounts(account_id="01", kind=ofx.AccountKind.CREDIT_CARD) == [
        card
    ]
    assert card.identity != report.bank_accounts[0].identity
    assert not report.investment_accounts
    assert card.statement
    card.statement.transactions[0].type = "invalid"
    (error,) = ofx.validate(report).errors
    assert error.tag == "TRNTYPE"
    assert (error.account_index, error.entry_index) == (0, 0)
    assert error.path[-2:] == ("STMTTRN", "TRNTYPE")


def test_validation_limits_and_warnings() -> None:
    from tests.test_qfx import BID

    result = ofx.validate_data(QFX.replace(BID, ""), format="qfx")
    assert result.valid and not result.errors
    assert result.warnings[0].code == "MISSING_INSTITUTION_ID"
    result.raise_for_errors()
    entry = QFX[QFX.index("<STMTTRN>") : QFX.index("</BANKTRANLIST>")]
    data = QFX.replace(entry, entry.replace("-1.25", "invalid") * 101)
    errors = ofx.validate_data(data, format="qfx").errors
    assert len(errors) == 100 and errors[-1].entry_index == 99
    assert all(e.code == "INVALID_TRANSACTION_AMOUNT" for e in errors)


def test_order_error_and_strict_repair() -> None:
    misplaced = QFX.replace("</FITID>", "</FITID><DTUSER>20260401</DTUSER>")
    result = ofx.validate_data(misplaced, format="qfx")
    (error,) = result.errors
    assert error.code == "INVALID_FIELD_ORDER" and error.tag == "DTUSER"
    with pytest.raises(ofx.ValidationError) as raised:
        result.raise_for_errors()
    assert raised.value.diagnostics == result.diagnostics
    doc = ofx.Editor.loads(misplaced, format="qfx", mode="compatible")
    assert doc.validate().errors == result.errors
    entry = doc.find("STMTTRN")
    assert entry is not None
    entry.remove_field("dtuser")
    entry.set_datetime("dtuser", date(2026, 4, 1))
    assert doc.validate().valid
    assert doc.dumps().index("<DTUSER>") < doc.dumps().index("<TRNAMT>")


def test_editor_missing_and_invalid_fields() -> None:
    doc = ofx.Editor.loads(XML)
    entry = doc.find("STMTTRN")
    assert entry
    assert entry.get_decimal("absent") is None
    entry.remove_field("absent")
    with pytest.raises(ofx.ParseError, match="Missing"):
        entry.require("absent")
    entry.add("MEMO", "first")
    entry.add("MEMO", "second")
    with pytest.raises(ofx.ParseError, match="unique"):
        entry.remove_field("MEMO")
    entry.set_text("TRNAMT", "bad")
    with pytest.raises(ofx.ParseError, match="decimal"):
        entry.get_decimal("TRNAMT")
    wrong: Any = 1.25
    with pytest.raises(TypeError):
        entry.set_decimal("TRNAMT", wrong)
    entry.set_text("DTUSER", "invalid")
    with pytest.raises(ofx.ParseError, match="date"):
        entry.get_datetime("DTUSER")
    with pytest.raises(ofx.ParseError, match="scalar"):
        doc.get_datetime("SIGNONMSGSRSV1")
    with pytest.raises(ofx.ParseError, match="scalar"):
        doc.set_text("SIGNONMSGSRSV1", "x")


@pytest.mark.parametrize(
    "raw",
    [
        "20260402",
        "20260402000000",
        "20260402000000.000",
        "20260402233000.123[+5.5:IST]",
        "20161231185960.123[-5:EST]",
    ],
)
def test_wire_precision(raw: str) -> None:
    data = QFX.replace("20260402123456.123[-5:EST]", raw)
    assert f"<DTPOSTED>{raw}</DTPOSTED>" in ofx.dumps(ofx.loads(data, format="qfx"))
    doc = ofx.Editor.loads(data, format="qfx")
    entry = doc.find("STMTTRN")
    assert entry
    value = entry.get_datetime("DTPOSTED")
    assert value is not None
    entry.set_datetime("DTPOSTED", value)
    assert entry.get_text("DTPOSTED") == raw


def test_unrepresentable_offset() -> None:
    from datetime import timezone

    report = ofx.loads(XML)
    entry = next(report.iter_transactions())[1]
    entry.posted_date = datetime(2026, 1, 1, tzinfo=timezone(timedelta(seconds=1)))
    with pytest.raises(ofx.SerializationError, match="offset"):
        ofx.dumps(report)


def test_actual_binary_encoding() -> None:
    data = QFX.replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16")
    report = ofx.loads(data, format="qfx")
    assert report.source.encoding == "utf-16"
    assert ofx.dump_bytes(report).startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    assert report.source.encoding == "utf-16"


def test_financial_slots_accept_only_decimals() -> None:
    from ofxkit.models import Currency, Position, Security, SecurityId

    wrong: Any = 0.5
    with pytest.raises(TypeError, match="Decimal"):
        Currency(symbol="USD", rate=wrong)
    with pytest.raises(TypeError, match="Decimal"):
        Security(id=SecurityId(value="01"), strike_price=wrong)
    with pytest.raises(TypeError, match="Decimal"):
        ofx.InvestmentTransaction(type="buydebt", fees=wrong)
    position = Position(units=None)
    with pytest.raises(TypeError, match="Decimal"):
        position.units = wrong
    position.units = Decimal("0.5")
    assert position.units == Decimal("0.5")


def test_compatible_precision_and_explicit_export_mode() -> None:
    raw = "202604021234"
    data = QFX.replace("20260402123456.123[-5:EST]", raw)
    report = ofx.loads(data, mode="compatible", format="qfx")
    assert f"<DTPOSTED>{raw}</DTPOSTED>" in ofx.dumps(report, mode="compatible")
    assert "<DTPOSTED>20260402123400.000</DTPOSTED>" in ofx.dumps(report)
    report = ofx.loads(
        QFX.replace("20260402123456.123[-5:EST]", "02/04/26 12:34"),
        mode="compatible",
        format="qfx",
        date_format="%d/%m/%y %H:%M",
    )
    assert next(report.iter_transactions())[1].posted_date == datetime(
        2026, 4, 2, 12, 34
    )


def test_public_writer_and_validation_signatures() -> None:
    from inspect import signature

    for function in (ofx.dumps, ofx.dump_bytes, ofx.dump):
        params = signature(function).parameters
        assert params["mode"].default == "strict"
        assert params["format"].default is None
        assert params["allow_data_loss"].default is False
        assert params["format"].kind == params["format"].KEYWORD_ONLY
    assert signature(ofx.dump).parameters["overwrite"].default is False
    assert list(signature(ofx.validate_data).parameters) == ["data", "format"]
    assert list(signature(ofx.validate).parameters) == ["source", "format"]


def test_shared_identity_distinguishes_institutions() -> None:
    report = ofx.loads(QFX, format="qfx")
    left = report.bank_accounts[0]
    right = ofx.loads(QFX.replace("<FID>001", "<FID>002"), format="qfx").bank_accounts[
        0
    ]
    assert left.account_id == right.account_id
    assert len({left.identity, right.identity}) == 2
    assert replace(left).identity == left.identity
