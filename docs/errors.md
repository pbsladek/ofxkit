# Error codes

OFX and QFX use the same [diagnostic API](api.md#handling-a-failure).
Each heading below is an `ErrorCategory`. Each code is a member of
`ofxkit.ErrorCode`, a string enum. Use `issue.code` to decide how to handle
the cause, `issue.message` to explain this occurrence and `issue.hint`
for guidance. The exception exposes the first error's code, category and
hint. Inspect its `diagnostics` for all reported issues.

```python
import ofxkit
from ofxkit.enums import Action

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx", mode="recover")
for issue in report.diagnostics:
    if issue.action is Action.DISCARDED:
        print(issue.account_index, issue.entry_index, issue.code, issue.hint)
    elif issue.code is ofxkit.ErrorCode.DUPLICATE_FITID:
        print("Review repeated posted IDs before calculating totals.")
```

## Outcomes

| Action | Meaning |
| --- | --- |
| `REJECTED` | The operation failed. No report or serialized statement was returned. |
| `DISCARDED` | Recovery skipped an entry. Check `report.is_complete` before using totals. |
| `REPAIRED` | The reader changed the representation or treated a field as missing. |
| `RETAINED` | The reader kept the data or continued with a warning, such as a missing QFX institution ID. |

An impossible calendar date in a posted transaction produces `INVALID_DATE`
in all three modes. Strict and compatible imports reject it. Recovery discards
that transaction. A date that can be interpreted only in compatible mode can
instead produce `NONSTANDARD_DATE` with a repair. The editor can open a
compatible document for repair without interpreting each transaction. Call
`document.validate()` to check strict export rules.

A code's severity can depend on the operation. Missing `INTU.BID` warns on
QFX import and prevents QFX export. `DUPLICATE_FITID` is always an error,
including when compatibility or recovery retains both entries. File access
and incorrect Python arguments use their normal Python exceptions.

`RESOURCE_LIMIT` includes a `resource` value when available. The values are
`input_size`, `header_size`, `elements`, `depth` and `recovery_size`.
See the [input limits](reading.md#handling-uploads).

## General

| Code | Guidance |
| --- | --- |
| `OFX_ERROR` | Inspect the individual diagnostics before using this statement. |
| `PARSE_ERROR` | Check the document structure and the declared data version. |
| `VALIDATION_ERROR` | Check the indicated field against the declared data version. |
| `SERIALIZATION_ERROR` | Check the report and validate it before writing. |
| `INCOMPLETE_REPORT` | Review discarded entries before explicitly allowing data loss. |
| `RESOURCE_LIMIT` | Check the input limits and request a smaller statement if needed. |

## Header

| Code | Guidance |
| --- | --- |
| `MISSING_HEADER` | Include all required headers for the selected format. |
| `DUPLICATE_HEADER` | Keep one declaration per header. |
| `INVALID_HEADER` | Check the header syntax and values for the declared version. |
| `NONSTANDARD_HEADER` | Check the original header before exporting. |
| `UNSUPPORTED_VERSION` | Use a supported VERSION for the declared OFXHEADER. |
| `UNSUPPORTED_COMPRESSION` | Request an uncompressed download with COMPRESSION set to NONE. |
| `UNSUPPORTED_SECURITY` | Request an unencrypted download with SECURITY set to NONE. |
| `INVALID_ENCODING` | Check the original bytes against ENCODING, CHARSET or the XML declaration. |
| `ENCODING_MISMATCH` | Review decoded text before relying on the repaired encoding. |

## Markup

| Code | Guidance |
| --- | --- |
| `MALFORMED_MARKUP` | Check nesting and escape literal ampersands as `&amp;`. |
| `UNBALANCED_TAGS` | Match each XML opening tag with its closing tag. |
| `INVALID_CHARACTER` | Check for control characters or an incorrect encoding. |
| `INVALID_ROOT` | Use a single OFX root element. |
| `FORBIDDEN_DECLARATION` | Use a statement without DTD or entity declarations. |
| `LEADING_WHITESPACE` | Place the declaration at the beginning of the document. |
| `RECOVERED_MARKUP` | Review the repaired document for unintended changes. |
| `REPAIRED_END_TAG` | Check that XML elements have matching closing tags. |

## Structure

| Code | Guidance |
| --- | --- |
| `INVALID_STRUCTURE` | Check the parent element and child sequence for this version. |
| `MISSING_REQUIRED_FIELD` | Supply the missing field in its required position. |
| `DUPLICATE_FIELD` | Keep one occurrence of this field in the containing record. |
| `CONFLICTING_FIELDS` | Choose one of the mutually exclusive fields. |
| `INVALID_FIELD_ORDER` | Use the child sequence defined for this version. |
| `UNEXPECTED_FIELD` | Check the parent element, version and selected file format. |

## Field

| Code | Guidance |
| --- | --- |
| `INVALID_FIELD` | Check the field type and its allowed content. |
| `EMPTY_FIELD` | Supply a nonempty value or omit an optional field. |
| `FIELD_TOO_LONG` | Check the length limit for this version. |
| `INVALID_ENUM_VALUE` | Use an allowed value with the exact spelling and case. |
| `INVALID_DATE` | Check the calendar date and use YYYYMMDD or a full OFX timestamp. |
| `INVALID_TIMEZONE` | Check the bracketed UTC offset and its placement after milliseconds. |
| `INVALID_DATE_PRECISION` | Use seconds and exactly three digits for fractional seconds. |
| `ZERO_DATE` | Check whether the missing date is required before exporting. |
| `NONSTANDARD_DATE` | Verify the interpreted date and time zone. |
| `INVALID_DECIMAL` | Use a finite decimal without grouping or currency symbols. |
| `INVALID_INTEGER` | Use the allowed number of ASCII digits. |
| `INVALID_CURRENCY_RATE` | Check the decimal exchange rate in CURRATE. |

## Account

| Code | Guidance |
| --- | --- |
| `AMBIGUOUS_ACCOUNT` | Check that each statement has one matching source account. |
| `AMBIGUOUS_STATEMENT` | Check response boundaries and repeated or misplaced statement lists. |
| `INVALID_ACCOUNT_TYPE` | Use an account type supported by this version. |

## Transaction

| Code | Guidance |
| --- | --- |
| `INVALID_TRANSACTION_AMOUNT` | Supply a decimal TRNAMT without grouping or currency symbols. |
| `MISSING_TRANSACTION_ID` | Supply a nonempty FITID unique within this account. |
| `DUPLICATE_FITID` | Check for repeated posted transactions in this account. |
| `INVALID_CORRECTION` | Supply CORRECTFITID with a CORRECTACTION of DELETE or REPLACE. |
| `INVALID_PENDING_TRANSACTION` | Check pending list placement, transaction type and expiration. |
| `INVALID_LOAN_PAYMENT` | Check that the loan payment components add up to TRNAMT. |

## Investment

| Code | Guidance |
| --- | --- |
| `INVALID_SECURITY_ID` | Check the security identifier and its type in SECID. |
| `INVALID_INVESTMENT_TRANSACTION` | Check the investment transaction type and required fields. |
| `INVALID_POSITION` | Check the position type and required investment fields. |

## Identifier

| Code | Guidance |
| --- | --- |
| `INVALID_IDENTIFIER` | Supply one nonempty scalar identifier. |
| `DUPLICATE_IDENTIFIER` | Keep a single identifier in its designated parent. |

## Qfx

| Code | Guidance |
| --- | --- |
| `MISSING_INSTITUTION_ID` | Include the institution-provided INTU.BID under SONRS for QFX export. |
| `MISPLACED_EXTENSION` | Move the Intuit field to its supported parent. |
| `INVALID_EXTENSION` | Use text or child elements without attributes or mixed content. |
| `FORBIDDEN_CREDENTIAL` | Request a statement without credentials in vendor metadata. |
| `UNKNOWN_VENDOR_EXTENSION` | Review preserved vendor metadata before exporting. |
