# Migrating from ofxparse or the initial ofxkit prototype

For changes between published ofxkit versions and pending upgrades, see the
[changelog](../CHANGELOG.md).

## Breaking changes in ofxkit

| Previous API | Current API |
| --- | --- |
| `record.replace(memo="x")` | `copy.replace(record, memo="x")` preserves unmodeled fields. |
| `dump(report, text_stream)` | `dumps(report)` returns text. Use a binary stream with `dump()`. |
| Repeating `format="qfx"` for export | The selected import format is retained. Pass an explicit format to override it. |
| Naive UTC for every timestamp | [Local dates and explicit offsets](models.md#dates-and-offsets). Use `astimezone(UTC)` for aware timestamps. |
| `Report(headers={...})` | `Report(headers=Headers.for_version(OfxVersion.V230))` for XML 2.3 or `Headers(mapping)` for custom fields. |
| Writable diagnostic history | Read-only `report.source` and `report.diagnostics`. |
| `from ofxkit.api import load` | `from ofxkit import load` |
| `profile="qfx"` | `format="qfx"` |
| `strict=True`, `profile="ofx"` | Default strict OFX |
| `strict=False`, `profile="compatibility"` | `mode="compatible"` |
| `strict=False, fail_fast=False` | `mode="recover"` |
| `custom_date_format` | `date_format` in compatible or recovery mode |
| `Account(kind=...)` | `BankAccount()`, `CreditCardAccount()` or `InvestmentAccount()` |
| `AccountRef` | `BankAccountRef` or `CreditCardAccountRef` from `ofxkit.models` |
| `AccountType`, `Signon` | `AccountKind`, `SignOn` |
| `Statement`, `Transaction` constructors | `BankStatement`, `BankTransaction` |
| `entry.id`, `entry.transaction_type`, `entry.correct_fitid` | `entry.fitid`, `entry.type`, `entry.correction_fitid` |
| `Issue`, `warnings`, `discarded_entries` | `report.diagnostics` and `report.discarded_count` |
| `Editor(path)`, `Editor(data)` | `Editor.load(path)`, `Editor.loads(data)` |
| Dynamic tag attributes and `reload_xml()` | [Explicit element methods and one live tree](writing.md#editing-tags) |
| `str(document)`, `document.write(path)` | `document.dumps()`, `document.save(path)` |
| Implicit file replacement | `overwrite=True` on path writes |
| Export after skipping entries | Review diagnostics, then explicitly set `allow_data_loss=True` |

Use `ofxkit.models` for specialized types. See the [public API](api.md)
for supported imports. The old parser and writer implementation modules
are private. Bank amounts of `null` or `-null` raise `ParseError` unless
recovery skips the entry and reports `INVALID_TRANSACTION_AMOUNT`.

## Moving from ofxparse

The public API changed before the first release. Use the top-level imports
in [the examples](../README.md). There are no compatibility aliases.

| Previous spelling | Current API |
| --- | --- |
| `OfxParser.parse(stream)`, `OfxParser.loads(data)` | `load(stream)`, `loads(data)`. A path also works with `load`. |
| `OfxPrinter(...).write()`, `writeToFile` | `dump(report, destination)` or `dumps(report)` |
| `OfxParserException` | `ParseError` |
| `ofxkit.ofxutil.OfxUtil` | `ofxkit.editor.Editor` |
| `Ofx.account` | `Report.first_account`, which can be `None` |
| `report.trnuid`, `report.status` | `account.response.transaction_id`, `account.response.status`, or `report.unmatched_responses` for responses without statements |
| `signon.code`, `signon.success` | `signon.status.code`, `signon.status.success` |
| `account.institution`, `institution.fid` | `report.institution`, `institution.id` |
| `account.type`, `AccountType.CreditCard` | `account.kind`, `AccountKind.CREDIT_CARD` and other string enum values |
| `account.number`, `desc`, `curdef` | `account.account_id`, `account.description`, `statement.currency` |
| `InvestmentAccount.brokerid` | `InvestmentAccount.broker_id` |
| `transaction.type`, `date`, `avail_date` | `type`, `posted_date`, `available_date` |
| `checknum`, `refnum`, `mcc` | `check_number`, `reference_number`, `merchant_category` |
| `tradeDate`, `settleDate`, `tferaction`, `inv401ksource` | `trade_date`, `settlement_date`, `transfer_action`, `source_401k` |
| `position.date`, `statement.balance_list` | `position.price_date`, `statement.balances` |
| `security`, `security_list`, `uniqueid` | `security_id`, `report.securities`, `security.id.value`. Use `report.find_securities(identifier)` for exact matches. |
| `discarded["content"]` | Inspect `diagnostic.tag`, `diagnostic.entry_index`, and `diagnostic.message`. Raw input is excluded. |

Use `is None` to check for absent optional fields. In particular, an absent
amount and a reported zero have different meanings. The investment parser
preserves source order across cash transactions, different trade types and
positions within their respective lists.

Pass model fields by keyword. To export data, select the columns explicitly.
Slotted models have no instance dictionary, so `vars(record)` will fail.
For example, a bank transaction row can be built with
`{"id": entry.fitid, "amount": entry.amount, "date": entry.posted_date}`.
Choose date and decimal formatting at the export boundary.
