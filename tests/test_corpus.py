"""Independent expected values transcribed from the reviewed statements."""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO, StringIO

import pytest

from ofxkit import (
    BankStatement,
    BankTransaction,
    Editor,
    FileFormat,
    InvestmentStatement,
    OfxError,
    ParseMode,
    Report,
    dump_bytes,
    load,
    loads,
    validate,
    validate_data,
)
from ofxkit.enums import WriteMode

from .support import FIXTURES


@dataclass(frozen=True)
class Expected:
    kinds: str = ""
    cash: str = ""
    trades: str = ""
    positions: str = ""
    balances: str = ""
    securities: int = 0
    signon: int | None = 0
    discarded: int = 0
    minimum: ParseMode = ParseMode.STRICT


COMPAT = ParseMode.COMPATIBLE
RECOVER = ParseMode.RECOVER
SAMPLES = {
    "account_listing_aggregation.ofx": Expected("bank bank bank credit_card"),
    "anzcc.ofx": Expected(
        "credit_card", "-5.50", balances="-123.45 123.45", minimum=COMPAT
    ),
    "bank_medium.ofx": Expected(
        "bank", "-6.60 -316.67 -22.00", balances="382.34 682.34"
    ),
    "bank_small.ofx": Expected(signon=None, minimum=COMPAT),
    "checking.ofx": Expected(
        "bank", "0.01 -34.51 -25.00", balances="100.99 75.99", minimum=COMPAT
    ),
    "error_message.ofx": Expected(),
    "fail_nice/date_missing.ofx": Expected(
        "bank", balances="0 -", discarded=3, minimum=RECOVER
    ),
    "fail_nice/decimal_error.ofx": Expected(
        "bank", balances="0 -", discarded=1, minimum=RECOVER
    ),
    "fail_nice/empty_balance.ofx": Expected(
        "bank", "120", balances="- -", minimum=RECOVER
    ),
    "fidelity-savings.ofx": Expected(
        "investment",
        "-1500.0000 115.8331 -197.1063 -197.1220",
        balances="-",
        minimum=COMPAT,
    ),
    "fidelity.ofx": Expected(
        "investment",
        "0.2400 -0.9700 0.1600",
        "-2571.4500 -5049.9900 -1991.7000 -1006.3700 -1007.1900 -14.4700 -22.4300 "
        "-22.5000 5.5300 15.4400 22.4300 22.5000 1089.3000 4.8000",
        "5231.36 1010.60 2176.95 2441.03 2957.50 1102.36",
        "18073.98",
        7,
    ),
    "investment_401k.ofx": Expected(
        "investment",
        trades="-197.2 - -",
        positions="396.4 395.89 0.0",
        balances="-",
        securities=3,
    ),
    "investment_medium.ofx": Expected(
        "investment", "-3.65 3.35 -3.65", balances="1.00", minimum=COMPAT
    ),
    "multiple_accounts.ofx": Expected("bank bank", balances="111 - 222 -"),
    "multiple_accounts2.ofx": Expected("bank bank", balances="111 - 222 -"),
    "ofx-v102-empty-tags.ofx": Expected(
        "bank", balances="- -", discarded=1, minimum=RECOVER
    ),
    "signon_fail.ofx": Expected(signon=15500),
    "signon_success.ofx": Expected(),
    "signon_success_no_message.ofx": Expected(),
    "suncorp.ofx": Expected(
        "bank", "-16.85", balances="1234.12 1234.12", minimum=COMPAT
    ),
    "synthetic/bank.qfx": Expected("bank", "-1.25", balances="0.00 -"),
    "synthetic/brokerage.ofx": Expected(
        "investment", "-10.00", "-7.75", "8.25", "-", signon=None, minimum=COMPAT
    ),
    "synthetic/card.qfx": Expected(
        "credit_card", "-42.50", balances="-42.50 -", signon=None, minimum=COMPAT
    ),
    "synthetic/mixed.ofx": Expected(
        "bank credit_card",
        "-12.34 -20.00 5.00",
        balances="67.66 - - -",
        signon=None,
        minimum=COMPAT,
    ),
    "synthetic/retirement.qfx": Expected(
        "bank investment", "9.50", "-10.00", balances="9.50 - -"
    ),
    "td_ameritrade.ofx": Expected(
        "investment", positions="1000 1000", balances="0", securities=2
    ),
    "tiaacref.ofx": Expected(
        "investment",
        trades="-",
        positions="13.0763 25.5785 109.3512 4187.6423 543.71 20.00",
        balances="0",
        securities=6,
    ),
    "vanguard.ofx": Expected(
        "investment",
        trades="4212.3",
        positions="10200.0 14279.72",
        balances="-",
        securities=2,
        minimum=COMPAT,
    ),
    "vanguard401k.ofx": Expected(
        "investment",
        trades="-673.0 -336.5 -673.0 -336.5 -",
        positions="5171.44",
        balances="-",
        securities=1,
        minimum=COMPAT,
    ),
    "zerabooks/bank.qfx": Expected(
        "bank", "-64.18 1850.00 -400.00 -129.99 -12.00", balances="3243.83 3143.83"
    ),
    "zerabooks/card.ofx": Expected(
        "credit_card", "-42.17 -318.40 25.00 1200.00 -19.62", balances="-655.19 -"
    ),
}


