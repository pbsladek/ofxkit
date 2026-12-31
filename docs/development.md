# Development

The [OFX reference index](../references/ofx/README.md) lists the original
FDX downloads and explains how to verify and extract the schemas offline.

The checkout pins Python 3.14 in `.python-version`. CI checks 3.14 and 3.15.
The package includes inline type annotations and a `py.typed` marker.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --offline --locked coverage run -m pytest -W error
uv run --offline --locked coverage report
uv run --offline --locked coverage json
uv run --offline --locked python scripts/check_coverage.py
uv run --offline --locked python scripts/benchmark.py
uv build
uv run --offline --locked python scripts/check_dist.py
```

CI requires 95% combined coverage and 90% branch coverage, then checks the
installed wheel's API and types. `scripts/check_api.py` checks both
supported calls and expected type failures. Strict mypy reports an unused
ignore if a previously rejected call becomes valid. The benchmark uses synthetic statements
with 1,000 entries to measure bank and investment parsing, legacy text
handling, statement writing and opening and saving editor documents in
memory. It reports the median of seven timed runs after
warmup and measures peak Python allocations separately with `tracemalloc`.
Per-model averages include list storage and use shared scalar inputs.
Compare runs on the same machine and interpreter. See the
[fixture policy](fixtures.md) before adding or changing statements.
