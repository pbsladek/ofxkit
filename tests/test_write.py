from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pytest

from ofxkit import BankStatement, Report, dump, dumps, load, loads

from .support import FIXTURES, open_file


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
    "sample",
    [
        "anzcc.ofx",
        "bank_medium.ofx",
        "bank_small.ofx",
        "checking.ofx",
        "error_message.ofx",
        "multiple_accounts.ofx",
        "multiple_accounts2.ofx",
        "signon_fail.ofx",
        "signon_success.ofx",
        "signon_success_no_message.ofx",
        "suncorp.ofx",
        "synthetic/bank.qfx",
        "synthetic/card.qfx",
        "synthetic/brokerage.ofx",
        "account_listing_aggregation.ofx",
        "fidelity-savings.ofx",
        "fidelity.ofx",
        "investment_401k.ofx",
        "investment_medium.ofx",
        "td_ameritrade.ofx",
        "tiaacref.ofx",
        "vanguard.ofx",
        "vanguard401k.ofx",
        "synthetic/mixed.ofx",
    ],
)
def test_reviewed_reports_preserve_modeled_data(sample: str) -> None:
    report = load(FIXTURES / sample, mode="compatible")
    buffer = BytesIO()
    dump(report, buffer, mode="compatible")
    parsed = load(buffer, mode="compatible")
    if not report.headers:
        assert parsed.headers["DATA"] == "OFXSGML"
        assert parsed.headers["VERSION"] == "102"
        assert parsed.headers["ENCODING"] == "UTF-8"
        report = replace(report, headers=parsed.headers)
    assert parsed == report
