from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    Account,
    AccountType,
    BrokerageBalance,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    Position,
    Report,
    Response,
    Security,
    SecurityId,
    Status,
    Transaction,
    dumps,
    load,
    loads,
)

from .support import FIXTURES
from .test_standard import BODY, DECL, PI, SGML

DAY = datetime(2026, 4, 2)
ONE = Decimal(1)
FUND = SecurityId(value="000001", type="CUSIP")


def portfolio(version: str) -> Report:
    header = (
        SGML.replace("102", version)
        if version.startswith("1")
        else DECL + PI.replace("230", version)
    )
    report = loads(header + BODY)
    statement = InvestmentStatement(
        as_of=DAY,
        currency="USD",
        start_date=DAY,
        end_date=DAY,
        available_cash=Decimal("0.00"),
        margin_balance=-ONE,
        short_balance=ONE,
        buy_power=Decimal(0),
        balances=[
            BrokerageBalance(
                name="Cash", description="Example", balance_type="DOLLAR", value=ONE
            )
        ],
    )
    report.accounts.append(
        Account(
            kind=AccountType.INVESTMENT,
            statement=statement,
            broker_id="DEMO",
            account_id="001",
            response=Response(
                transaction_id="3", status=Status(code=0, severity="INFO")
            ),
        )
    )
    base = InvestmentTransaction(
        transaction_type="buyother",
        security_id=FUND,
        trade_date=DAY,
        settlement_date=DAY,
        server_id="001",
        sub_account_security="CASH",
        sub_account_fund="CASH",
        total=-ONE,
        units=ONE,
        unit_price=ONE,
    )
    sale = replace(base, transaction_type="sellother", units=-ONE, total=ONE)
    plain = replace(base, units=None, unit_price=None)
    cash = replace(plain, security_id=None, sub_account_security=None)
    journal = replace(
        cash,
        transaction_type="jrnlfund",
        sub_account_fund=None,
        sub_account_from="CASH",
        sub_account_to="MARGIN",
    )
    trades = [
        base,
        sale,
        replace(
            base,
            transaction_type="buystock",
            buy_type="BUY",
            commission=Decimal(0),
            fees=Decimal(0),
        ),
        replace(base, transaction_type="buymf", buy_type="BUY"),
        replace(
            base,
            transaction_type="buyopt",
            option_buy_type="BUYTOOPEN",
            shares_per_contract=100,
        ),
        replace(base, transaction_type="buydebt"),
        replace(sale, transaction_type="sellstock", sell_type="SELL"),
        replace(sale, transaction_type="sellmf", sell_type="SELL"),
        replace(
            sale,
            transaction_type="sellopt",
            option_sell_type="SELLTOCLOSE",
            shares_per_contract=100,
        ),
        replace(sale, transaction_type="selldebt", sell_reason="SELL"),
        replace(
            plain,
            transaction_type="closureopt",
            option_action="EXPIRE",
            units=ONE,
            shares_per_contract=100,
            total=None,
            sub_account_fund=None,
        ),
        replace(plain, transaction_type="income", income_type="DIV", total=ONE),
        replace(plain, transaction_type="invexpense"),
        journal,
        replace(
            journal, transaction_type="jrnlsec", security_id=FUND, units=ONE, total=None
        ),
        replace(cash, transaction_type="margininterest"),
        replace(
            base, transaction_type="reinvest", income_type="DIV", sub_account_fund=None
        ),
        replace(plain, transaction_type="retofcap", total=ONE),
        replace(
            plain,
            transaction_type="split",
            total=None,
            old_units=ONE,
            new_units=ONE * 2,
            numerator=ONE * 2,
            denominator=ONE,
        ),
        replace(
            plain,
            transaction_type="transfer",
            total=None,
            units=ONE,
            transfer_action="IN",
            position_type="LONG",
            sub_account_fund=None,
        ),
    ]
    for index, entry in enumerate(trades):
        entry.id = f"{index:04}"
        statement.transactions.append(entry)
    if version not in ("102", "103"):
        base.reversal_fitid = "previous"
    statement.transactions.append(
        Transaction(
            id="CASH",
            amount=ONE,
            posted_date=DAY,
            transaction_type="credit",
            sub_account_fund="CASH",
            payee="Cash & Carry",
        )
    )
    for kind in ("stock", "debt", "opt", "other", "mf"):
        statement.positions.append(
            Position(
                security_type="pos" + kind,
                security_id=FUND,
                held_in_account="CASH",
                position_type="LONG",
                units=ONE,
                unit_price=ONE,
                market_value=ONE,
                price_date=DAY,
            )
        )
        item = Security(
            security_type=kind + "info",
            id=FUND,
            name="Example " + kind,
            ticker=kind.upper(),
        )
        if kind == "debt":
            item = replace(item, par_value=ONE, debt_type="ZERO")
        if kind == "opt":
            item = replace(
                item,
                option_type="CALL",
                strike_price=ONE,
                expiration_date=DAY,
                shares_per_contract=100,
            )
        report.securities.append(item)
    return report


