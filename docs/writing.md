# Writing and editing

Use `ofxkit.dumps(report)` for a Unicode string or `ofxkit.dump(report, destination)`
for a path or writable stream. Both accept `profile` and `tabs`. The default
profile validates the completed OFX document before writing. The import
profile applies only to the read.

## Editing a transaction

Change a record in place to keep optional fields such as payee addresses,
images, loan components and investment fees.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/bank_medium.ofx")
statement = report.accounts[0].statement
assert isinstance(statement, ofxkit.Statement)
statement.transactions[0].memo = "Reviewed"

text = ofxkit.dumps(report)
saved = ofxkit.loads(text)
assert saved == report
```

Use `dataclasses.replace` to copy a record with selected changes.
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

Pass `profile="qfx"` to the writer. ofxkit requires a nonempty sign-on
`INTU.BID` and never derives it from `FID`. The optional `INTU.USERID` and
other supported Intuit fields stay with the records that contain them.
Successful export does not guarantee acceptance by Quicken.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", profile="qfx")
text = ofxkit.dumps(report, profile="qfx")
saved = ofxkit.loads(text, profile="qfx")
assert saved.qfx == report.qfx
```

See [QFX rules](standards.md#qfx) for changing sign-on identifiers.
Use the editor for changes to individual vendor tags.

## Editing tags

`Editor` keeps a single profile for reading and writing. Use
`document["stmttrn"]` to find all matching descendants. The `nodes`
property groups direct children by name. Reading a missing child as an
attribute creates it, so use `nodes.get()` for inspection.

```python
from ofxkit.editor import Editor

document = Editor("tests/fixtures/synthetic/bank.qfx", profile="qfx")
document["stmttrn"][0].memo = "Reviewed"
text = str(document)
```

Assign tag attributes or use `add_tag` and `del_tag`. The editor preserves
interleaved tags and rejects mixed text and child elements. To edit the
underlying ElementTree instead, change `document.xml` and call
`document.reload_xml()` to rebuild the tag tree. Reloading replaces edits
made through tag attributes. Use `document.write("edited.qfx")` to save.

## Output and validation

- `report.headers` selects SGML or XML and the data version. Empty headers
  default to OFX 1.0.2. XML output uses UTF-8. Paths and binary streams
  use the document encoding. Text streams control their own encoding and
  newline translation. Set `tabs=1` for one extra level of indentation.
- The model writer converts timezone-aware dates to UTC. Strict profiles
  reject blank transaction IDs, non-finite amounts and unsupported
  precision. Use `profile="compatibility"` on export only when the output
  can omit strict document validation.
- `dump` and `Editor.write` replace an existing file atomically using a
  private temporary file in the destination directory. On POSIX the new
  file is accessible only to its owner. Symbolic links and special files
  are refused. Streams may contain partial data after a write error.
- Model equality excludes retained markup and diagnostics. Keep the original
  if you need exact bytes, comments or discarded records. The editor retains
  sign-on data that the model writer omits. Review the
  [round-trip rules](standards.md#round-trips) before sharing a file.
