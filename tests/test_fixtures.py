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
    "sample,reason",
    [
        pytest.param(b"X" * (MAX_BYTES + 1), "oversized", id="oversized"),
        (b"<OFX>\x00</OFX>", "control data"),
        (b"not a statement", "unexpected header"),
        (b"VERSION:102\n", "missing body"),
        (b"ENCODING:unknown\n<OFX/>", "unexpected legacy encoding"),
        (b" ENCODING:UTF-16\n<OFX/>", "unexpected legacy encoding"),
        (b" CHARSET:950\n<OFX/>", "unexpected legacy encoding"),
        (b"USERPASS:demo\n<OFX/>", "unexpected header"),
        (b'<?xml version="1.0" encoding="UTF-16"?><OFX/>', "unexpected XML encoding"),
        (b'<?OFX USERPASS="demo"?><OFX/>', "unexpected header"),
        (b"<!DOCTYPE OFX><OFX/>", "markup declaration"),
        (b"<!ENTITY test 'x'><OFX/>", "markup declaration"),
        (b"<?xml-stylesheet?><OFX/>", "markup declaration"),
        (b"<OFX><OBJECT/></OFX>", "unapproved tag"),
        (b"<OFX><SCRIPT/></OFX>", "unapproved tag"),
        (b"<OFX><NAME onclick='test'>Entry</NAME></OFX>", "attribute"),
        (b"<OFX><MEMO>https://example.invalid</MEMO></OFX>", "external content"),
        (b"<OFX><SESSCOOKIE>sample</SESSCOOKIE></OFX>", "unredacted"),
        (b"<OFX><USERPASS>demo</USERPASS></OFX>", "unapproved tag"),
        (b"<OFX><OFX/></OFX>", "nested OFX root"),
        (
            b"<OFX><INTU.USERID>placeholder<NAME>other</NAME></INTU.USERID></OFX>",
            "unredacted",
        ),
        (b"<OFX><MEMO>https&#58;//example.invalid</MEMO></OFX>", "external content"),
        (b"<OFX><NAME/>user&#x40;example.invalid</OFX>", "external content"),
        (b"<OFX><MEMO>&#127;</MEMO></OFX>", "control data"),
        (b"<OFX><MEMO>&#x202e;</MEMO></OFX>", "control data"),
    ],
)
def test_fixture_checks_reject_unapproved_data(sample: bytes, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        validate_sample(sample)


def test_fixture_limits_accept_the_exact_boundary() -> None:
    sample = b"<OFX><NAME>Caf&#233; &amp; Tea</NAME><SESSCOOKIE>placeholder</SESSCOOKIE></OFX>"
    validate_sample(sample.ljust(MAX_BYTES))
    with pytest.raises(ValueError, match="oversized"):
        validate_sample(sample.ljust(MAX_BYTES + 1))

    def nested(depth: int) -> bytes:
        return (
            b"<OFX>"
            + b"<STMTRS>" * (depth - 1)
            + b"</STMTRS>" * (depth - 1)
            + b"</OFX>"
        )

    validate_sample(nested(MAX_DEPTH))
    with pytest.raises(ValueError, match="excessive nesting"):
        validate_sample(nested(MAX_DEPTH + 1))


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
