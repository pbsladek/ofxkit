# ofxkit

ofxkit reads, edits and writes OFX and QFX statements for bank, credit card
and investment accounts. Requires Python 3.14+.

```sh
uv add ofxkit
```

| Format | Supported versions |
| --- | --- |
| OFX SGML | 1.0.2, 1.0.3, 1.6 |
| OFX XML | 2.0.3, 2.1.1, 2.2, 2.3 |
| QFX | The OFX versions above with [supported Intuit fields](https://github.com/pbsladek/ofxkit/blob/main/docs/standards.md#qfx) |

Files can contain multiple accounts, posted transactions, corrections,
balances, trades, positions and securities. OFX 2.2 and 2.3 also support
pending bank and card transactions.

Strict OFX validation is the default. Use `mode="compatible"` for
[imperfect downloads](https://github.com/pbsladek/ofxkit/blob/main/docs/reading.md#recovering-incomplete-statements).

## Examples

Run `uv sync --locked` in the repository, then try these examples with `uv run python`.

### Read posted bank transactions

```python
import ofxkit

report = ofxkit.load("tests/fixtures/bank_medium.ofx")
for account, entry in report.iter_transactions():
    print(entry.posted_date, entry.amount, entry.payee)
```

### Read and write QFX

QFX export requires the institution's `INTU.BID`.

```python
import ofxkit

report = ofxkit.load("tests/fixtures/synthetic/bank.qfx", format="qfx")
ofxkit.dump(report, "copy.qfx")
```

[Documentation](https://github.com/pbsladek/ofxkit/tree/main/docs) · [Changelog](https://github.com/pbsladek/ofxkit/blob/main/CHANGELOG.md) · [MIT license](https://github.com/pbsladek/ofxkit/blob/main/LICENSE)

Based on [ofxparse](https://github.com/jseutter/ofxparse).
