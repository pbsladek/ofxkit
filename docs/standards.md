# OFX statement validation

See the [local reference index](../references/ofx/README.md) for the original
specifications, schemas and checksums from the
[FDX OFX Work Group](https://financialdataexchange.org/about-fdx/ofx-work-group/).
The validator runs offline. Its scope is statement response files, including
sign-on, bank and card statements, brokerage statements, account information
and securities lists. It does not implement every service in OFX. Requests,
bill payment, tax, encryption and compression are outside this scope.
QFX files can contain proprietary extensions.

## Version selection

| Header | Versions | Reference |
| --- | --- | --- |
| SGML 100 | 102, 103, 160 | [1.0.2 DTDs](https://financialdataexchange.org/wp-content/uploads/2025/12/ofx1.0.2spec.zip), [1.0.3 DTDs](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX1.0.3.zip), [1.6 specification and DTD](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX1.6.zip) |
| XML 200 | 203, 211, 220, 230 | [2.0.3](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX2.0.3.zip), [2.1.1](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX2.1.1.zip), [2.2](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-2.2.0-schema.zip), [2.3](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX.v2.3.zip) |

The file header version and the data version are distinct. SGML needs all
nine headers, starting with OFXHEADER and ending with a blank line. XML
needs the XML declaration followed by the OFX processing instruction and
its five required fields. The XML writer qualifies only the document root
with the schema namespace. The reader also accepts the unqualified root
shown in the specification examples. XML documents use XML character
references and must be well formed.

Strict validation follows [OFX Banking 2.3](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf)
sections 2.2–2.4, 3.2, 11.4 and the corresponding investment and securities
message definitions. The reader checks the supplied version before parsing
the document. It never retrieves a schema specified in an input file.
For legacy extensions, OFX 1.6 section 2.3.1 calls for skipping unrecognized
elements along with their contents when importing a report. Strict XML rejects
unknown elements. The strict editor and writer reject unknown elements in
either format to avoid silently dropping data when saving. See the QFX
exceptions below.

## Data handling

- A statement needs its response wrapper, status, currency, source account
  and ledger balance for bank and card accounts. A transaction list needs
  both boundary dates. An absent list represents a balance-only statement.
- Transaction IDs are checked within an account in a single file. The caller
  handles deduplication between downloads and applies corrections to its
  stored history. A correction includes both the previous ID and action.
- Pending transactions are a separate snapshot. Only pending transactions
  can use HOLD and only a hold can carry an expiration timestamp.
  OFX 2.3 defines the list boundaries in `OFX_Banking_Messages.xsd` and
  `OFX_Investment_Messages.xsd`. See `StatementTransaction` and
  `PendingTransaction` in `OFX_Common.xsd` for field cardinality, and
  `InvestmentTransaction` and `InvestmentBankTransaction` in
  `OFX_Investment.xsd` for trade identifiers and brokerage cash entries.
  The corresponding list types are `BankTransactionList`,
  `PendingTransactionList`, `InvestmentTransactionList` and
  `InvestmentPositionList`. Balance dates belong to `LedgerBalance` or
  `AvailableBalance` in `OFX_Common.xsd`.
- OFX 2.3 `OFX_SecuritiesList.xsd` defines `SecurityList` and
  `GeneralSecurityInfo`. Each security has its own `SECINFO` with a
  `SECID` of type `SecurityId` from `OFX_Common.xsd`. Compatible imports
  also accept an unwrapped `SECINFO` or a direct `UNIQUEID` field.
- A decimal may have a sign and a decimal point or comma. The 32-character
  limit includes punctuation. Group separators and exponents are invalid.
  The writer uses fixed-point notation and rejects unsupported precision.
  OFX 2.3 `OFX_Common.xsd` permits a fraction without a leading zero in
  `AmountType`. The writer omits that zero when needed to fit 32 characters.
- Date-times have a date, optionally followed by six time digits, then
  optionally milliseconds and a GMT offset. Strict offsets range from
  −12 to +12 hours. Python cannot represent second 60. The reader maps
  recorded leap seconds to the next second in the supplied offset,
  preserving milliseconds. The writer retains an unchanged leap second.
  OFX 2.3 `OFX_Common.xsd` defines date precision in `DateTimeType` and
  the placement of `DTUSER` before `TRNAMT` in `StatementTransaction`.
  Editor insertions follow the selected version's field sequence.
  Update the boundary dates in `_codec/dates.py` with the
  [IERS leap second history](https://hpiers.obspm.fr/iers/bul/bulc/Leap_Second_History.dat)
  when another leap second is announced.
- A brokerage statement uses `INVSTMTRS`. Its snapshot date is independent
  of the transaction date range. The investment list places trades before
  `INVBANKTRAN` cash entries. OFX 1.6 puts a buy or sell reversal inside
  `INVBUY` or `INVSELL`. XML uses `INVTRAN`. See the investment and securities
  definitions in `OFXINV.DTD`, `ofx160.dtd` and `OFX_Investment*.xsd`.
- For XML account listings, `OFX_Common.xsd` assigns `ServiceStatus2Enum`
  to the presentment service. Only that service allows `REJECTED` in
  `SVCSTATUS`. OFX Banking 2.3 §11.3.8 specifies five digits at most for
  both initial and remaining loan payment counts. XML `DateTimeType`
  puts the offset bracket immediately after the milliseconds.

## Round trips

The model writer merges edited values with retained fields at their original
aggregate. This keeps nested content such as `PAYEE`, repeated `IMAGEDATA`,
`LOANPMTINFO`, `OFXEXTENSION`, security attributes and retirement plan details.
A list is rebuilt from its current records. Deleted and discarded entries stay
out. A structured payee keeps its address when the name changes. Clearing its
name removes the entire payee. Services sharing an account listing must agree
on the description. Listings keep the original order of modeled and
retained services, including the repeating service choice in OFX 2.3
`OFX_Common.xsd` type `AccountInfo`.

This preserves statement data across edits. Serialization normalizes headers,
indentation, dates and decimal spelling. Comments, lexical formatting, rejected
records and the sign-on fields `USERKEY`, `TSKEYEXPIRE`, `SESSCOOKIE` and
`ACCESSKEY` are excluded. Use the editor for changes to individual unmodeled
tags. It retains sign-on data, so review the result before sharing.

## QFX

The `qfx` format is an ofxkit interoperability policy. It validates the
underlying statement against the selected OFX version. It isolates Intuit
extensions so their contents cannot supply a missing payee, amount or
institution identifier. It rejects other unknown fields, even in SGML.
Strict OFX validation rejects Intuit tags in XML. In SGML it can read
supported Intuit extensions and write the two sign-on identifiers.
Use `format="qfx"` on import to preserve additional Intuit tags on export.

Only direct children of `SONRS` supply `INTU.BID` and `INTU.USERID`.
An identifier must be unique and nonempty when present. The QFX writer
requires `INTU.BID`. The user ID is optional. Neither identifier is checked
against an external institution directory. To update the identifiers, use
`copy.replace(report.signon, ...)` with `intuit_id` or `intuit_user_id`
and assign the result back to `report.signon`.

Other `INTU.*` elements can appear in supported sign-on, response, account,
statement, transaction, balance and investment aggregates. See
[`_qfx.py`](../src/ofxkit/_qfx.py) for the allowed parents.
An extension can hold text or child elements. Attributes, mixed content
and embedded credential fields are rejected on QFX import in every mode.
The editor checks for embedded credentials and conflicting sign-on
identifiers when opening and saving a document. Compatible and recovery
imports warn when retaining a misplaced extension. Strict validation reports
independent extension and statement problems together when safe. Embedded
credentials stop processing immediately.
`report.qfx.extensions` records each original element's name, parent path,
zero-based sibling index, value and children. The snapshot stays unchanged
when you edit the report. Retained elements follow their records on export.
The SGML writer uses explicit closing tags inside Intuit extensions so a
single name can represent both a text value and an aggregate.

## Recovery and diagnostics

Use `mode="compatible"` for incomplete headers, leading whitespace
before XML and some missing end tags. For byte input the reader can recover
UTF-8 mislabeled as a legacy encoding and Windows-1252 in undeclared legacy
SGML. Review the text after an encoding repair. Arbitrary malformed markup
has no lossless guarantee. Input size and declaration checks always apply.
A misplaced XML declaration fails before fallback parsing in every mode.

`report.diagnostics` contains value-free diagnostics. The editor exposes reader
issues on `document.diagnostics`. An error can indicate a retained duplicate
or a discarded entry. Check the [error code and action](errors.md) before using the statement.

| Code | Severity | Meaning |
| --- | --- | --- |
| `DUPLICATE_FITID` | error | A posted ID repeats within an account. Strict validation rejects it. Compatible and recovery modes retain both. |
| `INVALID_TRANSACTION_AMOUNT` | error | An invalid amount was rejected or recovery skipped the entry. |
| `MISSING_INSTITUTION_ID` | warning or error | A missing sign-on `INTU.BID` warns on QFX import and prevents QFX export. |
| `UNKNOWN_VENDOR_EXTENSION` | warning | Additional Intuit data is available for inspection. |
| `ZERO_DATE`, `NONSTANDARD_DATE` | warning | A zero date became `None` or a nonstandard date was parsed. |
| `INVALID_DATE`, `INVALID_DECIMAL`, `EMPTY_FIELD` | warning or error | Check the field, action and location. |
| `INVALID_FIELD_ORDER`, `UNEXPECTED_FIELD`, `INVALID_STRUCTURE` | error | Check the field sequence, required tags and version. |
| `INCOMPLETE_REPORT` | error | Recovery discarded entries and the export needs explicit acknowledgment. |
| `ENCODING_MISMATCH` | warning | The reader recovered text using a different encoding. |
| `MISSING_HEADER`, `NONSTANDARD_HEADER`, `LEADING_WHITESPACE` | warning | The reader accepted irregular document headers or a leading prefix. |
| `REPAIRED_END_TAG`, `RECOVERED_MARKUP` | warning | The reader supplied a closing tag or used fallback markup handling. |

## Maintaining the rules

`src/ofxkit/_validation/statement_rules.json` records the statement constraints
derived from the DTDs and XSDs above. The `children` entries give ordered
child names, alternatives and repetition counts. The `values` entries give
enumerations, maximum text lengths (A), maximum digit counts (N), dates,
decimal values, non-negative values or empty responses. Where versions
differ, each key lists the applicable data versions. Cross-field checks
live in `_validation/rules.py`. Keep the constraints and regression cases in
`tests/test_standard.py` together when adding support for a new version.

When the verified downloads are available, run the offline audit.

```sh
uv run --offline --locked python scripts/audit_ofx.py
```

The audit compares the supported response subset with each archive, including
ordered aggregate rules, scalar types, enumerations and lengths where defined.
The 1.0.2 and 1.0.3 DTDs use generic scalar types. The audit checks those
categories, while exact lengths require the companion documents. The SGML
tables use the 1.6 language and currency lists. For `COUPONFREQ` the 1.6
debt security definition in the specification takes precedence over the DTD
annotation. The investment amount sign rules also come from the specification.
The audit excludes unsupported message sets and encrypted contact data.

With the [verified archives](../references/ofx/README.md) and `xmllint`
installed, run the additional checks locally.

```sh
uv run --offline --locked python -m scripts.check_statements --references
```

The command verifies and extracts the archives into a temporary directory,
audits the rules and generates statements from the audited DTD and XSD
sequences. It uses the supported message wrappers and packaged scalar
constraints. For SGML, it checks round trips with the DTD-audited rules.
For XML, it also checks editor and model output with the matching XSD
using `xmllint --nonet`. It removes Intuit extensions from the XML copy
for XSD validation and requires rejection of a missing balance amount.
This optional check keeps the official files local. CI uses the packaged
rules without downloads.
