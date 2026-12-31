# Upstream review

The starting point is [jseutter/ofxparse at 25aa800](https://github.com/jseutter/ofxparse/commit/25aa80072be71da9f4ea0924ae1d1aaea2d5820c)
(version 0.21). The original MIT notice is preserved in [LICENSE](../LICENSE).
The merchant category table credits [greggles/mcc-codes](https://github.com/greggles/mcc-codes).
The copied fixtures use placeholders for client and session cookies and user IDs.

The review covered the 33 open [issues](https://github.com/jseutter/ofxparse/issues?q=is%3Aissue+is%3Aopen)
and 11 open [pull requests](https://github.com/jseutter/ofxparse/pulls?q=is%3Apr+is%3Aopen)
on 2026-12-30. The changes below were implemented locally. The original
67 tests were adapted to the new API in `tests/test_parse.py` and `tests/test_write.py`.
Additional cases cover regressions, editing, generated inputs and [reviewed fixtures](fixtures.md).

## Parser and writer changes

| Reports | Outcome in ofxkit |
| --- | --- |
| [#160](https://github.com/jseutter/ofxparse/pull/160), [#161](https://github.com/jseutter/ofxparse/pull/161), [#172](https://github.com/jseutter/ofxparse/pull/172), [#179](https://github.com/jseutter/ofxparse/pull/179) | Read headers up to the first tag. Accept leading blank lines, missing separators, and concatenated standard QFX headers. |
| [#154](https://github.com/jseutter/ofxparse/issues/154), [#163](https://github.com/jseutter/ofxparse/pull/163), [#171](https://github.com/jseutter/ofxparse/issues/171), [#148](https://github.com/jseutter/ofxparse/issues/148) | Normalize NONE before codec selection. USASCII defaults to Windows-1252. Preserve the existing 8859-1 mapping and test it. |
| [#133](https://github.com/jseutter/ofxparse/issues/133), [#142](https://github.com/jseutter/ofxparse/issues/142), [#169](https://github.com/jseutter/ofxparse/issues/169), [#159](https://github.com/jseutter/ofxparse/issues/159) | Honor BOMs and XML encodings, default to UTF-8 for headerless files, and accept decoded text without recoding it. Add `loads` for in-memory input. |
| [#81](https://github.com/jseutter/ofxparse/issues/81), [#167](https://github.com/jseutter/ofxparse/issues/167) | Recognize self-closing tags and protect CDATA during SGML preprocessing. Empty optional fields no longer cause indexing errors. |
| [#170](https://github.com/jseutter/ofxparse/issues/170), [#181](https://github.com/jseutter/ofxparse/pull/181), [#177](https://github.com/jseutter/ofxparse/pull/177), [#70](https://github.com/jseutter/ofxparse/issues/70), [#125](https://github.com/jseutter/ofxparse/issues/125) | Use current Beautiful Soup methods, strip the XML declaration before HTML parsing, and run pytest with warnings as errors. Remove Python 2 compatibility and unused lxml. Use Ruff for Python source. |
| [#176](https://github.com/jseutter/ofxparse/issues/176), [#183](https://github.com/jseutter/ofxparse/pull/183), [#173](https://github.com/jseutter/ofxparse/pull/173), [#128](https://github.com/jseutter/ofxparse/issues/128) | Read availability dates independently of posting and user dates. Prefer CHECKNUM over CHKNUM. Preserve REFNUM and leading zeros. |
| [#124](https://github.com/jseutter/ofxparse/issues/124), [#164](https://github.com/jseutter/ofxparse/issues/164) | Expose transaction currencies, rates, and destination accounts. Keep source and destination details separate. |
| [#145](https://github.com/jseutter/ofxparse/issues/145), [#149](https://github.com/jseutter/ofxparse/issues/149), [#175](https://github.com/jseutter/ofxparse/pull/175) | Write bank and card responses separately. Handle missing dates and optional sign-on fields. Preserve edited IDs, zero balances, and precise amounts. Keep the original sign-on timestamp text. |
| [#58](https://github.com/jseutter/ofxparse/issues/58) | Use the explicit `custom_date_format` argument for ambiguous short dates. Parse settings are local to each call. |

Additional fixes include rejecting non-finite numbers, repairing the merchant
category lookup, and recovering entries individually so one bad investment
does not discard later trades or positions of the same type.

## Compatibility decisions and follow-up

| Reports | Decision |
| --- | --- |
| [#50](https://github.com/jseutter/ofxparse/issues/50), [#136](https://github.com/jseutter/ofxparse/issues/136), [#162](https://github.com/jseutter/ofxparse/issues/162) | Document transaction fields and examples. A check without NAME has a missing payee represented by `None`. Keep the original transaction type. |
| [#158](https://github.com/jseutter/ofxparse/issues/158) | Use typed security identifiers and return all matching securities in source order. |
| [#29](https://github.com/jseutter/ofxparse/issues/29) | Preserve the historical test corpus. Duplicate IDs are useful in malformed inputs. Avoid assuming that IDs are unique across accounts. |
| [#166](https://github.com/jseutter/ofxparse/issues/166), [#180](https://github.com/jseutter/ofxparse/issues/180) | Insufficient sample data for reproduction. A minimal anonymized input and expected result would allow a regression test. |
| [#15](https://github.com/jseutter/ofxparse/issues/15), [#16](https://github.com/jseutter/ofxparse/issues/16), [#17](https://github.com/jseutter/ofxparse/issues/17), [#144](https://github.com/jseutter/ofxparse/pull/144) | Keep CSV, JSON, SQL, spreadsheet, and pandas conversions outside the parser package. The upstream standalone Python 2 spreadsheet script was excluded. |
| [#5](https://github.com/jseutter/ofxparse/issues/5), [#14](https://github.com/jseutter/ofxparse/issues/14), [#57](https://github.com/jseutter/ofxparse/issues/57), [#182](https://github.com/jseutter/ofxparse/issues/182) | Maintain usage and build instructions in this repository. GitHub Actions reports coverage and checks both distributions. Publishing and upstream ownership are outside this port. |
