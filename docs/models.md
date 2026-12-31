# Report fields

[`load` and `loads`](reading.md) return a `Report`. A file can contain
several accounts and more than one statement for the same account.

## Accounts and statements

`ofxkit.models.Account` is a union of `BankAccount`, `CreditCardAccount` and
`InvestmentAccount`. Use `isinstance` with a concrete class to narrow the type.
Only bank accounts have `routing_number`, `branch_id` and `account_type`.
Only investment accounts have `broker_id`.

| `account.statement` | Contents |
| --- | --- |
| `BankStatement` | Posted bank or card transactions, pending transactions and balances |
| `InvestmentStatement` | Trades, cash movements, positions and brokerage balances |
| `None` | An account listing without statement data |

- `report.accounts` preserves document order. The computed `report.first_account`
  returns `None` when the list is empty. Account listings can have no statement.
- `account.kind` is `AccountKind.BANK`, `CREDIT_CARD`, or `INVESTMENT`.
  `BankAccount.account_type` is the bank's category, such as `CHECKING`.
  Identifiers like `account.account_id` are strings and retain leading zeros.
- `report.institution` holds institution details. Check `report.signon.status`
  when sign-on information is present. Each statement's response ID and status
  live on `account.response`. Responses without a statement, including server
  errors, appear in `report.unmatched_responses`.
- `statement.currency` is the statement currency. Bank and card statements
  expose `balance`, `balance_date`, `available_balance` and `available_balance_date`.
  Optional scalar fields default to `None`. Collections default to empty lists.
- Money and units use `Decimal`. Missing investment amounts stay `None` and
  explicit zeros remain zero. Bank transactions require a numeric amount.
  The markers `null` and `-null` are invalid in every mode.
- Decimal fields require `Decimal` at construction, on assignment and
  when using `copy.replace()`. Construct amounts from strings to preserve
  decimal precision.

## Headers

`report.headers` and `document.headers` are editable `Headers` mappings.
Read `version`, `is_xml`, `is_sgml`, `encoding` and `charset` as properties.
The mapping retains original fields, including unknown compatibility
headers. An unrecognized or missing version returns `None`.

Use `ofxkit.Headers.for_version(ofxkit.OfxVersion.V230)` to create a
complete set of OFX 2.3 headers. Changing headers alone does not convert
records between versions. Validate the result. The version enum exposes
`is_xml` and `supports_pending`.

## Dates and offsets

A day without a time is a Python `date`. A timestamp is a `datetime`,
which is a subclass of `date`. Check for `datetime` first. Explicit
offsets produce aware timestamps in the statement's local time. Timestamps
without offsets remain naive. Compatibility mode also accepts minute
precision and maps zero dates to `None`.

```python
from datetime import UTC, datetime
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
for account, entry in report.iter_transactions():
    posted = entry.posted_date
    if isinstance(posted, datetime) and posted.tzinfo is not None:
        print(posted.date(), posted.astimezone(UTC))
```

## Finding accounts and transactions

`report.bank_accounts`, `report.credit_card_accounts` and
`report.investment_accounts` return new lists of the existing records.
Change `report.accounts` to add or remove accounts. Each account's
`identity` is a frozen, hashable snapshot of its kind, institution,
account ID and applicable routing, branch, broker and account type fields.
The account's institution is captured on import. `report.institution`
controls sign-on output. Missing identifiers can make matches ambiguous.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
for account in report.find_accounts(account_id="DEMO", kind=ofxkit.AccountKind.BANK):
    if account.statement is not None:
        matches = account.statement.find_transactions(fitid="0001")
        assert len(matches) == 1
```

Both lookups return all exact matches in list order. Transaction lookup
includes brokerage cash and trades. Pending entries have no FITID.

## Iterating across accounts

Each method yields `(account, record)` pairs in report order. Account
listings without statements are skipped.

| Method | Records |
| --- | --- |
| `iter_transactions()` | Posted bank and card transactions and brokerage cash movements |
| `iter_pending_transactions()` | Pending bank and card transactions only |
| `iter_investment_transactions()` | Investment transactions excluding cash movements |
| `iter_positions()` | Brokerage positions |

Use `account.statement.transactions` to retain the interleaving of trades
and cash movements within one brokerage statement.

## Bank and card transactions

| OFX field | Python attribute |
| --- | --- |
| FITID, TRNTYPE, TRNAMT | `fitid`, `type` (lowercase), `amount` |
| DTPOSTED, DTUSER, DTAVAIL | `posted_date`, `user_date`, `available_date` |
| NAME, EXTDNAME, MEMO | `payee`, `extended_name`, `memo` |
| CORRECTFITID, CORRECTACTION | `correction_fitid`, `correct_action` |
| SRVRTID, PAYEEID | `server_id`, `payee_id` |
| CHECKNUM or CHKNUM, REFNUM | `check_number`, `reference_number` |
| SIC | `sic` and the computed `merchant_category` |
| BANKACCTTO or CCACCTTO | `account_to`, a `BankAccountRef` or `CreditCardAccountRef` when present |
| CURRENCY, ORIGCURRENCY | `currency`, `original_currency` with `symbol` and `rate` |

A correction references an earlier transaction by ID. Check `correct_action`
for `DELETE` or `REPLACE` before counting entries. The reader does not edit
your transaction history. OFX 2.2 and 2.3 pending entries are separate
`PendingTransaction` objects in `statement.pending_transactions`, with a
snapshot timestamp in `statement.pending_as_of`. They have no posted FITID.

## Investments

The transaction type identifies the OFX investment record. The parser
uses lowercase names.

| Activity | `type` |
| --- | --- |
| Purchases | `buydebt`, `buymf`, `buyopt`, `buyother`, `buystock` |
| Sales | `selldebt`, `sellmf`, `sellopt`, `sellother`, `sellstock` |
| Income and expenses | `income`, `invexpense`, `margininterest`, `reinvest`, `retofcap` |
| Transfers and journals | `transfer`, `jrnlfund`, `jrnlsec` |
| Option closures and splits | `closureopt`, `split` |

An `InvestmentStatement` has a snapshot date (`as_of`) and keeps records
in source order.

- `transactions` can contain both `InvestmentTransaction` and `BankTransaction`
  objects. Trades expose `trade_date`, `settlement_date`, `commission`, `fees`
  and `total`. Reversals reference `reversal_fitid`. Cash movements use
  `BankTransaction` with `sub_account_fund`.
- `positions` expose `units`, `unit_price`, `price_date` and `market_value`.
  The `security_type` field holds the original OFX tag, such as `"posstock"`
  on a position or `"stockinfo"` on a security.
- Brokerage balances include `available_cash`, `margin_balance`,
  `short_balance`, `buy_power` and any additional named `balances`.

### Matching positions to securities

Lookups match both `SecurityId.value` and `SecurityId.type`. They return
all exact matches because some files reuse an identifier.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/fidelity.ofx")
for account in report.accounts:
    if isinstance(account.statement, ofxkit.InvestmentStatement):
        for position in account.statement.positions:
            if position.security_id is not None:
                matches = report.find_securities(position.security_id)
                print([security.ticker for security in matches])
```

## Editing models

Models are slotted, keyword-only dataclasses. Accounts, statements and
transactions are editable. Value objects such as currency, status and
security identifiers are frozen. See [writing and editing](writing.md)
for how to retain optional data when changing a record.