def test_cases_match_reviewed_inventory() -> None:
    assert (
        SAMPLES.keys()
        == tomllib.loads(FIXTURES.with_suffix(".toml").read_text()).keys()
    )


def _values(report: Report, name: str) -> None:
    case = SAMPLES[name]
    assert [a.kind for a in report.accounts] == case.kinds.split()
    assert (report.signon.status.code if report.signon else None) == case.signon
    assert len(report.securities) == case.securities
    if name.startswith("signon_success"):
        assert report.signon is not None
        assert bool(report.signon.status.message) == (name == "signon_success.ofx")
    assert [r.status.code for r in report.unmatched_responses if r.status] == (
        [2000] if name == "error_message.ofx" else []
    )
    balances: list[Decimal | None] = []
    positions: list[Decimal | None] = []
    cash: list[Decimal | None] = []
    trades: list[Decimal | None] = []
    for account in report.accounts:
        statement = account.statement
        if isinstance(statement, BankStatement):
            balances.extend([statement.balance, statement.available_balance])
            assert not statement.pending_transactions
        if isinstance(statement, InvestmentStatement):
            balances.append(statement.available_cash)
            positions.extend(p.market_value for p in statement.positions)
        if statement is not None:
            for entry in statement.transactions:
                if isinstance(entry, BankTransaction):
                    cash.append(entry.amount)
                else:
                    trades.append(entry.total)
    for amounts, expected in [
        (balances, case.balances),
        (positions, case.positions),
        (cash, case.cash),
        (trades, case.trades),
    ]:
        assert [
            format(x, "f") if x is not None else "-" for x in amounts
        ] == expected.split()


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("mode", ParseMode)
def test_statement_inputs(name: str, mode: ParseMode) -> None:
    path = FIXTURES / name
    fmt = FileFormat(path.suffix[1:])
    data = path.read_bytes()
    text = data.decode()
    case = SAMPLES[name]
    if mode == ParseMode.STRICT:
        assert (
            validate(path, format=fmt).valid
            == validate_data(data, format=fmt).valid
            == (case.minimum == mode)
        )
    if mode != case.minimum and (mode == ParseMode.STRICT or case.minimum == RECOVER):
        with pytest.raises(OfxError) as exc:
            load(path, format=fmt, mode=mode)
        for buf in (data, text):
            with pytest.raises(OfxError) as error:
                loads(buf, format=fmt, mode=mode)
            assert error.value.code == exc.value.code
        for stream in (BytesIO(data), StringIO(text)):
            with pytest.raises(OfxError) as error:
                load(stream, format=fmt, mode=mode)
            assert error.value.code == exc.value.code
        return
    report = load(path, format=fmt, mode=mode)
    _values(report, name)
    assert report.discarded_count == case.discarded
    for other in (
        loads(text, format=fmt, mode=mode),
        loads(data, format=fmt, mode=mode),
        load(BytesIO(data), format=fmt, mode=mode),
        load(StringIO(text), format=fmt, mode=mode),
    ):
        assert other == report
        assert other.diagnostics == report.diagnostics
        assert other.qfx == report.qfx
    if mode != case.minimum:
        return
    write_mode: WriteMode = (
        ParseMode.STRICT if mode == ParseMode.STRICT else ParseMode.COMPATIBLE
    )
    if case.discarded:
        with pytest.raises(OfxError, match="discarded"):
            dump_bytes(report, mode=write_mode)
    if name == "synthetic/card.qfx":
        with pytest.raises(OfxError, match="INTU.BID"):
            dump_bytes(report, mode=write_mode)
        fmt = FileFormat.OFX
    wire = dump_bytes(
        report, format=fmt, mode=write_mode, allow_data_loss=bool(case.discarded)
    )
    restored = loads(wire, format=fmt, mode=mode)
    _values(restored, name)
    assert restored.accounts == report.accounts
    assert restored.securities == report.securities


@pytest.mark.parametrize("name", SAMPLES)
def test_compatible_editor(name: str) -> None:
    fmt = FileFormat(name.split(".")[-1])
    doc = Editor.load(FIXTURES / name, format=fmt, mode="compatible")
    if name == "synthetic/card.qfx":
        with pytest.raises(OfxError, match="INTU.BID"):
            doc.dump_bytes()
        return
    data = doc.dump_bytes()
    assert Editor.loads(data, format=fmt, mode="compatible").dump_bytes() == data
