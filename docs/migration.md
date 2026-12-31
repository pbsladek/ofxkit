# Migrating from ofxparse or the initial ofxkit prototype

The default reader, writer and editor now validate complete statement files.
Pass `profile="qfx"` for complete statements with Intuit extensions.
Use `profile="compatibility"` for old downloads that need repairs, fragments
without an envelope, custom date formats or partial reports. Read and write
options are independent. XML declarations now populate `report.headers`
and XML input stays XML on export. See [standards support](standards.md).
Existing `strict=False` calls select compatibility mode. Do not combine
`strict` and `profile` in the same call.

Bank amounts of `null` or `-null` previously became zero in compatibility
mode. They now raise `ParseError`. With `profile="compatibility", fail_fast=False`
the reader skips the transaction and reports `INVALID_TRANSACTION_AMOUNT`.
Inspect `report.diagnostics` for duplicate IDs and other recovery issues.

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
| `account.type`, `AccountType.CreditCard` | `account.kind`, `AccountType.CREDIT_CARD` and other string enum values |
| `account.number`, `desc`, `curdef` | `account.account_id`, `account.description`, `statement.currency` |
| `InvestmentAccount.brokerid` | `Account.broker_id` |
| `transaction.type`, `date`, `avail_date` | `transaction_type`, `posted_date`, `available_date` |
| `checknum`, `refnum`, `mcc` | `check_number`, `reference_number`, `merchant_category` |
| `tradeDate`, `settleDate`, `tferaction`, `inv401ksource` | `trade_date`, `settlement_date`, `transfer_action`, `source_401k` |
| `position.date`, `statement.balance_list` | `position.price_date`, `statement.balances` |
| `security`, `security_list`, `uniqueid` | `security_id`, `report.securities`, `security.id.value`. Use `report.find_securities(identifier)` for exact matches. |
| `discarded["content"]` | Inspect `diagnostic.tag`, `diagnostic.index`, and `diagnostic.error`. Raw input is excluded. |

Use `is None` to check for absent optional fields. In particular, an absent
amount and a reported zero have different meanings. The investment parser
preserves source order across cash transactions, different trade types and
positions within their respective lists.

Pass model fields by keyword. To export data, select the columns explicitly.
Slotted models have no instance dictionary, so `vars(record)` will fail.
For example, a bank transaction row can be built with
`{"id": entry.id, "amount": entry.amount, "date": entry.posted_date}`.
Choose date and decimal formatting at the export boundary.
