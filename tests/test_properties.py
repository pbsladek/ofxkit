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
    statement = loads(bank(amount=text)).accounts[0].statement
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
        loads(data)
    statement = loads(data, fail_fast=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert [(t.id, t.amount) for t in statement.transactions] == [
        ("a", Decimal(10)),
        ("c", Decimal(-3)),
    ]
    (bad,) = statement.discarded_entries
    assert bad.tag == "stmttrn" and bad.index == 1
    assert "Amount" in bad.error
