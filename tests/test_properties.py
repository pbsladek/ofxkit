from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ofxkit import ParseError, Statement, loads
from ofxkit.parser.values import parse_date

from .support import bank


@given(
    st.datetimes(min_value=datetime(1900, 1, 1), max_value=datetime(2100, 1, 1)),
    st.integers(min_value=-24, max_value=24),
    st.sampled_from([8, 12, 14, 21]),
)
def test_timestamps(date: datetime, half_hours: int, precision: int) -> None:
    offset = timedelta(minutes=30 * half_hours)
    source = date.strftime("%Y%m%d%H%M%S.%f")[:precision]
    expected = date
    if precision < 21:
        expected = expected.replace(microsecond=0)
    if precision < 14:
        expected = expected.replace(second=0)
    if precision == 8:
        expected = expected.replace(hour=0, minute=0)
    assert parse_date(f"{source}[{half_hours / 2}:TEST]") == expected - offset


@given(
    st.decimals(min_value=-(10**18), max_value=10**18, places=8),
    st.sampled_from([(",", "."), (".", ","), (" ", ","), (" ", ".")]),
)
def test_money_preserves_exact_decimal(
    amount: Decimal, separators: tuple[str, str]
) -> None:
    group, point = separators
    text = f"{amount:+,.8f}".translate(str.maketrans({",": group, ".": point}))
    statement = loads(bank(amount=text), strict=False).accounts[0].statement
    assert isinstance(statement, Statement)
    (entry,) = statement.transactions
    assert entry.amount is not None
    assert entry.amount.as_tuple() == amount.as_tuple()


@given(st.integers(1, 999), st.integers(0, 99), st.sampled_from([",", "."]))
def test_invalid_grouping_discards_only_bad_record(
    whole: int, partial: int, sep: str
) -> None:
    point = "." if sep == "," else ","
    broken = f"{whole}{sep}{partial:02d}{point}34"

    def entry(identifier: str, amount: str) -> str:
        return (
            f"<STMTTRN><DTPOSTED>20260401<TRNAMT>{amount}<FITID>{identifier}</STMTTRN>"
        )

    data = (
        "<OFX><STMTRS><BANKTRANLIST>"
        + entry("a", "10")
        + entry("b", broken)
        + entry("c", "-3")
        + "</BANKTRANLIST></STMTRS></OFX>"
    )
    with pytest.raises(ParseError, match="Amount"):
        loads(data, strict=False)
    statement = loads(data, strict=False, fail_fast=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert [(t.id, t.amount) for t in statement.transactions] == [
        ("a", Decimal(10)),
        ("c", Decimal(-3)),
    ]
    (bad,) = statement.discarded_entries
    assert bad.tag == "stmttrn" and bad.index == 1
    assert "Amount" in bad.error


@given(
    st.text(alphabet="0123456789", min_size=1, max_size=16),
    st.decimals(min_value=-(10**10), max_value=10**10, places=5),
    st.text(alphabet="abcXYZé漢&<>0123", min_size=1, max_size=24),
    st.booleans(),
)
def test_qfx_roundtrip(
    identifier: str, amount: Decimal, value: str, legacy: bool
) -> None:
    from html import escape

    from ofxkit import dumps

    from .test_qfx import LEGACY, QFX

    data = (LEGACY if legacy else QFX).replace("00010", identifier)
    data = data.replace(
        "<STMTTRN>", f"<STMTTRN><INTU.NOTE>{escape(value)}</INTU.NOTE>", 1
    )
    report = loads(data, profile="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.transactions[0].amount = amount
    parsed = loads(dumps(report, profile="qfx"), profile="qfx")
    assert parsed.qfx.institution_id == identifier
    assert parsed.qfx.extensions[0].value == value
    assert parsed == report
