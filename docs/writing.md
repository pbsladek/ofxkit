# Writing and editing

Use `ofxkit.dumps(report)` for a Unicode string or `ofxkit.dump(report, destination)`
for a path or writable binary stream. `ofxkit.dump_bytes(report)` returns bytes
in the statement's encoding. Each export defaults to strict OFX validation,
independently of the options used to read the file.

If recovery skipped entries, exports raise `SerializationError` with code
`INCOMPLETE_REPORT`. Check `report.diagnostics` and reconcile your totals.
Only then use `allow_data_loss=True` to export the remaining entries.
This flag leaves document validation enabled. To replace an existing file,
pass `overwrite=True`. Both safeguards require boolean values. Passing
a string such as `"false"` raises `TypeError`.

A ledger or available balance needs both an amount and an as-of date.
If recovery retained only one, compatible export keeps that field and
strict export rejects the incomplete balance. To remove the optional
available balance, clear both `available_balance` and `available_balance_date`.

## Editing a transaction

Change a record in place to keep optional fields such as payee addresses,
images, loan components and investment fees.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/bank_medium.ofx")
statement = report.accounts[0].statement
assert isinstance(statement, ofxkit.BankStatement)
statement.transactions[0].memo = "Reviewed"

text = ofxkit.dumps(report)
saved = ofxkit.loads(text)
assert saved == report
```

Use `copy.replace(entry, memo="Reviewed")` for a shallow copy that preserves
unmodeled fields. Assign the copy back to the list to replace the entry.
`dataclasses.replace()` copies public dataclass fields and can lose retained
markup. Lists and nested objects are shared by shallow copies.
Constructing a new record starts with only the fields you supply. A new
account needs a matching statement. An imported account listing can be
written back without a statement.

## Editing an investment

Investment transactions and bank-style cash movements share one list.
Check the [record type](models.md#investments) before editing.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/fidelity.ofx")
statement = report.accounts[0].statement
assert isinstance(statement, ofxkit.InvestmentStatement)
for trade in statement.transactions:
    if isinstance(trade, ofxkit.InvestmentTransaction):
        trade.memo = "Reviewed"
        break

assert ofxkit.loads(ofxkit.dumps(report)) == report
```

## Writing QFX

The writer remembers an explicit QFX import. For a new report, pass
`format="qfx"` to the writer. ofxkit requires a nonempty sign-on
`INTU.BID` and never derives it from `FID`. The optional `INTU.USERID` and
other supported Intuit fields stay with the records that contain them.
Successful export does not guarantee acceptance by Quicken.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
text = ofxkit.dumps(report)
saved = ofxkit.loads(text, format="qfx")
assert saved.qfx == report.qfx
```

See [QFX rules](standards.md#qfx) for changing sign-on identifiers.
Use the editor for changes to individual vendor tags.

## Editing tags

The editor holds a single live XML tree. Use `find(name)` for the first
matching descendant or `findall(name)` for all matches. `get_text(name)`
and `set_text(name, value)` operate on direct children. A missing lookup
returns `None` and leaves the document unchanged.

```python
from ofxkit.editor import Editor

document = Editor.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
entry = document.find("STMTTRN")
assert entry is not None
entry.set_text("MEMO", "Reviewed")
assert document.validate().valid
text = document.dumps()
```

`add(name, value)` and `set_text(name, value)` insert new recognized fields
in schema order when the version is known. Unknown fields are appended.
Existing children keep their order. Both `get_text` and `set_text` raise
`StructureError` for repeated fields or fields with child elements. Use
`findall` to inspect repeated elements. Changes to `document.xml` take
effect immediately. The tree must have a single `OFX` root.

| Method | Result |
| --- | --- |
| `require(name)` | One direct child. Raises `StructureError` if missing or repeated. |
| `get_decimal(name)`, `get_datetime(name)` | A `Decimal`, `date`, or `datetime`. A missing child returns `None`. |
| `set_decimal(name, value)`, `set_datetime(name, value)` | Format and write one scalar field. |
| `remove_field(name)` | Remove a unique direct child if present. |
| `remove(child)` | Remove a specific child, including one of several repeated entries. |

`document.dump_bytes()` returns the encoded document.

`document.validate()` checks strict export even after a compatible read.
`document.save(path)` uses the editor's format and mode. The editor never
performs entry recovery.

## Output and validation

- `report.headers` selects SGML or XML and the data version. Empty headers
  default to OFX 1.0.2. XML output uses UTF-8. Paths and binary streams
  use the document encoding. Use `dumps()` for text. Set `tabs=1` for
  one extra level of indentation.
- The writer retains day-only dates, unchanged timestamp precision and
  explicit offsets. For edited timestamps it writes the numeric offset
  in hours. Strict exports
  reject blank transaction IDs, non-finite amounts and unsupported
  precision. Use `mode="compatible"` on export only when the output
  can omit strict document validation.
- With `overwrite=True`, `dump` and `Editor.save` replace a file atomically using a
  private temporary file in the destination directory. On POSIX the new
  file is accessible only to its owner. Symbolic links and special files
  are refused. Streams may contain partial data after a write error.
- Model equality excludes retained markup and diagnostics. Keep the original
  if you need exact bytes, comments or discarded records. The editor retains
  sign-on data that the model writer omits. Review the
  [round-trip rules](standards.md#round-trips) before sharing a file.
