from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

from ofxkit import (
    BankStatement,
    Editor,
    FileFormat,
    InvestmentStatement,
    InvestmentTransaction,
    OfxVersion,
    ParseError,
    dump_bytes,
    loads,
    validate_data,
)
from ofxkit.enums import InvestmentType, PositionType, SecurityType, TransactionType
from ofxkit.models import BankAccountRef, CreditCardAccountRef

from .statement_cases import CASES, SIGNON_PRIVATE, envelope, statement, wire_tree
from .test_standard import XML


def _structure(root: ET.Element) -> list[tuple[str, int, str]]:
    return [(n.tag, len(n), (n.text or "").strip()) for n in root.iter()]


@pytest.mark.parametrize("version,fmt,variant", CASES)
def test_generated_round_trip(
    version: OfxVersion, fmt: FileFormat, variant: int
) -> None:
    root = statement(version, fmt, variant)
    src = envelope(root, version)
    editor = Editor.loads(src, format=fmt)
    assert _structure(wire_tree(editor.dumps(), version)) == _structure(root)
    report = loads(src, format=fmt)
    assert report.headers.version == version
    assert len(report.accounts) == 6
    bank, card, investments = (a.statement for a in report.accounts[3:])
    assert isinstance(bank, BankStatement) and isinstance(card, BankStatement)
    for account in (bank, card):
        (entry,) = account.transactions
        dest = entry.account_to
        assert isinstance(
            dest, CreditCardAccountRef if variant == 1 else BankAccountRef
        )
        assert entry.amount == Decimal(10)
        assert account.balance == Decimal("123.45")
        assert len(account.pending_transactions) == int(version.supports_pending)
    assert isinstance(investments, InvestmentStatement)
    assert {
        e.type for e in investments.transactions if isinstance(e, InvestmentTransaction)
    } == set(InvestmentType)
    assert {p.security_type for p in investments.positions} == set(PositionType)
    assert {s.security_type for s in report.securities} == set(SecurityType)
    if fmt == FileFormat.QFX:
        assert report.qfx.institution_id == f"000{variant}"
    wire = dump_bytes(report)
    for parent in root.iter("SONRS"):
        for item in list(parent):
            if item.tag in SIGNON_PRIVATE:
                parent.remove(item)
    assert _structure(wire_tree(wire.decode(), version)) == _structure(root)
    parsed = loads(wire, format=fmt)
    assert parsed == report
    assert parsed.qfx == report.qfx


@pytest.mark.parametrize("version", OfxVersion)
@pytest.mark.parametrize("fmt", FileFormat)
@pytest.mark.parametrize(
    "path,field",
    [
        ("AVAILBAL", "BALAMT"),
        ("BANKACCTTO", "ACCTID"),
        ("INVTRAN", "DTTRADE"),
        ("OO", "DTPLACED"),
        ("INVPOS", "MKTVAL"),
        ("SECID", "UNIQUEID"),
    ],
)
def test_missing_required_field(
    version: OfxVersion, fmt: FileFormat, path: str, field: str
) -> None:
    root = statement(version, fmt, 0)
    parent = root.find(".//" + path)
    assert parent is not None
    child = parent.find(field)
    assert child is not None
    parent.remove(child)
    data = envelope(root, version)
    result = validate_data(data, format=fmt)
    assert not result.valid
    assert any(
        issue.path[-2:] == (path, field)
        and issue.tag == field
        and issue.code
        == ("INVALID_SECURITY_ID" if field == "UNIQUEID" else "MISSING_REQUIRED_FIELD")
        for issue in result.diagnostics
    )
    with pytest.raises(ParseError, match=path):
        Editor.loads(data, format=fmt)


@pytest.mark.parametrize("kind", TransactionType)
@pytest.mark.parametrize("fmt", FileFormat)
def test_transaction_types(kind: TransactionType, fmt: FileFormat) -> None:
    from .test_standard import LEDGER, PENDING

    src = XML
    if fmt == FileFormat.QFX:
        src = src.replace("</SONRS>", "<INTU.BID>00075</INTU.BID></SONRS>")
    posted = src.replace("DEBIT", kind.upper(), 1)
    if kind == TransactionType.HOLD:
        with pytest.raises(ParseError, match="HOLD"):
            loads(posted, format=fmt)
        posted = src.replace(LEDGER, PENDING + LEDGER, 1)
    report = loads(posted, format=fmt)
    for item in (report, loads(dump_bytes(report), format=fmt)):
        account = item.accounts[0].statement
        assert isinstance(account, BankStatement)
        entries = (
            account.pending_transactions
            if kind == TransactionType.HOLD
            else account.transactions
        )
        assert entries[0].type is kind


