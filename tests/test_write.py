from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pytest

from ofxkit import (
    BankStatement,
    FileFormat,
    ParseError,
    Report,
    dump,
    dumps,
    load,
    loads,
)

from .support import FIXTURES, open_file
from .test_standard import SGML


class TestOfxWrite(TestCase):
    def assert_round_trip(self, original: Report, parsed: Report) -> None:
        assert original.signon is not None and parsed.signon is not None
        self.assertEqual(original, parsed)
        self.assertEqual(original.signon, parsed.signon)
        self.assertEqual(original.accounts[0].account_id, parsed.accounts[0].account_id)
        before = original.accounts[0].statement
        after = parsed.accounts[0].statement
        assert isinstance(before, BankStatement) and isinstance(after, BankStatement)
        self.assertEqual(before.balance, after.balance)
        self.assertEqual(len(after.transactions), 3)
        self.assertEqual(
            before.transactions[0].posted_date, after.transactions[0].posted_date
        )
        for a, b in zip(before.transactions, after.transactions, strict=True):
            self.assertEqual(a, b)

    def test_write_investments(self) -> None:
        with open_file("fidelity.ofx") as f:
            ofx = load(f)
        text = dumps(ofx)
        self.assertIn("<INVSTMTRS>", text)
        self.assertEqual(loads(text), ofx)

    def test_dump_path(self) -> None:
        with open_file("checking.ofx") as f:
            ofx = load(f, mode="compatible")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "checking.ofx"
            dump(ofx, path, mode="compatible", tabs=1)
            self.assertIn(b"\r\n\t<OFX>", path.read_bytes())
            self.assert_round_trip(ofx, loads(path.read_bytes(), mode="compatible"))

    def test_dump_binary_stream(self) -> None:
        with open_file("checking.ofx") as f:
            ofx = load(f, mode="compatible")
        output_buffer = BytesIO()
        dump(ofx, output_buffer, mode="compatible", tabs=1)
        assert output_buffer.getvalue().startswith(b"OFXHEADER")
        self.assert_round_trip(ofx, loads(output_buffer.getvalue(), mode="compatible"))


@pytest.mark.parametrize(
    "sample,accounts,posted,trades,positions,securities",
    [
        ("account_listing_aggregation.ofx", 4, 0, 0, 0, 0),
        ("anzcc.ofx", 1, 1, 0, 0, 0),
        ("bank_medium.ofx", 1, 3, 0, 0, 0),
        ("bank_small.ofx", 0, 0, 0, 0, 0),
        ("checking.ofx", 1, 3, 0, 0, 0),
        ("error_message.ofx", 0, 0, 0, 0, 0),
        ("fidelity-savings.ofx", 1, 4, 0, 0, 0),
        ("fidelity.ofx", 1, 3, 14, 6, 7),
        ("investment_401k.ofx", 1, 0, 3, 3, 3),
        ("investment_medium.ofx", 1, 3, 0, 0, 0),
        ("multiple_accounts.ofx", 2, 0, 0, 0, 0),
        ("multiple_accounts2.ofx", 2, 0, 0, 0, 0),
        ("signon_fail.ofx", 0, 0, 0, 0, 0),
        ("signon_success.ofx", 0, 0, 0, 0, 0),
        ("signon_success_no_message.ofx", 0, 0, 0, 0, 0),
        ("suncorp.ofx", 1, 1, 0, 0, 0),
        ("synthetic/bank.qfx", 1, 1, 0, 0, 0),
        ("synthetic/card.qfx", 1, 1, 0, 0, 0),
        ("synthetic/brokerage.ofx", 1, 1, 1, 1, 0),
        ("synthetic/mixed.ofx", 2, 3, 0, 0, 0),
        ("synthetic/retirement.qfx", 2, 1, 1, 0, 0),
        ("td_ameritrade.ofx", 1, 0, 0, 2, 2),
        ("tiaacref.ofx", 1, 0, 1, 6, 6),
        ("vanguard.ofx", 1, 0, 1, 2, 2),
        ("vanguard401k.ofx", 1, 0, 5, 1, 1),
    ],
)
def test_reviewed_reports_preserve_modeled_data(
    sample: str,
    accounts: int,
    posted: int,
    trades: int,
    positions: int,
    securities: int,
) -> None:
    path = FIXTURES / sample
    report = load(
        path, mode="compatible", format="qfx" if path.suffix == ".qfx" else "ofx"
    )
    assert len(report.accounts) == accounts
    assert len(list(report.iter_transactions())) == posted
    assert len(list(report.iter_investment_transactions())) == trades
    assert len(list(report.iter_positions())) == positions
    assert len(report.securities) == securities
    assert report.is_complete
    buffer = BytesIO()
    output_format = report.source.format
    if sample == "synthetic/card.qfx":
        assert report.qfx.institution_id is None
        with pytest.raises(ParseError, match="INTU.BID"):
            dump(report, buffer, mode="compatible")
        assert buffer.getvalue() == b""
        output_format = FileFormat.OFX
    dump(report, buffer, mode="compatible", format=output_format)
    parsed = load(buffer, mode="compatible", format=output_format)
    assert parsed.qfx == report.qfx
    assert parsed == report


def test_headerless_compatibility_output_has_complete_legacy_headers() -> None:
    report = loads("<OFX/>", mode="compatible")
    assert not report.headers
    data = dumps(report, mode="compatible")

    assert data.startswith(SGML)
    assert loads(data, mode="compatible").headers["VERSION"] == "102"


@pytest.mark.parametrize(
    "tag,identity",
    [
        ("STMTRS", "<BANKID>003</BANKID>"),
        ("CCSTMTRS", "<ACCTKEY>k</ACCTKEY>"),
        ("INVSTMTRS", "<BROKERID>demo</BROKERID>"),
    ],
)
def test_flattened_statement_fields_move_once(tag: str, identity: str) -> None:
    dates = "<DTSTART>20260401</DTSTART><DTEND>20260402</DTEND>"
    report = loads(
        f"<OFX><{tag}>{identity}<ACCTID>001</ACCTID>{dates}</{tag}></OFX>",
        mode="compatible",
    )
    (account,) = report.accounts
    assert account.account_id == "001"
    assert account.statement and account.statement.start_date == date(2026, 4, 1)
    account.account_id = "009"
    account.statement.end_date = date(2026, 4, 5)
    wire = dumps(report, mode="compatible")
    assert wire.count("<ACCTID>") == 1 and "<ACCTID>009" in wire
    assert wire.count(identity.split(">")[0] + ">") == 1
    assert wire.count("<DTSTART>") == wire.count("<DTEND>") == 1
    assert "<DTEND>20260405" in wire
    assert loads(wire, mode="compatible").accounts == report.accounts
