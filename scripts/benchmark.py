from ofxkit import BankAccount

"""Measure time and peak allocations using synthetic in-memory data."""

import gc
import platform
import tracemalloc
from collections.abc import Callable
from decimal import Decimal
from statistics import median
from time import perf_counter

from ofxkit import BankTransaction, Report, dumps, loads
from ofxkit.editor import Editor
from ofxkit.models import Position

MODEL_COUNT = 10_000
ENTRY_COUNT = 1_000
RUNS = 7
SGML = (
    "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\n"
    "ENCODING:UTF-8\r\nCHARSET:NONE\r\nCOMPRESSION:NONE\r\n"
    "OLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n"
)
XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<?OFX OFXHEADER="200" VERSION="230" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>'
)
STATUS = "<STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
SIGNON = (
    f"<SIGNONMSGSRSV1><SONRS>{STATUS}<DTSERVER>20260201</DTSERVER>"
    "<LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>"
)


def model_memory(factory: Callable[[], object]) -> int:
    gc.collect()
    tracemalloc.start()
    try:
        records = [factory() for _ in range(MODEL_COUNT)]
        size, _ = tracemalloc.get_traced_memory()
        return size // len(records)
    finally:
        tracemalloc.stop()


def bank_data(*, xml: bool) -> bytes:
    entries = "".join(
        (
            f"<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>202601{1 + index % 28:02}101210.123[-5:EST]</DTPOSTED>"
            f"<TRNAMT>-1.23</TRNAMT><FITID>{index}</FITID><NAME>Example {index}</NAME>"
            "<MEMO>Food &amp; Drink</MEMO></STMTTRN>"
            if xml
            else f"<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260101<TRNAMT>-1.23<FITID>{index}</STMTTRN>"
        )
        for index in range(ENTRY_COUNT)
    )
    return (
        f"{XML if xml else SGML}<OFX>{SIGNON}<BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID>{STATUS}"
        "<STMTRS><CURDEF>USD</CURDEF><BANKACCTFROM><BANKID>123</BANKID><ACCTID>1</ACCTID>"
        "<ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM><BANKTRANLIST>"
        f"<DTSTART>20260101</DTSTART><DTEND>20260201</DTEND>{entries}</BANKTRANLIST>"
        "<LEDGERBAL><BALAMT>0</BALAMT><DTASOF>20260201</DTASOF></LEDGERBAL>"
        "</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    ).encode()


def investment_data() -> bytes:
    entries = "".join(
        f"<BUYSTOCK><INVBUY><INVTRAN><FITID>{index}<DTTRADE>20250101</INVTRAN>"
        f"<SECID><UNIQUEID>TEST{index}<UNIQUEIDTYPE>CUSIP</SECID><UNITS>5"
        "<UNITPRICE>42.123<COMMISSION>0.50<TOTAL>-211.115<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVBUY><BUYTYPE>BUY</BUYSTOCK>"
        for index in range(ENTRY_COUNT)
    )
    return (
        f"{SGML}<OFX>{SIGNON}<INVSTMTMSGSRSV1><INVSTMTTRNRS><TRNUID>1</TRNUID>{STATUS}"
        "<INVSTMTRS><DTASOF>20260201<CURDEF>USD<INVACCTFROM><BROKERID>TEST<ACCTID>1</INVACCTFROM>"
        f"<INVTRANLIST><DTSTART>20250101<DTEND>20260201{entries}</INVTRANLIST>"
        "</INVSTMTRS></INVSTMTTRNRS></INVSTMTMSGSRSV1></OFX>"
    ).encode()


def parse_statement(data: bytes, *, strict: bool = True) -> Report:
    report = loads(data, mode="strict" if strict else "compatible")
    (account,) = report.accounts
    assert account.statement is not None
    assert len(account.statement.transactions) == ENTRY_COUNT
    return report


def measure(label: str, operation: Callable[[], object]) -> None:
    operation()
    timings = []
    for _ in range(RUNS):
        gc.collect()
        start = perf_counter()
        result = operation()
        timings.append(perf_counter() - start)
        del result
    gc.collect()
    tracemalloc.start()
    try:
        operation()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"| {label} | {median(timings) * 1000:.2f} | {peak / 1024:.0f} |")


def main() -> None:
    amount = Decimal("-1.23")

    def transaction() -> BankTransaction:
        return BankTransaction(fitid="1", amount=amount, posted_date=None, type="debit")

    print(
        f"Python {platform.python_version()} allocation averages over {MODEL_COUNT:,} records"
    )
    print(f"- BankTransaction {model_memory(transaction)} bytes")
    print(f"- Position {model_memory(Position)} bytes")
    print(f"- Account {model_memory(lambda: BankAccount())} bytes")
    sgml = bank_data(xml=False)
    xml = bank_data(xml=True)
    legacy = xml.replace(b"&amp;", b"&")
    trades = investment_data()
    report = parse_statement(xml)
    bank = parse_statement(sgml)
    portfolio = parse_statement(trades)
    assert parse_statement(dumps(portfolio).encode()) == portfolio
    editor = Editor.loads(xml)
    assert parse_statement(dumps(report).encode()).accounts == report.accounts
    assert parse_statement(legacy, strict=False).accounts == report.accounts
    print(f"\n{ENTRY_COUNT:,} entries per statement, {RUNS} timed runs\n")
    print("| Workload | Median (ms) | Peak Python allocations (KiB) |")
    print("| --- | ---: | ---: |")
    measure("Parse bank SGML", lambda: parse_statement(sgml))
    measure("Parse bank XML", lambda: parse_statement(xml))
    measure("Parse investment SGML", lambda: parse_statement(trades))
    measure(
        "Parse bank data with bare ampersands",
        lambda: parse_statement(legacy, strict=False),
    )
    measure("Write investment SGML", lambda: dumps(portfolio))
    measure("Write bank SGML", lambda: dumps(bank))
    measure("Write bank XML", lambda: dumps(report))
    measure("Open bank XML in editor", lambda: Editor.loads(xml))
    measure("Serialize editor", lambda: editor.dumps())


if __name__ == "__main__":
    main()