def test_financial_fields_bind_to_their_own_element() -> None:
    version = OfxVersion.V230
    root = statement(version, FileFormat.OFX, 0)
    values = {
        "STMTRS/LEDGERBAL/BALAMT": "-310.08",
        "STMTRS/AVAILBAL/BALAMT": "62.99",
        "STMTTRN/CURRENCY/CURRATE": "1.0743",
        "STMTTRNP/TRNAMT": "-9.02",
        "INVBAL/AVAILCASH": "11.11",
        "INVBAL/MARGINBALANCE": "-12.12",
        "INVBAL/SHORTBALANCE": "13.13",
        "INVBAL/BUYPOWER": "14.14",
        "INVBAL/BALLIST/BAL/VALUE": "15.15",
        "BUYMF/INVBUY/UNITS": "2.125",
        "BUYMF/INVBUY/UNITPRICE": "8.00",
        "BUYMF/INVBUY/COMMISSION": "0.37",
        "BUYMF/INVBUY/FEES": "0.29",
        "BUYMF/INVBUY/TOTAL": "-20.66",
        "SPLIT/OLDUNITS": "18",
        "SPLIT/NEWUNITS": "27",
        "SPLIT/NUMERATOR": "3",
        "SPLIT/DENOMINATOR": "2",
        "POSMF/INVPOS/UNITS": "0.5",
        "POSMF/INVPOS/UNITPRICE": "95.30",
        "POSMF/INVPOS/MKTVAL": "47.65",
        "OPTINFO/STRIKEPRICE": "42.75",
        "DEBTINFO/PARVALUE": "1000.00",
    }
    for path, value in values.items():
        field = root.find(".//" + path)
        assert field is not None
        field.text = value
    report = loads(envelope(root, version))
    bank = report.bank_accounts[-1].statement
    inv = report.investment_accounts[-1].statement
    assert bank and inv
    (transfer,) = bank.transactions
    assert transfer.currency
    buys = {t.type: t for t in inv.transactions if isinstance(t, InvestmentTransaction)}
    buy = buys["buymf"]
    split = buys["split"]
    pos = next(p for p in inv.positions if p.security_type == "posmf")
    securities = {s.security_type: s for s in report.securities}
    actual = [
        bank.balance,
        bank.available_balance,
        transfer.currency.rate,
        bank.pending_transactions[0].amount,
        inv.available_cash,
        inv.margin_balance,
        inv.short_balance,
        inv.buy_power,
        inv.balances[0].value,
        buy.units,
        buy.unit_price,
        buy.commission,
        buy.fees,
        buy.total,
        split.old_units,
        split.new_units,
        split.numerator,
        split.denominator,
        pos.units,
        pos.unit_price,
        pos.market_value,
        securities["optinfo"].strike_price,
        securities["debtinfo"].par_value,
    ]
    wire = ET.fromstring(dump_bytes(report))
    for (path, value), amount in zip(values.items(), actual, strict=True):
        assert (
            isinstance(amount, Decimal)
            and amount.as_tuple() == Decimal(value).as_tuple()
        ), path
        assert wire.findtext(".//" + path) == value


@pytest.mark.parametrize("fmt", FileFormat)
def test_edit_preserves_retirement_loan_and_open_order_data(fmt: FileFormat) -> None:
    version = OfxVersion.V230
    root = statement(version, fmt, 1)
    src = envelope(root, version)
    report = loads(src, format=fmt)
    inv = report.investment_accounts[-1].statement
    assert inv is not None
    inv.transactions.clear()
    report.bank_accounts[0].account_id = "000-edited"
    wire = ET.fromstring(dump_bytes(report))
    assert wire.findtext(".//BANKACCTINFO/BANKACCTFROM/ACCTID") == "000-edited"
    assert wire.find(".//INVTRAN") is None
    for tag in (
        "HOLDERINFO",
        "CONTACTPROF",
        "LOANACCTINFO",
        "INV401K",
        "INV401KBAL",
        "INVOOLIST",
        "REWARDINFO",
    ):
        before = root.find(".//" + tag)
        after = wire.find(".//" + tag)
        assert before is not None and after is not None
        assert _structure(before) == _structure(after)
    assert len(wire.findall(".//OO")) == 11
    assert wire.findtext(".//LOANINFO/LOANID") == root.findtext(".//LOANINFO/LOANID")
