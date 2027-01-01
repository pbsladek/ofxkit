from typing import Literal
from xml.etree import ElementTree as ET

import pytest

from ofxkit import BankStatement, ParseError, dumps, loads
from ofxkit.exceptions import StructureError

from .test_standard import BANK, CARD, ENTRY, LEDGER, PENDING, STATUS, XML

DEST = "<CCACCTTO><ACCTID>0007</ACCTID></CCACCTTO>"
CASH = f"<INVBANKTRAN>{ENTRY}<SUBACCTFUND>CASH</SUBACCTFUND></INVBANKTRAN>"
TRADES = f"<INVTRANLIST><DTSTART>20260401</DTSTART><DTEND>20260403</DTEND>{CASH}</INVTRANLIST>"
INVESTMENT = XML.replace(
    BANK + CARD,
    f"<INVSTMTMSGSRSV1><INVSTMTTRNRS><TRNUID>1</TRNUID>{STATUS}"
    "<INVSTMTRS><DTASOF>20260403</DTASOF><CURDEF>USD</CURDEF><INVACCTFROM>"
    "<BROKERID>TEST</BROKERID><ACCTID>01</ACCTID></INVACCTFROM>"
    f"{TRADES}</INVSTMTRS></INVSTMTTRNRS></INVSTMTMSGSRSV1>",
)
TRANSACTIONS = XML[
    XML.index("<BANKTRANLIST>") : XML.index("</BANKTRANLIST>") + len("</BANKTRANLIST>")
]
PENDING_XML = XML.replace(LEDGER, PENDING + LEDGER, 1)


@pytest.mark.parametrize(
    "source,original,second,tag",
    [
        (
            XML,
            "</BANKACCTFROM>",
            "<CCACCTFROM><ACCTID>09</ACCTID></CCACCTFROM>",
            "source account",
        ),
        (XML, "</ACCTTYPE>", "<ACCTTYPE2>SAVINGS</ACCTTYPE2>", "ACCTTYPE"),
        (XML, LEDGER, LEDGER.replace(">0<", ">42<"), "LEDGERBAL"),
        (XML, TRANSACTIONS, TRANSACTIONS.replace("001", "002"), "BANKTRANLIST"),
        (PENDING_XML, PENDING, PENDING.replace("9.25", "10.00"), "BANKTRANLISTP"),
        (INVESTMENT, TRADES, TRADES.replace("001", "002"), "INVTRANLIST"),
        (XML, "<ACCTID>01</ACCTID>", "<ACCTID>02</ACCTID>", "ACCTID"),
    ],
    ids=[
        "source",
        "account-type",
        "ledger",
        "bank-list",
        "pending-list",
        "investment-list",
        "account-id",
    ],
)
def test_duplicate_statement_data_is_never_silently_selected(
    source: str, original: str, second: str, tag: str
) -> None:
    ambiguous = source.replace(original, original + second, 1)
    assert ambiguous != source
    control = loads(source)
    mode: Literal["compatible", "recover"]
    for mode in ("compatible", "recover"):
        report = loads(source, mode=mode)
        assert report == control and report.diagnostics == ()
        with pytest.raises(StructureError, match=tag):
            loads(ambiguous, mode=mode)


