"""Measure model allocations and parsing time using synthetic in-memory data."""

import gc
import platform
import tracemalloc
from collections.abc import Callable
from decimal import Decimal
from statistics import median
from time import perf_counter

from ofxkit import Account, AccountType, Position, Statement, Transaction, loads

MODEL_COUNT = 10_000
ENTRY_COUNT = 1_000
RUNS = 5


def model_memory(factory: Callable[[], object]) -> int:
    gc.collect()
    tracemalloc.start()
    try:
        records = [factory() for _ in range(MODEL_COUNT)]
        size, _ = tracemalloc.get_traced_memory()
        return size // len(records)
    finally:
        tracemalloc.stop()


def parse_time() -> float:
    entries = "".join(
        f"<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260101<TRNAMT>-1.23<FITID>{index}</STMTTRN>"
        for index in range(ENTRY_COUNT)
    )
    data = (
        f"<OFX><STMTRS><BANKTRANLIST>{entries}</BANKTRANLIST></STMTRS></OFX>".encode()
    )
    timings = []
    for _ in range(RUNS):
        gc.collect()
        start = perf_counter()
        report = loads(data)
        timings.append(perf_counter() - start)
        (account,) = report.accounts
        assert isinstance(account.statement, Statement)
        assert len(account.statement.transactions) == ENTRY_COUNT
    return median(timings)


def main() -> None:
    amount = Decimal("-1.23")

    def transaction() -> Transaction:
        return Transaction(
            id="1", amount=amount, posted_date=None, transaction_type="debit"
        )

    print(
        f"Python {platform.python_version()} allocation averages over {MODEL_COUNT:,} records"
    )
    print(f"- Transaction {model_memory(transaction)} bytes")
    print(f"- Position {model_memory(Position)} bytes")
    print(f"- Account {model_memory(lambda: Account(kind=AccountType.BANK))} bytes")
    print(
        f"- Median for {ENTRY_COUNT:,} transactions over {RUNS} parses was {parse_time() * 1000:.1f} ms"
    )


if __name__ == "__main__":
    main()
