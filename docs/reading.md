# Reading statements

Use `ofxkit.load(source)` for a path or a binary or text stream.
Seekable streams are read from the beginning and restored to their original
position. Pipes are consumed from the current position. Use `ofxkit.loads(data)`
for a `bytes` or `str` value already in memory. Both return a
[`Report`](models.md). Prefer bytes or paths so the reader can check the
declared encoding before decoding.

```python
from pathlib import Path

import ofxkit

data = Path("tests/fixtures/bank_medium.ofx").read_bytes()
report = ofxkit.loads(data)
print(report.headers.version, len(report.accounts))
```

## Choosing a format and mode

Set `format="ofx"` (default) or `format="qfx"` explicitly. The filename
does not select the format. Use QFX for [Intuit extensions](standards.md#qfx).

| Mode | Import behavior |
| --- | --- |
| `"strict"` (default) | Validate the declared version, document structure, values and account-scoped transaction IDs. |
| `"compatible"` | Permit known deviations in headers, markup, dates and encodings. Invalid entries still raise `ParseError`. |
| `"recover"` | Attempt the same repairs and skip malformed entries, recording each loss. |

The reader never automatically retries in a more permissive mode.
[Supported versions](standards.md#version-selection) depend on the file headers.
See [error handling](api.md#handling-a-failure) to locate a rejected field,
inspect multiple issues or enable debug logging.

## QFX identifiers

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
assert report.qfx.institution_id == "00010"
assert report.institution is not None and report.institution.id == "001"
```

`report.qfx.institution_id` comes from `INTU.BID`. It is independent of
the OFX institution's `FID`. A missing `INTU.BID` produces a warning on
QFX import and prevents [QFX export](writing.md#writing-qfx).
`report.qfx.user_id` holds the optional `INTU.USERID`.
`report.qfx.extensions` is a snapshot of additional Intuit elements.

## Recovering incomplete statements

Start with strict validation. If a download needs repairs, select
`mode="compatible"`. By default an invalid transaction still stops
the import. Switch to `mode="recover"` to skip malformed entries and continue
reading later ones. For example, recovery skips a transaction with two transfer
destinations and records its index. Both modes reject ambiguous statement
boundaries, including repeated transaction lists, conflicting source accounts,
nested transactions, misplaced pending entries and brokerage entries split
across a list and its parent. Legacy transactions directly under a statement
remain supported when there is no corresponding list.

```python
import ofxkit

report = ofxkit.load(
    "tests/fixtures/synthetic/mixed.ofx",
    mode="recover",
)
for issue in report.diagnostics:
    print(issue.severity, issue.code, issue.account_index, issue.entry_index)
```

This example reports `NONSTANDARD_DATE` for a minute-precision timestamp.
For a known custom date format, pass `date_format="%d%m%y"` in
compatibility mode to read six-digit day, month and year values.

Review [diagnostic codes](standards.md#recovery-and-diagnostics) before
using totals. Account and entry indices start at zero and can be `None`
for issues that apply to a whole file or statement.

- Duplicate transaction IDs within one account produce an error. Both
  records remain in the report. The same ID can occur in separate accounts.
- A missing or invalid bank amount, including `null` and `-null`, rejects
  the transaction. A repeated amount, posting date, transaction ID,
  payee or currency within an entry also makes it ambiguous.
- Each security record needs one nonempty identifier. Compatible mode
  rejects a malformed security. Recovery skips that security and reports its
  zero-based index in the securities list with `account_index=None`.
  Separate securities may share the same identifier.
- Use `report.discarded_count` and `report.is_complete` to check for skipped
  entries. A duplicate ID can give `report.has_errors == True` even if every
  entry was retained. `report.has_warnings` covers repairs and warnings such
  as a missing QFX institution ID.

Recovery can use Beautiful Soup for malformed markup. Unreadable documents
can still raise `ParseError`. A recovered report may need corrections before
it passes [export validation](writing.md).

## Handling uploads

Pass uploaded contents to `loads(data)` or `Editor.loads(data)`. Reserve
path arguments for trusted paths.

| Input | Limit |
| --- | --- |
| Binary data | 16 MiB |
| Decoded text | 16,777,216 characters |
| Header prefix | 65,536 characters |
| Elements | 200,000 |
| Nesting | 64 levels |

All modes reject DTDs, entity declarations, invalid control characters
and unsupported encodings. Parsing builds an in-memory tree. Services
accepting uploads should also limit request size, processing time and memory.
Keep statements, vendor metadata and edited files out of logs.
