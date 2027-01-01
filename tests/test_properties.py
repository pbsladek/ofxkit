from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ofxkit import BankStatement, ParseError, loads
from ofxkit._codec.dates import parse_date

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
    parsed = parse_date(f"{source}[{half_hours / 2}:TEST]")
    assert isinstance(parsed, datetime)
    assert parsed.replace(tzinfo=None) == expected
    assert parsed.utcoffset() == offset


@given(
    st.decimals(min_value=-(10**18), max_value=10**18, places=8),
    st.sampled_from([(",", "."), (".", ","), (" ", ","), (" ", ".")]),
)
def test_money_preserves_exact_decimal(
    amount: Decimal, separators: tuple[str, str]
) -> None:
    group, point = separators
    text = f"{amount:+,.8f}".translate(str.maketrans({",": group, ".": point}))
    statement = loads(bank(amount=text), mode="compatible").accounts[0].statement
    assert isinstance(statement, BankStatement)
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
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert [(t.fitid, t.amount) for t in statement.transactions] == [
        ("a", Decimal(10)),
        ("c", Decimal(-3)),
    ]
    (bad,) = [d for d in report.diagnostics if d.action == "discarded"]
    assert bad.path == ("STMTTRN", "TRNAMT") and bad.entry_index == 1
    assert "Amount" in bad.message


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
    report = loads(data, format="qfx")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].amount = amount
    wire = dumps(report, format="qfx")
    terminator = "\r\n" if legacy else "</TRNAMT>"
    assert f"<TRNAMT>{amount:f}{terminator}" in wire
    parsed = loads(wire, format="qfx")
    assert next(parsed.iter_transactions())[1].amount.as_tuple() == amount.as_tuple()
    assert parsed.qfx.institution_id == identifier
    assert parsed.qfx.extensions[0].value == value
    assert parsed == report


@given(
    st.binary(max_size=96),
    st.integers(min_value=0, max_value=100),
    st.integers(min_value=0, max_value=32),
    st.booleans(),
    st.booleans(),
)
def test_damaged_statement_bytes(
    fragment: bytes, percent: int, remove: int, legacy: bool, vendor: bool
) -> None:
    from io import BytesIO

    from ofxkit import FileFormat, OfxError, ParseMode, load, validate_data

    from .test_qfx import LEGACY, QFX
    from .test_standard import BODY, SGML, XML

    source = (LEGACY if legacy else QFX) if vendor else (SGML + BODY if legacy else XML)
    fmt = FileFormat.QFX if vendor else FileFormat.OFX
    data = source.encode()
    pos = len(data) * percent // 100
    damaged = data[:pos] + fragment + data[pos + remove :]
    stream = BytesIO(damaged)
    stream.seek(1)
    for mode in ParseMode:
        try:
            result = loads(damaged, format=fmt, mode=mode)
        except OfxError as exc:
            with pytest.raises(OfxError) as other:
                load(stream, format=fmt, mode=mode)
            assert other.value.code == exc.code
            if mode == ParseMode.STRICT:
                assert not validate_data(damaged, format=fmt).valid
        else:
            read = load(stream, format=fmt, mode=mode)
            assert read == result
            assert read.diagnostics == result.diagnostics
            if mode != ParseMode.RECOVER:
                assert result.is_complete
            if mode == ParseMode.STRICT:
                assert validate_data(damaged, format=fmt).valid
        assert stream.tell() == 1
