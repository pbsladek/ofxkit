from pathlib import Path

import pytest

from ofxkit import (
    BankAccount,
    BankStatement,
    BankTransaction,
    InvestmentStatement,
    load,
)

from .support import MAX_BYTES, MAX_DEPTH, check_fixtures, open_file, validate_sample


def test_empty_document() -> None:
    with open_file("bank_small.ofx") as stream:
        report = load(stream, mode="compatible")
    assert report.accounts == []
    assert report.signon is None


def test_multiple_blank_statements() -> None:
    with open_file("multiple_accounts.ofx") as stream:
        accounts = load(stream).accounts
    assert all(isinstance(a, BankAccount) for a in accounts)
    assert [a.account_type for a in accounts if isinstance(a, BankAccount)] == [
        "CHECKING",
        "SAVINGS",
    ]
    for account in accounts:
        assert isinstance(account.statement, BankStatement)
        assert account.statement.transactions == []


def test_investment_medium() -> None:
    with open_file("investment_medium.ofx") as stream:
        statement = load(stream, mode="compatible").accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert statement.positions == []
    assert [t.type for t in statement.transactions] == [
        "debit",
        "credit",
        "debit",
    ]
    assert all(isinstance(t, BankTransaction) for t in statement.transactions)


@pytest.mark.parametrize(
    "sample",
    [
        b"X" * (MAX_BYTES + 1),
        b"<OFX>\x00</OFX>",
        b"not a statement",
        b"ENCODING:unknown\n<OFX/>",
        b"<!DOCTYPE OFX><OFX/>",
        b"<!ENTITY test 'x'><OFX/>",
        b"<?xml-stylesheet?><OFX/>",
        b"<OFX><OBJECT/></OFX>",
        b"<OFX><SCRIPT/></OFX>",
        b"<OFX><NAME onclick='test'>Entry</NAME></OFX>",
        b"<OFX><MEMO>https://example.invalid</MEMO></OFX>",
        b"<OFX><SESSCOOKIE>sample</SESSCOOKIE></OFX>",
        b"<OFX><USERPASS>demo</USERPASS></OFX>",
        b"<OFX>" * (MAX_DEPTH + 1) + b"</OFX>" * (MAX_DEPTH + 1),
    ],
)
def test_fixture_checks_reject_unapproved_data(sample: bytes) -> None:
    with pytest.raises(ValueError):
        validate_sample(sample)


def test_fixture_inventory_rejects_changes(tmp_path: Path) -> None:
    root = tmp_path / "fixtures"
    root.mkdir()
    root.with_suffix(".toml").write_text('["example.ofx"]\nsha256 = "old"')
    with pytest.raises(ValueError, match="missing"):
        check_fixtures(root)
    (root / "example.ofx").write_text("<OFX/>")
    with pytest.raises(ValueError, match="changed"):
        check_fixtures(root)
    root.with_suffix(".toml").write_text("")
    with pytest.raises(ValueError, match="unreviewed"):
        check_fixtures(root)
