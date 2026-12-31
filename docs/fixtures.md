# Test statements

The [inventory](../tests/fixtures.toml) records the source, test purpose and
SHA-256 digest of each file. Digests detect changes after review. A matching
digest alone cannot establish privacy, safety or redistribution rights.

## Sources and reuse

The 24 files labeled `ofxparse-0.21` were adapted from the
[MIT-licensed upstream test corpus](https://github.com/jseutter/ofxparse/tree/25aa80072be71da9f4ea0924ae1d1aaea2d5820c/tests/fixtures).
The repository retains the original MIT notice. Bank names in these filenames
identify historical format examples. They do not establish endorsement or
direct publication by the named bank. The review covered identifiers, cookies,
employer details, names, memos and contact patterns. We replaced cookies and
user IDs with placeholders and substituted demo values for additional fields.
Historical examples retain test values such as dates, amounts and merchant
descriptions. Treat them as development data. The build excludes tests and
statement files from both distributions.

The files under `tests/fixtures/synthetic/` are original MIT-licensed examples
with invented data. The [FDX OFX Work Group](https://financialdataexchange.org/about-fdx/ofx-work-group/)
publishes the format specifications. The fixtures use invented statements.
The [official downloads](../references/ofx/README.md) are stored separately
from the test corpus.

| Fixture | Reference and checks |
| --- | --- |
| `mixed.ofx` | [OFX Banking 2.3 §11.14](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf#page=345) and [§16.5](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf#page=637). Check minute precision, a shared FITID across accounts, balances and a bank/card round trip. |
| `brokerage.ofx` | [OFX Banking 2.3 §13.12](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf#page=520). Check commissions, trade totals, cash transfers, account direction and position values. |
| `bank.qfx` | Synthetic OFX 2.3 bank statement with Intuit metadata. Check UTF-8, leading zeros, the UTC offset and strict QFX round trips. |
| `retirement.qfx` | Synthetic savings and retirement statements. Check an investment purchase, Intuit fields and a shared FITID in separate accounts. |
| `card.qfx` | [OFX 1.0.2](https://financialdataexchange.org/about-fdx/ofx-work-group/). Check legacy SGML, a time offset and a leading-zero transaction ID. |

The in-memory portfolio in `tests/test_investment_write.py` covers all seven
versions. It combines bank and card records with all 20 investment transaction
types, a cash movement, five position types and five security types. All
values are invented. The test reuses a security ID to check record identity.
The QFX tests exercise that portfolio across all seven versions. Property
tests vary decimal amounts and extension values in SGML and XML.

## Adding a case

1. Write a minimal synthetic example with invented values. Reference an official
   specification or a first-party example with clear terms. Never commit a
   personal export, credentials, live account information or unreviewed downloads.
2. Inspect the raw text and all fields locally. Use plain UTF-8 text, at most
   64 KiB and at most 32 nested elements. Keep unusual byte encodings in
   synthetic in-memory tests. Exclude attachments, links, executable content,
   DTDs and external entities. Review new tag names before updating the allowlist.
3. After review, run `shasum -a 256 tests/fixtures/synthetic/example.ofx` and
   add an inventory entry for the relative path. Record the source and purpose
   and document reuse terms here. Keep the file's original line endings.
4. Add an offline test that checks exact values and record counts. Include
   strict and recovery behavior for malformed input. Run `uv run pytest -W error`.

Pytest checks the inventory before collecting tests. The fixture limits apply
to the repository corpus only. They are not runtime safeguards for processing
arbitrary uploads.
