# Reading statements

Use `ofxkit.load(source)` for a path or a seekable binary or text stream.
The reader restores the stream's original position. Use `ofxkit.loads(data)`
for a `bytes` or `str` value already in memory. Both return a
[`Report`](models.md). Prefer bytes or paths so the reader can check the
declared encoding before decoding.

```python
from pathlib import Path

import ofxkit

data = Path("tests/fixtures/bank_medium.ofx").read_bytes()
report = ofxkit.loads(data)
print(report.headers["VERSION"], len(report.accounts))
```

## Choosing a profile

Choose a profile on each read and write, or once per `Editor` session.
A filename ending in `.qfx` does not select a profile.

| Profile | Behavior |
| --- | --- |
| `"ofx"` (default) | Validate the header, structure, field values and transaction IDs against the declared OFX version. |
| `"qfx"` | Apply the same financial checks and allow [supported Intuit extensions](standards.md#qfx). |
| `"compatibility"` | Accept incomplete statements and attempt repairs to headers, text, markup and dates. |

`strict=True` selects `"ofx"` and `strict=False` selects `"compatibility"`.
Passing both `strict` and `profile` raises `ValueError`. In either strict
profile, a document validation error raises `ofxkit.ParseError` even with
`fail_fast=False`. See the [version table](standards.md#version-selection)
for the supported headers and formats.

## QFX identifiers

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", profile="qfx")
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
`profile="compatibility"`. By default an invalid transaction still stops
the import. Add `fail_fast=False` to skip malformed entries and continue
reading later ones.

```python
import ofxkit

report = ofxkit.load(
    "tests/fixtures/synthetic/mixed.ofx",
    profile="compatibility",
    fail_fast=False,
)
for issue in report.diagnostics:
    print(issue.severity, issue.code, issue.account_index, issue.index)
```

This example reports `NONSTANDARD_DATE` for a minute-precision timestamp.
For a known custom date format, pass `custom_date_format="%d%m%y"` in
compatibility mode to read six-digit day, month and year values.

Review [diagnostic codes](standards.md#recovery-and-diagnostics) before
using totals. Account and entry indices start at zero and can be `None`
for issues that apply to a whole file or statement.

- Duplicate transaction IDs within one account produce an error. Both
  records remain in the report. The same ID can occur in separate accounts.
- A missing or invalid bank amount, including `null` and `-null`, rejects
  the transaction. Duplicate amount, posting date or ID fields in one
  transaction also reject it.
- `statement.discarded_entries` records each rejected entry's tag, source
  index and error. Check `account.warnings` and `statement.warnings` for
  field errors such as a balance replaced with `None`.

Recovery can use Beautiful Soup for malformed markup. Unreadable documents
can still raise `ParseError`. A recovered report may need corrections before
it passes [export validation](writing.md).

## Handling uploads

Pass uploaded contents to `loads(data)` or `Editor().parse(data)`. Reserve
path arguments for trusted paths. The editor constructor treats a string
ending in `.ofx` or `.qfx` without markup as a filename.

| Input | Limit |
| --- | --- |
| Binary data | 16 MiB |
| Decoded text | 16,777,216 characters |
| Header prefix | 65,536 characters |
| Elements | 200,000 |
| Nesting | 64 levels |

All profiles reject DTDs, entity declarations, invalid control characters
and unsupported encodings. Parsing builds an in-memory tree. Services
accepting uploads should also limit request size, processing time and memory.
Keep statements, vendor metadata and edited files out of logs.