@pytest.mark.parametrize(
    "bad",
    [
        DEST.replace("<ACCTID>0007</ACCTID>", "<OTHER><ACCTID>0007</ACCTID></OTHER>"),
        DEST + DEST.replace("0007", "0008"),
        DEST
        + "<BANKACCTTO><BANKID>001</BANKID><ACCTID>0009</ACCTID><ACCTTYPE>SAVINGS</ACCTTYPE></BANKACCTTO>",
        DEST.replace("</ACCTID>", "</ACCTID><ACCTID>0008</ACCTID>"),
        "<MEMO>one</MEMO><MEMO>two</MEMO>",
        "<CORRECTFITID>1</CORRECTFITID><CORRECTFITID>2</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>",
    ],
    ids=[
        "nested-account",
        "duplicate-target",
        "mixed-targets",
        "duplicate-id",
        "memo",
        "correction",
    ],
)
def test_ambiguous_posted_fields_preserve_neighbors(bad: str) -> None:
    good = ENTRY.replace("</STMTTRN>", DEST + "</STMTTRN>")
    broken = ENTRY.replace("001", "002").replace("</STMTTRN>", bad + "</STMTTRN>")
    source = XML.replace(ENTRY, good + broken + ENTRY.replace("001", "003"), 1)
    with pytest.raises(ParseError, match="Ambiguous"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    statement = report.bank_accounts[0].statement
    assert isinstance(statement, BankStatement)
    first, third = statement.transactions
    assert [first.fitid, third.fitid] == ["001", "003"]
    assert first.account_to and first.account_to.account_id == "0007"
    assert third.account_to is None
    (issue,) = report.diagnostics
    assert (issue.account_index, issue.entry_index, issue.action) == (0, 1, "discarded")
    assert report.discarded_count == 1
    root = ET.fromstring(dumps(report, allow_data_loss=True))
    assert [n.text for n in root.findall(".//STMTRS//FITID")] == ["001", "003"]


@pytest.mark.parametrize(
    "tag,value",
    [("TRNAMT", "9.25"), ("DTTRAN", "20260402"), ("TRNTYPE", "HOLD"), ("NAME", "Shop")],
)
@pytest.mark.parametrize("nested", [True, False])
def test_pending_fields_are_unique_direct_children(
    tag: str, value: str, nested: bool
) -> None:
    field = f"<{tag}>{value}</{tag}>"
    malformed = f"<OTHER>{field}</OTHER>" if nested else field * 2
    source = PENDING_XML.replace(field, malformed, 1)
    assert source != PENDING_XML
    with pytest.raises(ParseError, match="Ambiguous"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    assert list(report.iter_pending_transactions()) == []
    assert len(list(report.iter_transactions())) == 2
    (issue,) = report.diagnostics
    assert (issue.account_index, issue.entry_index, issue.path, issue.action) == (
        0,
        0,
        ("STMTTRNP", tag),
        "discarded",
    )
    assert "<STMTTRNP>" not in dumps(report, allow_data_loss=True)


def test_duplicate_cash_child_does_not_hide_an_entry() -> None:
    broken = CASH.replace(ENTRY, ENTRY + ENTRY.replace("001", "002"))
    source = INVESTMENT.replace(CASH, broken + CASH.replace("001", "003"))
    with pytest.raises(ParseError, match="Ambiguous"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    (issue,) = report.diagnostics
    assert (issue.entry_index, issue.path, issue.action) == (
        0,
        ("INVBANKTRAN", "STMTTRN"),
        "discarded",
    )
    assert [txn.fitid for _, txn in report.iter_transactions()] == ["003"]
    output = dumps(report, allow_data_loss=True)
    assert [
        n.text for n in ET.fromstring(output).findall(".//INVBANKTRAN/STMTTRN/FITID")
    ] == ["003"]


def test_custom_format_only_reports_dates_that_used_it() -> None:
    source = XML.replace("<DTSTART>20260401</DTSTART>", "<DTSTART>010426</DTSTART>", 1)
    report = loads(source, mode="compatible", date_format="%d%m%y")
    (issue,) = report.diagnostics
    assert (issue.code, issue.tag, issue.account_index) == (
        "NONSTANDARD_DATE",
        "DTSTART",
        0,
    )
    assert report.accounts == loads(XML).accounts


def test_mixed_investment_lists_cannot_hide_cash_entries() -> None:
    second = CASH.replace("001", "002")
    for mode in ("compatible", "recover"):
        for entries in (CASH + second, TRADES.replace(CASH, CASH + second)):
            report = loads(INVESTMENT.replace(TRADES, entries), mode=mode)
            assert [item.fitid for _, item in report.iter_transactions()] == [
                "001",
                "002",
            ]
        with pytest.raises(StructureError, match="INVTRANLIST"):
            loads(INVESTMENT.replace(TRADES, TRADES + second), mode=mode)


@pytest.mark.parametrize("tag", ["FITID", "DTTRADE", "INVTRAN"])
def test_duplicate_trade_fields_discard_only_the_ambiguous_trade(tag: str) -> None:
    from .test_investment_write import portfolio

    model = portfolio("230")
    source = dumps(model)
    expected = [t.fitid for _, t in model.iter_investment_transactions()]
    assert [
        t.fitid for _, t in loads(source).iter_investment_transactions()
    ] == expected
    assert len(expected) > 1
    start = source.index(f"<{tag}>", source.index("<BUYOTHER>"))
    end = source.index(f"</{tag}>", start) + len(tag) + 3
    broken = source[:end] + source[start:end] + source[end:]
    with pytest.raises(ParseError, match=tag):
        loads(broken, mode="compatible")
    result = loads(broken, mode="recover")
    (issue,) = result.diagnostics
    assert (issue.path, issue.entry_index, issue.action) == (
        ("BUYOTHER", tag),
        0,
        "discarded",
    )
    assert [t.fitid for _, t in result.iter_investment_transactions()] == expected[1:]


@pytest.mark.parametrize(
    "malformed", ["20260402123456[-5:EST]", "20260402123456.0000[-5:EST]"]
)
def test_repaired_offset_is_representable_in_strict_exports(malformed: str) -> None:
    source = XML.replace("20260402123456.123[-5:EST]", malformed, 1)
    report = loads(source, mode="compatible")
    (issue,) = report.diagnostics
    assert (issue.code, issue.tag, issue.entry_index) == (
        "NONSTANDARD_DATE",
        "DTPOSTED",
        0,
    )
    encoded = dumps(report)
    assert ET.fromstring(encoded).findtext(".//DTPOSTED") == "20260402123456.000[-5]"
    assert loads(encoded).accounts == report.accounts


@pytest.mark.parametrize(
    "misplaced",
    [
        PENDING.replace(
            "</BANKTRANLISTP>", ENTRY.replace("001", "009") + "</BANKTRANLISTP>"
        ),
        PENDING.replace("<STMTTRNP>", "</BANKTRANLISTP><STMTTRNP>").removesuffix(
            "</BANKTRANLISTP>"
        ),
        PENDING[PENDING.index("<STMTTRNP>") :].removesuffix("</BANKTRANLISTP>"),
    ],
    ids=["posted-in-pending", "pending-after-list", "pending-without-list"],
)
def test_pending_boundary_is_never_guessed(misplaced: str) -> None:
    source = PENDING_XML.replace(PENDING, misplaced)
    for mode in ("compatible", "recover"):
        control = loads(PENDING_XML, mode=mode)
        assert len(list(control.iter_pending_transactions())) == 1
        assert len(list(control.iter_transactions())) == 2
        with pytest.raises(StructureError, match="BANKTRANLISTP"):
            loads(source, mode=mode)


@pytest.mark.parametrize(
    "source",
    [
        XML.replace("BANKACCTFROM", "CCACCTFROM"),
        XML.replace("BANKACCTFROM", "INVACCTFROM"),
        XML.replace("CCACCTFROM", "BANKACCTFROM"),
        INVESTMENT.replace("INVACCTFROM", "BANKACCTFROM"),
        XML.replace("</BANKACCTFROM>", "</BANKACCTFROM><ACCTID>03</ACCTID>"),
    ],
    ids=[
        "bank-as-card",
        "bank-as-investment",
        "card-as-bank",
        "investment-as-bank",
        "conflicting-id",
    ],
)
def test_source_account_must_match_its_statement(source: str) -> None:
    for mode in ("compatible", "recover"):
        with pytest.raises(StructureError, match="source account"):
            loads(source, mode=mode)


@pytest.mark.parametrize(
    "source, tag",
    [
        (
            XML.replace(
                ENTRY,
                ENTRY.replace("</STMTTRN>", ENTRY.replace("001", "009") + "</STMTTRN>"),
                1,
            ),
            "BANKTRANLIST",
        ),
        (
            XML.replace(TRANSACTIONS, TRANSACTIONS + ENTRY.replace("001", "009"), 1),
            "BANKTRANLIST",
        ),
        (
            XML.replace(TRANSACTIONS, "<EXTRA>" + TRANSACTIONS + "</EXTRA>", 1),
            "BANKTRANLIST",
        ),
        (XML.replace(ENTRY, "<OTHER>" + ENTRY + "</OTHER>", 1), "BANKTRANLIST"),
        (INVESTMENT.replace(CASH, "<OTHER>" + CASH + "</OTHER>"), "INVTRANLIST"),
        (INVESTMENT.replace(TRADES, "<OTHER>" + TRADES + "</OTHER>"), "INVTRANLIST"),
        (INVESTMENT.replace(CASH, "<POSSTOCK/>" + CASH), "INVPOSLIST"),
        (XML.replace(ENTRY, CASH, 1), "INVTRANLIST"),
        (INVESTMENT.replace(CASH, CASH + "<BUYMF><SELLMF/></BUYMF>"), "INVTRANLIST"),
    ],
    ids=[
        "nested-payment",
        "mixed-posted",
        "nested-bank-list",
        "hidden-posted",
        "hidden-cash",
        "nested-trade-list",
        "position-in-trades",
        "cash-in-bank",
        "nested-trades",
    ],
)
def test_misplaced_entries_are_never_counted_or_silently_ignored(
    source: str, tag: str
) -> None:
    for mode in ("compatible", "recover"):
        with pytest.raises(StructureError, match=tag):
            loads(source, mode=mode)


def test_unwrapped_posted_entries_remain_supported() -> None:
    source = XML.replace(TRANSACTIONS, ENTRY + ENTRY.replace("001", "009"), 1)
    for mode in ("compatible", "recover"):
        report = loads(source, mode=mode)
        assert [
            (account.account_id, t.fitid) for account, t in report.iter_transactions()
        ] == [("01", "001"), ("01", "009"), ("02", "001")]
        assert report.diagnostics == ()


@pytest.mark.parametrize(
    "bad",
    [
        "<NAME>one</NAME><NAME>two</NAME>",
        "<NAME>one<OTHER>two</OTHER></NAME>",
        "<PAYEE><NAME>one</NAME><NAME>two</NAME></PAYEE>",
        "<NAME>one</NAME><PAYEE><NAME>two</NAME></PAYEE>",
        "<MEMO>one</MEMO><MEMO2>two</MEMO2>",
        "<EXTRA><MEMO>wrong</MEMO></EXTRA>",
        "<EXTRA><MEMO>wrong</MEMO></EXTRA><MEMO>right</MEMO>",
        "<EXTRA><DTUSER>20260402</DTUSER></EXTRA>",
        "<CHECKNUM>01</CHECKNUM><CHECKNUM>02</CHECKNUM>",
        "<CURRENCY><CURRATE>1.25</CURRATE><CURSYM>EUR</CURSYM><CURSYM>USD</CURSYM></CURRENCY>",
        "<CURRENCY><CURRATE>1.25</CURRATE><CURSYM>EUR</CURSYM></CURRENCY><ORIGCURRENCY><CURRATE>1</CURRATE><CURSYM>USD</CURSYM></ORIGCURRENCY>",
    ],
    ids=[
        "names",
        "name-content",
        "structured-names",
        "mixed-payee",
        "legacy-memo",
        "nested-memo",
        "nested-and-direct-memo",
        "nested-date",
        "check-numbers",
        "currency-symbols",
        "currency-choice",
    ],
)
def test_ambiguous_transaction_metadata_cannot_change_payment_details(bad: str) -> None:
    broken = ENTRY.replace("001", "002").replace("<NAME>A &amp; B</NAME>", bad)
    source = XML.replace(ENTRY, broken + ENTRY, 1)
    with pytest.raises(ParseError, match="Ambiguous"):
        loads(source, mode="compatible")
    recovered = loads(source, mode="recover")
    (issue,) = recovered.diagnostics
    assert (issue.action, issue.account_index, issue.entry_index, issue.path[0]) == (
        "discarded",
        0,
        0,
        "STMTTRN",
    )
    assert recovered.accounts == loads(XML).accounts
    assert [
        n.text
        for n in ET.fromstring(dumps(recovered, allow_data_loss=True)).findall(
            ".//FITID"
        )
    ] == ["001", "001"]


@pytest.mark.parametrize("tag", ["DTSTART", "DTEND", "DTASOF"])
def test_repeated_statement_dates_are_not_selected_arbitrarily(tag: str) -> None:
    end = f"</{tag}>"
    source = XML.replace(end, end + f"<{tag}>20260407{end}", 1)
    for mode in ("compatible", "recover"):
        with pytest.raises(StructureError, match=tag):
            loads(source, mode=mode)


@pytest.mark.parametrize(
    "statement,field,tag",
    [
        (XML, "<CURDEF>USD</CURDEF>", "CURDEF"),
        (XML, LEDGER, "LEDGERBAL"),
        (XML, "<DTSTART>20260401</DTSTART>", "DTSTART"),
        (XML, "<DTASOF>20260403</DTASOF>", "DTASOF"),
        (XML, "<BALAMT>0</BALAMT>", "BALAMT"),
        (INVESTMENT, "<DTEND>20260403</DTEND>", "DTEND"),
    ],
    ids=["currency", "ledger", "start", "balance-date", "balance-amount", "trade-end"],
)
def test_statement_fields_are_not_borrowed_from_unrelated_children(
    statement: str, field: str, tag: str
) -> None:
    misplaced = statement.replace(field, f"<OTHER>{field}</OTHER>", 1)
    assert misplaced != statement
    for mode in ("compatible", "recover"):
        with pytest.raises(StructureError, match=tag):
            loads(misplaced, mode=mode)
