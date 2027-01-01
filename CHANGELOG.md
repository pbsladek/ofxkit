# Changelog

## Unreleased

### Breaking changes

- **Recovery** — Replace `issue.code == "DISCARDED_ENTRY"` with `issue.action == "discarded"`. The code now identifies the cause, such as `INVALID_DATE`.
- **Diagnostic construction** — Pass an `ofxkit.ErrorCode` member to `Diagnostic` and `OfxError` when specifying `code`. Unknown strings now raise `ValueError`.
- **Diagnostic locations** — Tags are uppercase. Use `issue.tag` for the affected field and `issue.path[0]` for the record type of a discarded entry.
- **Error handling** — Review handlers for `PARSE_ERROR`, `VALIDATION_ERROR`, `INVALID_STRUCTURE` and `INVALID_FIELD`. Use [specific codes](https://github.com/pbsladek/ofxkit/blob/main/docs/errors.md) for individual failures or catch the exception class for a broader group.
- **QFX imports** — Compatible and recovery modes now reject vendor extensions with attributes or mixed text and child elements to prevent data loss. Retained misplaced extensions produce a warning.

### Added

- **Python API** — Use `ofxkit.ErrorCode` and `ofxkit.ErrorCategory` to classify failures. All `OfxError` exceptions expose `diagnostics`, `category` and `hint`.
- **Validation** — Strict errors explain expected values and identify missing, repeated or conflicting fields. Malformed XML includes line and column when available.
- **Logging** — Enable the `ofxkit` logger at `DEBUG` to inspect operation summaries and structured fields on `record.ofxkit`.

### Fixed

- **OFX and QFX** — Duplicate headers now report `DUPLICATE_HEADER` consistently for text, bytes, streams and files.
- **QFX validation** — Independent extension and statement errors are reported together. Credential checks still stop processing immediately.
- **Export** — Early serialization failures identify the affected account and entry when known. Failed byte encoding no longer logs a successful export.

### Security

- **Tracebacks** — Invalid status codes and dates no longer expose rejected field values through chained conversion errors.

## 0.1.0 (2026-12-31)

- Read, edit and write OFX and QFX bank, credit card and investment statements on Python 3.14 and newer.
- Validate seven OFX versions offline with explicit compatibility and recovery modes.
- Preserve decimal amounts, identifiers, corrections and supported Intuit extensions across edits.
- Keep pending transactions separate from posted entries and report discarded records.
