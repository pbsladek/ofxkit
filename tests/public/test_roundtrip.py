from copy import replace
from dataclasses import asdict
from inspect import signature
from typing import Any

import pytest

import ofxkit as ofx
from ofxkit.editor import Editor
from tests.test_qfx import QFX
from tests.test_standard import BANK, CARD, STATUS, XML


def test_copied_listing_keeps_both_accounts() -> None:
    info = "<CCACCTINFO><CCACCTFROM><ACCTID>1</ACCTID></CCACCTFROM><SUPTXDL>Y</SUPTXDL><XFERSRC>N</XFERSRC><XFERDEST>N</XFERDEST><SVCSTATUS>ACTIVE</SVCSTATUS></CCACCTINFO>"
    data = XML.replace(
        BANK + CARD,
        f"<SIGNUPMSGSRSV1><ACCTINFOTRNRS><TRNUID>1</TRNUID>{STATUS}<ACCTINFORS><DTACCTUP>20260101</DTACCTUP><ACCTINFO>{info}</ACCTINFO></ACCTINFORS></ACCTINFOTRNRS></SIGNUPMSGSRSV1>",
    )
    report = ofx.loads(data)
    original = report.accounts[0]
    assert isinstance(original, ofx.CreditCardAccount)
    report.accounts.append(replace(original, account_id="2"))
    for _ in range(2):
        assert ofx.loads(ofx.dumps(report)).accounts == report.accounts
        report.accounts.reverse()
    listing = report.accounts[1]
    assert isinstance(listing, ofx.CreditCardAccount)
    copied = replace(
        report, accounts=[replace(listing, response=replace(listing.response))]
    )
    assert ofx.loads(ofx.dumps(copied)).accounts == [listing]
    other = ofx.loads(data)
    other.accounts.append(listing)
    with pytest.raises(ofx.SerializationError, match="Missing account listing"):
        ofx.dumps(other)
    listing.statement = ofx.BankStatement()
    with pytest.raises(ofx.SerializationError, match="cannot contain a statement"):
        ofx.dumps(report)


def test_copy_preserves_unmodeled_fields() -> None:
    note = "<INTU.NOTE>demo</INTU.NOTE>"
    report = ofx.loads(QFX.replace("<NAME>", note + "<NAME>"), format="qfx")
    assert report.signon is not None
    copied = replace(report, signon=replace(report.signon, intuit_id="00002"))
    assert copied.qfx.institution_id == "00002"
    assert report.qfx.institution_id == "00010"
    assert copied.qfx.extensions == report.qfx.extensions
    statement = copied.accounts[0].statement
    assert isinstance(statement, ofx.BankStatement)
    entry = statement.transactions[0]
    statement.transactions.insert(0, replace(entry, fitid="0002", memo="Reviewed"))
    text = ofx.dumps(copied, format="qfx")
    assert text.count(note) == 2
    assert ofx.loads(text, format="qfx") == copied
    statement.transactions.remove(entry)
    assert ofx.dumps(copied, format="qfx").count(note) == 1


def test_reject_unsupported_transfer_destination() -> None:
    report = ofx.loads(XML)
    destination: Any = ofx.InvestmentAccount(account_id="9")
    entry = next(report.iter_transactions())[1]
    entry.account_to = destination
    with pytest.raises(ofx.SerializationError):
        ofx.dumps(report)


def test_discard_requires_acknowledgment() -> None:
    report = ofx.loads(QFX.replace("-1.25", "null"), format="qfx", mode="recover")
    assert not report.is_complete and report.discarded_count == 1
    with pytest.raises(ofx.SerializationError):
        ofx.dumps(report, format="qfx")
    assert "<STMTTRN>" not in ofx.dumps(report, format="qfx", allow_data_loss=True)


def test_private_state() -> None:
    report = ofx.loads(XML)
    assert "_source" not in signature(ofx.Report).parameters
    assert "_source" not in asdict(report)
    assert "_source" not in asdict(report.accounts[0])


def test_editor_reads_are_pure() -> None:
    document = Editor.loads(QFX, format="qfx")
    node = document.find("STMTTRN")
    assert node is not None
    assert not hasattr(node, "memo")
    assert node.get_text("MEMO") is None
    node.set_text("MEMO", "Reviewed")
    assert document.validate().valid
    assert "Reviewed" in document.dumps()


def test_editor_rejects_unrepresentable_markup() -> None:
    with pytest.raises(ofx.ParseError, match="attributes"):
        Editor.loads('<OFX bad="attr"/>', mode="compatible")
    document = Editor.loads(QFX, format="qfx")
    node = document.xml.find(".//NAME")
    assert node is not None
    node.tail = "unexpected"
    assert not document.validate().valid
    with pytest.raises(ofx.ParseError, match="Mixed OFX content"):
        document.dumps()
