# Report fields

[`load` and `loads`](reading.md) return a `Report`. A file can contain
several accounts and more than one statement for the same account.

## Accounts and statements

| `account.statement` | Contents |
| --- | --- |
| `Statement` | Posted bank or card transactions, pending transactions and balances |
| `InvestmentStatement` | Trades, cash movements, positions and brokerage balances |
| `None` | An account listing without statement data |

- `report.accounts` preserves document order. The computed `report.first_account`
  returns `None` when the list is empty. Account listings can have no statement.
- `account.kind` is `AccountType.BANK`, `CREDIT_CARD`, or `INVESTMENT`.
  `account.account_type` is the bank's category, such as `CHECKING`.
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
  The markers `null` and `-null` are invalid in every profile.
- Dates are naive `datetime` values. Explicit offsets are converted to UTC.
  Strict mode supports dates, seconds and milliseconds. Compatibility mode
  also accepts minute precision and represents zero dates as `None`.

## Bank and card transactions

| OFX field | Python attribute |
| --- | --- |
| FITID, TRNTYPE, TRNAMT | `id`, `transaction_type` (lowercase), `amount` |
| DTPOSTED, DTUSER, DTAVAIL | `posted_date`, `user_date`, `available_date` |
| NAME, EXTDNAME, MEMO | `payee`, `extended_name`, `memo` |
| CORRECTFITID, CORRECTACTION | `correct_fitid`, `correct_action` |
| SRVRTID, PAYEEID | `server_id`, `payee_id` |
| CHECKNUM or CHKNUM, REFNUM | `check_number`, `reference_number` |
| SIC | `sic` and the computed `merchant_category` |
| BANKACCTTO or CCACCTTO | `account_to`, an `AccountRef` when present |
| CURRENCY, ORIGCURRENCY | `currency`, `original_currency` with `symbol` and `rate` |

A correction references an earlier transaction by ID. Check `correct_action`
for `DELETE` or `REPLACE` before counting entries. The reader does not edit
your transaction history. OFX 2.2 and 2.3 pending entries are separate
`PendingTransaction` objects in `statement.pending_transactions`, with a
snapshot timestamp in `statement.pending_as_of`. They have no posted FITID.

## Investments

The transaction type identifies the OFX investment record. The parser
uses lowercase names.

| Activity | `transaction_type` |
| --- | --- |
| Purchases | `buydebt`, `buymf`, `buyopt`, `buyother`, `buystock` |
| Sales | `selldebt`, `sellmf`, `sellopt`, `sellother`, `sellstock` |
| Income and expenses | `income`, `invexpense`, `margininterest`, `reinvest`, `retofcap` |
| Transfers and journals | `transfer`, `jrnlfund`, `jrnlsec` |
| Option closures and splits | `closureopt`, `split` |

An `InvestmentStatement` has a snapshot date (`as_of`) and keeps records
in source order.

- `transactions` can contain both `InvestmentTransaction` and `Transaction`
  objects. Trades expose `trade_date`, `settlement_date`, `commission`, `fees`
  and `total`. Reversals reference `reversal_fitid`. Cash movements use
  `Transaction` with `sub_account_fund`.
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
