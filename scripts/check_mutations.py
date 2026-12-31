"""Check whether selected integrity regressions make their focused tests fail."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple


class Mutation(NamedTuple):
    module: str
    original: str
    changed: str
    test: str


CASES = (
    Mutation(
        "_writer/banking",
        "amount is not None or date is not None",
        "amount is not None",
        "standard.py::test_partial_balance_preserves_date",
    ),
    Mutation(
        "_writer/wire",
        "explicit_end = explicit_end or vendor",
        "explicit_end = explicit_end",
        "qfx.py::test_same_extension_name_can_hold_text_and_children",
    ),
    Mutation(
        "_parser/banking",
        "len(payees) > 1",
        "False",
        "import_integrity.py::test_ambiguous_transaction_metadata_cannot_change_payment_details",
    ),
    Mutation(
        "_parser/investment",
        "check_singletons(node, _ID_FIELDS, descendants=True)",
        "pass",
        "investment_write.py::test_security_reference_must_be_unambiguous",
    ),
    Mutation(
        "_parser/document",
        "elif tag in _INVESTMENT_ENTRIES and (",
        "elif False and (",
        "import_integrity.py::test_mixed_investment_lists_cannot_hide_cash_entries",
    ),
    Mutation(
        "_api",
        "if not allow_data_loss and not report.is_complete:",
        "if False:",
        "corpus.py::test_statement_inputs",
    ),
    Mutation(
        "_qfx",
        'identifier(signon, "INTU.USERID")',
        "pass",
        "qfx.py::test_compatible_editor_guards_qfx_before_and_after_edits",
    ),
    Mutation(
        "editor",
        'if self.xml.tag != "OFX":',
        "if False:",
        "editing.py::test_live_root_edit_cannot_be_silently_rewritten",
    ),
    Mutation(
        "_io",
        "source.seek(position)",
        "pass",
        "input_safety.py::test_bounded_reads_restore_position",
    ),
)


def run(root: Path, tests: list[str], *, mutated: bool) -> None:
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-xq", "--tb=no", "-W", "error", *tests],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != int(mutated) or (
        mutated and f"FAILED {tests[0]}" not in result.stdout
    ):
        raise SystemExit(f"Unexpected test result ({result.returncode}) for {tests[0]}")


def main() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ("src", "tests"):
            shutil.copytree(
                folder, root / folder, ignore=shutil.ignore_patterns("__pycache__")
            )
        tests = [f"tests/test_{case.test}" for case in CASES]
        run(root, tests, mutated=False)
        for case, test in zip(CASES, tests, strict=True):
            path = root / "src" / "ofxkit" / (case.module + ".py")
            original = path.read_text()
            if original.count(case.original) != 1:
                raise SystemExit(f"Review mutation for {case.module}")
            path.write_text(original.replace(case.original, case.changed))
            run(root, [test], mutated=True)
            path.write_text(original)
            print(f"Detected mutation in {case.module} with {test}")


if __name__ == "__main__":
    main()
