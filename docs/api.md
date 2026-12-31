# Python API

Import the main functions from `ofxkit`. Use Python 3.14 or newer.

| Function | Input | Result |
| --- | --- | --- |
| `load(source)` | File path or binary or text stream | `Report` |
| `loads(data)` | `bytes` or `str` content | `Report` |
| `validate_data(data)` | Statement text or bytes | `ValidationResult` |
| `validate(source)` | Path, stream, bytes or report | `ValidationResult` |
| `dumps(report)` | Report | Unicode text |
| `dump_bytes(report)` | Report | Encoded bytes |
| `dump(report, destination)` | Report and a path or writable binary stream | `None` |

## Keyword arguments

- Readers default to `format="ofx"`. Select `"qfx"` for Intuit fields.
  Writers and `validate(report)` use `report.source.format` unless you
  override it. A new report defaults to OFX.
- `mode` defaults to `"strict"`. Readers support `"compatible"` and
  `"recover"`. Writers and the editor support `"compatible"`.
  [Validation](#validation) always uses strict rules.
- `load` and `loads` accept `date_format` for nonstandard dates outside
  strict mode.
- The three report writers accept `tabs=0` and `allow_data_loss=False`.
  `dump` and `Editor.save` default to `overwrite=False` for paths.

See [reading](reading.md), [report fields](models.md) and
[writing and editing](writing.md) for examples.

## Validation

```python
import ofxkit

result = ofxkit.validate("tests/fixtures/synthetic/bank.qfx", format="qfx")
for error in result.errors:
    print(error.code, error.path, error.account_index, error.entry_index)
result.raise_for_errors()
```

Use `validate_data(text_or_bytes)` for in-memory statements. For file input,
`validate` checks strict import and treats a string as a path. It also
accepts bytes. Pass a report to check whether the report
can be exported, including encoding and completeness. For example, a
missing `INTU.BID` warns during QFX import and blocks QFX export.
Inspect `result.valid`, `result.errors`, and `result.warnings`. The last
two are tuples. `result.raise_for_errors()` raises `ValidationError`
with the first error code and the full `diagnostics` tuple.
The schema validator collects up to 100 independent errors in document
order. An invalid aggregate stops checks of its children. Unreadable
headers, unsafe markup or a serialization failure can stop validation
earlier. File access errors and invalid arguments still raise exceptions.

`report.source` is a frozen `SourceInfo` snapshot. It records the selected
`format`, recognized `version`, input `encoding`, and `diagnostics`. For
text input, encoding comes from the declaration or header defaults. Changing
headers or records leaves the snapshot intact. `report.diagnostics`,
`report.discarded_count` and `report.is_complete` expose the same history.
Each diagnostic has a `code`, `severity`,
`message`, `action` and optional location information. `path` identifies
the relevant tags when known. `account_index` and `entry_index` start at
zero. Entry indices refer to the original transaction, pending or position
list. During report validation, indices refer to the current model, even
when export groups accounts into a different order. Check the
[code reference](standards.md#recovery-and-diagnostics).

## Supported imports

| Module | Responsibility |
| --- | --- |
| `ofxkit` | Functions, editor, common models, options and errors |
| `ofxkit.models` | Financial records, account and statement unions, QFX metadata |
| `ofxkit.enums` | File formats, modes, transaction types, account kinds, diagnostic severity and actions |
| `ofxkit.diagnostics` | `Diagnostic` and `ValidationResult` |
| `ofxkit.editor` | `Editor` and `Element` |
| `ofxkit.exceptions` | Error classes |

Use the names exported by these modules. Modules starting with an
underscore are internal. Import models from `ofxkit.models` instead of its
implementation files. The package ships inline types and a `py.typed` marker.

## Exceptions

Catch `OfxError` for statement processing errors. Each has a machine-readable
`code`. `ParseError` includes `EncodingError`, `StructureError`,
`UnsupportedVersionError`, `ValidationError` and `ResourceLimitError`.
Validation can fail during import or export. `SerializationError` signals a
report that cannot be written, including unacknowledged discarded entries.
Invalid arguments can raise `ValueError` or `TypeError`. Filesystem errors
retain their normal Python types, including `FileExistsError`.