@pytest.mark.parametrize("version", ["102", "103", "160", "203", "211", "220", "230"])
def test_portfolio(version: str) -> None:
    report = portfolio(version)
    data = dumps(report)
    assert (
        data.index("<SELLSTOCK>") < data.index("<SELLMF>") < data.index("<INVBANKTRAN>")
    )
    assert data.count("<SECINFO>") == 5
    assert "<FITID>0000" in data
    assert "<AVAILCASH>0.00" in data
    assert loads(data) == report
    if version.startswith("2"):
        root = ET.fromstring(data)
        assert root.findtext(".//INVBUY/INVTRAN/REVERSALFITID") == "previous"
    elif version == "160":
        assert (
            data.index("</INVTRAN>")
            < data.index("<REVERSALFITID>")
            < data.index("</INVBUY>")
        )


@pytest.mark.parametrize(
    "sample",
    [
        "td_ameritrade.ofx",
        "investment_401k.ofx",
        "fidelity.ofx",
        "tiaacref.ofx",
        "account_listing_aggregation.ofx",
    ],
)
def test_strict_investments_and_listings(sample: str) -> None:
    report = load(FIXTURES / sample)
    assert loads(dumps(report)) == report


def test_edit_optional_details_and_remove_records() -> None:
    data = dumps(portfolio("230")).replace(
        "<TOTAL>-1</TOTAL>", "<TAXES>0.15</TAXES><TOTAL>-1</TOTAL>", 1
    )
    data = data.replace("</INVPOS>", "<MEMO>Only first position</MEMO></INVPOS>", 1)
    data = data.replace("</SECINFO>", "<MEMO>Only first security</MEMO></SECINFO>", 1)
    report = loads(data)
    statement = report.accounts[-1].statement
    assert isinstance(statement, InvestmentStatement)
    first = statement.transactions[0]
    assert isinstance(first, InvestmentTransaction)
    first.total = Decimal("-1.15")
    first.memo = "edited"
    statement.positions.reverse()
    report.securities.reverse()
    result = dumps(report)
    assert loads(result) == report
    root = ET.fromstring(result)
    assert root.findtext(".//BUYOTHER/INVBUY/TAXES") == "0.15"
    assert root.findtext(".//POSSTOCK/INVPOS/MEMO") == "Only first position"
    assert root.findtext(".//STOCKINFO/SECINFO/MEMO") == "Only first security"
    statement.transactions.clear()
    statement.positions.clear()
    report.securities.clear()
    result = dumps(report)
    assert "<TAXES>" not in result and "Only first" not in result
    assert loads(result) == report


def test_invalid_financial_fields() -> None:
    report = portfolio("230")
    statement = report.accounts[-1].statement
    assert isinstance(statement, InvestmentStatement)
    first = statement.transactions[0]
    assert isinstance(first, InvestmentTransaction)
    first.security_id = None
    with pytest.raises(ParseError, match="INVBUY"):
        dumps(report)
    first.security_id = FUND
    first.unit_price = Decimal("NaN")
    with pytest.raises(ValueError, match="UNITPRICE"):
        dumps(report)
    first.unit_price = ONE
    statement.positions[0].security_type = "posfake"
    with pytest.raises(ValueError, match="position"):
        dumps(report, strict=False)
    statement.positions.clear()
    report.securities[0] = replace(report.securities[0], security_type="invalid")
    with pytest.raises(ValueError, match="security"):
        dumps(report, strict=False)


def test_positions_only_and_unmatched_brokerage_response() -> None:
    report = portfolio("230")
    account = report.accounts[-1]
    account.statement = InvestmentStatement(currency="USD", as_of=DAY)
    data = dumps(report)
    assert "<INVTRANLIST>" not in data
    assert loads(data) == report
    root = ET.fromstring(data)
    response = root.find(".//INVSTMTTRNRS")
    assert response is not None
    statement = response.find("INVSTMTRS")
    assert statement is not None
    response.remove(statement)
    source = DECL + PI + ET.tostring(root, encoding="unicode")
    unmatched = loads(source)
    assert unmatched.unmatched_responses[0].kind == AccountType.INVESTMENT
    assert loads(dumps(unmatched)) == unmatched


def test_compatibility_unwrapped_cash_and_security_and_recovery() -> None:
    source = (
        "<OFX><INVSTMTRS><INVTRANLIST>"
        "<INVBANKTRAN></INVBANKTRAN>"
        "<BUYOPT><SHPERCTRCT>error</SHPERCTRCT></BUYOPT>"
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20240101<TRNAMT>1<FITID>01</STMTTRN>"
        "</INVTRANLIST></INVSTMTRS>"
        "<SECLIST><SECINFO><UNIQUEID>DEMO</UNIQUEID></SECINFO></SECLIST></OFX>"
    )
    report = loads(source, strict=False, fail_fast=False)
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert [e.tag for e in statement.discarded_entries] == ["invbanktran", "buyopt"]
    data = dumps(report, strict=False)
    assert "error" not in data and data.count("<INVBANKTRAN>") == 1
    assert len(report.securities) == 1
    assert loads(data, strict=False).securities == report.securities


def test_unrelated_nested_account_is_never_the_brokerage_source() -> None:
    report = loads(
        "<OFX><INVSTMTRS><INVTRANLIST><TRANSFER><INVACCTFROM><ACCTID>OTHER</ACCTID></INVACCTFROM></TRANSFER></INVTRANLIST></INVSTMTRS></OFX>",
        strict=False,
    )
    assert report.accounts[0].account_id is None
