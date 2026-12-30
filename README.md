# ofxkit

ofxkit reads OFX and QFX statements from banks, credit cards, and brokerages.
It supports legacy OFX 1.x SGML and OFX 2.x XML, including statements for
multiple accounts. It requires Python 3.14 or newer.

This is an independent fork of [ofxparse 0.21](https://github.com/jseutter/ofxparse/tree/25aa80072be71da9f4ea0924ae1d1aaea2d5820c).
The parser, models, writer, editor, merchant categories, and test corpus derive
from that project. See [LICENSE](LICENSE), [AUTHORS](AUTHORS), the
[upstream review](docs/upstream.md), and the [migration guide](docs/migration.md).

## Read a statement

Run `uv sync --locked` in the checkout. Try these examples with `uv run python`
from the project root. The example files are available in the repository only.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/mixed.ofx")
for account in report.accounts:
    if account.statement is None:
        continue
    for entry in account.statement.transactions:
        if isinstance(entry, ofxkit.Transaction):
            print(entry.posted_date, entry.amount, entry.payee)
        else:
            print(entry.trade_date, entry.security_id, entry.units, entry.total)
```

| Function | Input and result |
| --- | --- |
| `load(source)` | Read a path or seekable binary or text stream and return a `Report`. The original stream position is restored. |
| `loads(data)` | Parse `bytes` or `str` already in memory and return a `Report`. |
| `dump(report, destination)` | Write to a path, binary stream or standard text stream. |
| `dumps(report)` | Return a Unicode string of OFX 1.x SGML. |

Prefer paths or bytes so the reader can detect encodings. Both readers accept
keyword options `fail_fast` and `custom_date_format`. For example, use
`custom_date_format="%d%m%y"` for a bank that supplies six-digit dates.

## Understand the result

- `report.accounts` preserves document order. The computed `report.first_account`
  returns `None` when the list is empty. Account listings can have no statement.
- `account.kind` is `AccountType.BANK`, `CREDIT_CARD`, or `INVESTMENT`.
  `account.account_type` is the bank's category, such as `CHECKING`.
  Identifiers like `account.account_id` are strings and retain leading zeros.
- `report.institution` holds institution details. Check `report.signon.status`
  when sign-on information is present. Each statement's response ID and status
  live on `account.response`. Responses without a statement, including server
  errors, appear in `report.unmatched_responses`.
- `statement.currency` is the statement currency. Bank and card statements
  expose `balance`, `balance_date`, `available_balance` and `available_balance_date`.
  Optional scalar fields default to `None`. Collections default to empty lists.
- Money and units use `Decimal`. Missing investment amounts stay `None` and
  explicit zeros remain zero. Bank transactions require an amount. The legacy
  bank markers `null` and `-null` for non-monetary rate changes count as zero.
- Dates are naive `datetime` values. Explicit offsets are converted to UTC.
  Date-only, minute-precision and second-precision timestamps are accepted.
  Zero dates are represented by `None`.

### Bank and card transactions

| OFX field | Python attribute |
| --- | --- |
| FITID, TRNTYPE, TRNAMT | `id`, `transaction_type` (lowercase), `amount` |
| DTPOSTED, DTUSER, DTAVAIL | `posted_date`, `user_date`, `available_date` |
| NAME, MEMO | `payee`, `memo` |
| CHECKNUM or CHKNUM, REFNUM | `check_number`, `reference_number` |
| SIC | `sic` and the computed `merchant_category` |
| BANKACCTTO or CCACCTTO | `account_to`, an `AccountRef` when present |
| CURRENCY, ORIGCURRENCY | `currency`, `original_currency` with `symbol` and `rate` |

### Investments

An `InvestmentStatement` has positions and an ordered mix of
`InvestmentTransaction` records and bank-style cash movements. Check the
entry type before accessing `trade_date`, `settlement_date`, `commission`,
`fees` or `total`. Positions expose `units`, `unit_price`, `price_date` and
`market_value`. A `SecurityId` includes both the identifier and its type.
Lookups return all exact matches because some files reuse an identifier.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/vanguard.ofx")
for account in report.accounts:
    if isinstance(account.statement, ofxkit.InvestmentStatement):
        for position in account.statement.positions:
            if position.security_id is not None:
                matches = report.find_securities(position.security_id)
                print([security.ticker for security in matches])
```

### Recovery

By default, invalid entries raise `ofxkit.ParseError`. With `fail_fast=False`,
check account and statement `warnings` and statement `discarded_entries`
before relying on totals. Each rejected entry produces a `Diagnostic` with
a tag name, zero-based index in the source transaction or position sequence,
and an error message. Diagnostics omit source values and parse trees.
Unreadable documents can still raise exceptions.

## Write or edit

```python
import ofxkit

report = ofxkit.load("tests/fixtures/checking.ofx")
statement = report.accounts[0].statement
assert isinstance(statement, ofxkit.Statement)
statement.transactions[0].memo = "Reviewed"
text = ofxkit.dumps(report)
assert ofxkit.loads(text) == report
```

Use `ofxkit.dump(report, "edited.ofx")` to write a file. Paths and binary streams
use the OFX encoding. For text streams, the caller controls the encoding and
newline translation. Both writers support `tabs=1` for additional indentation.

The writer handles bank and credit card statements. It rejects investment
statements and accounts without statements. Unmodeled tags and discarded
entries can be lost. Keep the original file.

For tag-level edits, use `from ofxkit.editor import Editor` and open a document
with `document = Editor(path)`. Edit `document["stmttrn"][0].memo` or modify
`document.xml` directly. After direct XML edits call `document.reload_xml()`
before `document.write("edited.ofx")`.

## Development

The checkout pins Python 3.14 in `.python-version`. CI checks 3.14 and 3.15.
The package includes inline type annotations and a `py.typed` marker.
Models are slotted, keyword-only dataclasses. Transactions, accounts and
statements are editable. Value objects such as statuses, currency and
security identifiers are frozen.

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run --offline --locked coverage run -m pytest -W error
uv run coverage report
uv run coverage json
uv run python scripts/check_coverage.py
uv run python scripts/benchmark.py
uv build
uv run python scripts/check_dist.py
```

CI requires 95% combined coverage and 90% branch coverage, then checks the
installed wheel's API and types. The benchmark records average allocations
including list storage with shared scalar inputs and median parsing time
for synthetic data. Timings are informational. Compare runs on the same
machine and interpreter. See the [fixture policy](docs/fixtures.md) before
adding or changing statements.
