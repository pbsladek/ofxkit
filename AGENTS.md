# Working on ofxkit

Use Python 3.14 or newer and uv. Check `git status --short --branch` before
editing and preserve unrelated changes. Read [README.md](README.md) and
the tests for the behavior you are changing.

## OFX changes

1. Identify the data version from `VERSION`. The `OFXHEADER` value describes
   the header format. Check the corresponding specification and DTD or XSD
   in the [local reference index](references/ofx/README.md). Record the
   relevant section or schema type when changing a rule.
2. Add a focused regression case in `tests/test_standard.py` or the relevant
   parser, writer or editor tests. Cover valid input and rejection of the
   closest invalid case. For exports, check the wire format as well as the
   round trip. Use the matching schema offline when changing XML output.
3. Keep `src/ofxkit/_validation/statement_rules.json`, cross-field validation in
   `src/ofxkit/_validation/rules.py`, the models, and [docs/standards.md](docs/standards.md)
   consistent. Strict validation is the default for imports, exports and
   editing. Keep Intuit extensions separate from OFX fields in the QFX
   format. Restrict repairs to `mode="compatible"` and `mode="recover"`.
   Only recovery may discard entries. Exporting an incomplete report
   requires `allow_data_loss=True`.
4. Preserve exact decimal amounts, identifiers with leading zeros, account
   boundaries, correction instructions and the separation of pending and
   posted entries. Keep the reader's resource limits and declaration checks
   active in every mode.

## Data and packaging

Use invented financial data. Follow [docs/fixtures.md](docs/fixtures.md)
for fixture review and checksums. Keep private statements, credentials
and raw field values out of logs, diagnostics and commits.

FDX downloads are optional and Git-ignored. Keep originals and extracted
files local. Only the reference index and checksums belong in Git under
`references/ofx/`. When the downloads are available, verify them with
`uv run --offline --locked python scripts/ofx_references.py`. Keep reference
downloads and fixtures out of wheels and source distributions. Runtime
parsing and the test suite must work offline without the downloads.

## Changelog

For every user-visible change, update `## Unreleased` in [CHANGELOG.md](CHANGELOG.md)
in the same change. Follow the [release notes format](docs/releasing.md#changelog).
Name the affected API or behavior and show the replacement for breaking changes.
Keep released entries intact. Reserve the migration guide for the older APIs.

## Verification

Run focused tests first. CI covers Python 3.14 and 3.15 with strict typing,
warnings as errors, at least 95% combined coverage and 90% branch coverage.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --offline --locked coverage run -m pytest -W error
uv run --offline --locked coverage report
uv run --offline --locked coverage json
uv run --offline --locked python scripts/check_coverage.py
git diff --check
```

For parsing, writing or editing changes, compare
`uv run --offline --locked python scripts/benchmark.py` on the same machine
and interpreter. For package changes, run `uv build` and
`uv run --locked python scripts/check_dist.py`. Follow the
[CI workflow](.github/workflows/ci.yml) for installed-wheel checks in a
clean environment.
