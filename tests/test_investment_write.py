from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    AccountKind,
    BankTransaction,
    InvestmentAccount,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    Report,
    dumps,
    load,
    loads,
)
from ofxkit.models import (
    BrokerageBalance,
    Position,
    Response,
    Security,
    SecurityId,
    Status,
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
        InvestmentAccount(
            statement=statement,
            broker_id="DEMO",
            account_id="001",
            response=Response(
                transaction_id="3", status=Status(code=0, severity="INFO")
            ),
        )
    )
    base = InvestmentTransaction(
        type="buyother",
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
    sale = replace(base, type="sellother", units=-ONE, total=ONE)
    plain = replace(base, units=None, unit_price=None)
    cash = replace(plain, security_id=None, sub_account_security=None)
    journal = replace(
        cash,
        type="jrnlfund",
        sub_account_fund=None,
        sub_account_from="CASH",
        sub_account_to="MARGIN",
    )
    trades = [
        base,
        sale,
        replace(
            base,
            type="buystock",
            buy_type="BUY",
            commission=Decimal(0),
            fees=Decimal(0),
        ),
        replace(base, type="buymf", buy_type="BUY"),
        replace(
            base,
            type="buyopt",
            option_buy_type="BUYTOOPEN",
            shares_per_contract=100,
        ),
        replace(base, type="buydebt"),
        replace(sale, type="sellstock", sell_type="SELL"),
        replace(sale, type="sellmf", sell_type="SELL"),
        replace(
            sale,
            type="sellopt",
            option_sell_type="SELLTOCLOSE",
            shares_per_contract=100,
        ),
        replace(sale, type="selldebt", sell_reason="SELL"),
        replace(
            plain,
            type="closureopt",
            option_action="EXPIRE",
            units=ONE,
            shares_per_contract=100,
            total=None,
            sub_account_fund=None,
        ),
        replace(plain, type="income", income_type="DIV", total=ONE),
        replace(plain, type="invexpense"),
        journal,
        replace(journal, type="jrnlsec", security_id=FUND, units=ONE, total=None),
        replace(cash, type="margininterest"),
        replace(base, type="reinvest", income_type="DIV", sub_account_fund=None),
        replace(plain, type="retofcap", total=ONE),
        replace(
            plain,
            type="split",
            total=None,
            old_units=ONE,
            new_units=ONE * 2,
            numerator=ONE * 2,
            denominator=ONE,
        ),
        replace(
            plain,
            type="transfer",
            total=None,
            units=ONE,
            transfer_action="IN",
            position_type="LONG",
            sub_account_fund=None,
        ),
    ]
    for index, entry in enumerate(trades):
        entry.fitid = f"{index:04}"
        statement.transactions.append(entry)
    if version not in ("102", "103"):
        base.reversal_fitid = "previous"
    statement.transactions.append(
        BankTransaction(
            fitid="CASH",
            amount=ONE,
            posted_date=DAY,
            type="credit",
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
        dumps(report, mode="compatible")
    statement.positions.clear()
    report.securities[0] = replace(report.securities[0], security_type="invalid")
    with pytest.raises(ValueError, match="security"):
        dumps(report, mode="compatible")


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
    assert unmatched.unmatched_responses[0].kind == AccountKind.INVESTMENT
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
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, InvestmentStatement)
    assert [d.path[0] for d in report.diagnostics if d.action == "discarded"] == [
        "INVBANKTRAN",
        "BUYOPT",
    ]
    data = dumps(report, mode="compatible", allow_data_loss=True)
    assert "error" not in data and data.count("<INVBANKTRAN>") == 1
    assert len(report.securities) == 1
    assert loads(data, mode="compatible").securities == report.securities


def test_unrelated_nested_account_is_never_the_brokerage_source() -> None:
    report = loads(
        "<OFX><INVSTMTRS><INVTRANLIST><TRANSFER><INVACCTFROM><ACCTID>OTHER</ACCTID></INVACCTFROM></TRANSFER></INVTRANLIST></INVSTMTRS></OFX>",
        mode="compatible",
    )
    assert report.accounts[0].account_id is None


@pytest.mark.parametrize(
    "change,reason",
    [
        ("missing-id", "UNIQUEID"),
        ("duplicate-id", "UNIQUEID"),
        ("duplicate-info", "SECINFO"),
        ("missing-info", "SECINFO"),
        ("invalid-price", "strikeprice"),
    ],
)
def test_invalid_security_requires_explicit_recovery(change: str, reason: str) -> None:
    from ofxkit import SerializationError

    original = portfolio("230")
    source = dumps(original)
    start = source.index("<OPTINFO>")
    end = source.index("</OPTINFO>", start)
    option = source[start:end]
    info = option[
        option.index("<SECINFO>") : option.index("</SECINFO>") + len("</SECINFO>")
    ]
    uid = "<UNIQUEID>000001</UNIQUEID>"
    if change == "missing-id":
        bad = option.replace(uid, "")
    elif change == "duplicate-id":
        bad = option.replace(uid, uid + "<UNIQUEID>000002</UNIQUEID>")
    elif change == "duplicate-info":
        bad = option.replace(info, info + info)
    elif change == "missing-info":
        bad = option.replace(info, "")
    else:
        bad = option.replace(
            "<STRIKEPRICE>1</STRIKEPRICE>", "<STRIKEPRICE>oops</STRIKEPRICE>"
        )
    assert bad != option
    broken = source[:start] + bad + source[end:]
    with pytest.raises(ParseError, match=reason):
        loads(broken, mode="compatible")
    recovered = loads(broken, mode="recover")
    (issue,) = recovered.diagnostics
    expected = {
        "missing-id": "INVALID_SECURITY_ID",
        "duplicate-id": "DUPLICATE_FIELD",
        "duplicate-info": "DUPLICATE_FIELD",
        "missing-info": "MISSING_REQUIRED_FIELD",
        "invalid-price": "INVALID_DECIMAL",
    }
    assert issue.action == "discarded"
    assert (issue.code, issue.path[0], issue.entry_index, issue.account_index) == (
        expected[change],
        "OPTINFO",
        2,
        None,
    )
    assert recovered.securities == original.securities[:2] + original.securities[3:]
    assert recovered.accounts == original.accounts
    assert not recovered.is_complete and recovered.discarded_count == 1
    with pytest.raises(SerializationError) as caught:
        dumps(recovered)
    assert caught.value.code == "INCOMPLETE_REPORT"
    output = dumps(recovered, allow_data_loss=True)
    assert [n.text for n in ET.fromstring(output).findall(".//SECINFO/TICKER")] == [
        "STOCK",
        "DEBT",
        "OTHER",
        "MF",
    ]
    assert loads(output).securities == recovered.securities


def test_legacy_security_forms_keep_source_order() -> None:
    a = "<SECINFO><UNIQUEID>001</UNIQUEID><TICKER>A</TICKER></SECINFO>"
    b = "<SECINFO><UNIQUEID>002</UNIQUEID><TICKER>B</TICKER></SECINFO>"
    source = f"<OFX><SECLIST><STOCKINFO>{a}</STOCKINFO>{b}</SECLIST></OFX>"
    report = loads(source, mode="compatible")
    assert [(s.id.value, s.ticker) for s in report.securities] == [
        ("001", "A"),
        ("002", "B"),
    ]
    assert (
        loads(dumps(report, mode="compatible"), mode="compatible").securities
        == report.securities
    )


@pytest.mark.parametrize("kind", ["BUYMF", "SELLMF", "TRANSFER"])
@pytest.mark.parametrize("wrapped", [False, True])
def test_flattened_trade_fields_move_once_and_follow_edits(
    kind: str, wrapped: bool
) -> None:
    fields = "<FITID>001</FITID><DTTRADE>20260402</DTTRADE><MEMO>old</MEMO>"
    if wrapped:
        fields = f"<INVTRAN>{fields}<INTU.EXTRA>retained</INTU.EXTRA></INVTRAN>"
    trade = f"<{kind}>{fields}<UNIQUEID>01</UNIQUEID><UNITS>3</UNITS></{kind}>"
    source = f"<OFX><INVSTMTRS><INVTRANLIST>{trade}</INVTRANLIST></INVSTMTRS></OFX>"
    report = loads(source, mode="compatible")
    entry = next(report.iter_investment_transactions())[1]
    assert entry.fitid == "001" and entry.units == 3
    entry.units = Decimal("4.25")
    entry.fitid = "002"
    entry.memo = None
    data = dumps(report, mode="compatible")
    for name in ("INVTRAN", "FITID", "DTTRADE", "UNITS", "UNIQUEID"):
        assert data.count(f"<{name}>") == 1
    assert "<FITID>002" in data and "<UNITS>4.25" in data and "<MEMO>" not in data
    if wrapped:
        assert data.count("<INTU.EXTRA>retained") == 1
    assert loads(data, mode="compatible").accounts == report.accounts


@pytest.mark.parametrize("tag", ["BUYOTHER", "POSSTOCK"])
@pytest.mark.parametrize("field", ["SECID", "UNIQUEID", "UNIQUEIDTYPE"])
def test_security_reference_must_be_unambiguous(tag: str, field: str) -> None:
    original = portfolio("230")
    source = dumps(original)
    start = source.index(f"<{field}>", source.index(f"<{tag}>"))
    end = source.index(f"</{field}>", start) + len(field) + 3
    broken = source[:end] + source[start:end] + source[end:]
    with pytest.raises(ParseError, match=field):
        loads(broken, mode="compatible")
    recovered = loads(broken, mode="recover")
    (issue,) = recovered.diagnostics
    assert (issue.path, issue.entry_index, issue.action) == (
        (tag, field),
        0,
        "discarded",
    )
    (plan,) = original.investment_accounts
    assert plan.statement is not None
    if tag == "BUYOTHER":
        plan.statement.transactions.pop(0)
    else:
        plan.statement.positions.pop(0)
    assert recovered.accounts == original.accounts
    assert loads(dumps(recovered, allow_data_loss=True)).accounts == original.accounts


def test_unwrapped_position_identifier_is_replaced_once() -> None:
    source = "<OFX><INVSTMTRS><POSMF><UNIQUEID>001</UNIQUEID><UNIQUEIDTYPE>OTHER</UNIQUEIDTYPE></POSMF></INVSTMTRS></OFX>"
    report = loads(source, mode="compatible")
    _, position = next(report.iter_positions())
    assert position.security_id == SecurityId(value="001", type="OTHER")
    position.security_id = FUND
    wire = dumps(report, mode="compatible")
    assert wire.count("<UNIQUEID>") == wire.count("<UNIQUEIDTYPE>") == 1
    assert "<UNIQUEID>000001" in wire
    assert loads(wire, mode="compatible").accounts == report.accounts
