from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
from inspect import signature
from io import BytesIO, StringIO, UnsupportedOperation
from pathlib import Path
from typing import Any, assert_type

import pytest

import ofxkit as ofx
from ofxkit import models
from ofxkit.diagnostics import Diagnostic
from ofxkit.enums import Action, InvestmentType, Severity, TransactionType
from ofxkit.exceptions import ResourceLimitError, UnsupportedVersionError
from tests.test_investment_write import portfolio
from tests.test_qfx import BID, DUPLICATE, LEGACY, QFX
from tests.test_standard import LEDGER, PENDING, XML


def test_public_signature() -> None:
    for func in (ofx.load, ofx.loads):
        params = list(signature(func).parameters.values())
        assert [p.name for p in params[1:]] == ["format", "mode", "date_format"]
        assert all(p.kind == p.KEYWORD_ONLY for p in params[1:])
        assert params[1].default == "ofx" and params[2].default == "strict"
    for cls in (
        ofx.Report,
        ofx.BankTransaction,
        ofx.CreditCardAccount,
        models.SignOn,
        models.Response,
        models.Security,
        ofx.InvestmentStatement,
    ):
        assert all(not f.name.startswith("_") for f in fields(cls))
    for namespace in (ofx, models):
        for name in namespace.__all__:
            assert not name.startswith("_") and hasattr(namespace, name)
    invalid: Any = BytesIO()
    with pytest.raises(TypeError):
        ofx.loads(invalid)
    with pytest.raises(TypeError):
        ofx.Editor.loads(invalid)
    contents: Any = XML.encode()
    with pytest.raises(TypeError):
        ofx.Editor.load(contents)


def test_iterators_include_cash_once() -> None:
    report = portfolio("230")
    assert_type(
        report.iter_transactions(), Iterator[tuple[models.Account, ofx.BankTransaction]]
    )
    posted = list(report.iter_transactions())
    assert len(posted) == 3
    assert isinstance(posted[-1][0], ofx.InvestmentAccount)
    assert isinstance(posted[0][1].type, TransactionType)
    trades = list(report.iter_investment_transactions())
    assert len(trades) == 20
    parsed = ofx.loads(ofx.dumps(report))
    assert all(
        isinstance(t.type, InvestmentType)
        for _, t in parsed.iter_investment_transactions()
    )
    assert list(parsed.iter_investment_transactions()) == trades
    assert len(list(report.iter_positions())) == 5
    report = ofx.loads(XML.replace(LEDGER, PENDING + LEDGER, 1))
    report.accounts.extend([ofx.InvestmentAccount(), ofx.BankAccount()])
    pending = list(report.iter_pending_transactions())
    assert len(pending) == 1 and pending[0][0] is report.accounts[0]
    assert len(list(report.iter_transactions())) == 2
    assert not list(report.iter_positions()) and not list(
        report.iter_investment_transactions()
    )


def test_validation_result(tmp_path: Path) -> None:
    assert ofx.validate(BytesIO(XML.encode())).valid
    assert ofx.validate(ofx.loads(XML)).valid
    missing = ofx.validate(QFX.replace(BID, "").encode(), format="qfx")
    assert missing.valid and missing.diagnostics[0].severity == Severity.WARNING
    assert missing.diagnostics[0].code == "MISSING_INSTITUTION_ID"
    duplicate = ofx.validate(DUPLICATE.encode(), format="qfx")
    assert not duplicate.valid and duplicate.diagnostics[0].code == "DUPLICATE_FITID"
    assert duplicate.diagnostics[0].action == Action.REJECTED
    with pytest.raises(FileNotFoundError):
        ofx.validate(tmp_path / "missing.ofx")
    with pytest.raises(UnsupportedVersionError) as error:
        ofx.loads(XML.replace('VERSION="230"', 'VERSION="999"'))
    assert error.value.code == "UNSUPPORTED_VERSION"
    with pytest.raises(ResourceLimitError):
        ofx.loads(b"x" * 65537)
    report = ofx.loads(DUPLICATE, format="qfx", mode="compatible")
    assert report.has_errors and not report.has_warnings and report.is_complete
    assert not ofx.validate(report, format="qfx").valid
    report = ofx.loads(QFX.replace("-1.25", "null"), format="qfx", mode="recover")
    assert (
        report.has_errors
        and ofx.validate(report, format="qfx").diagnostics[0].code
        == "INCOMPLETE_REPORT"
    )
    assert_type(report.diagnostics, tuple[Diagnostic, ...])
    issue = report.diagnostics[0]
    assert (
        issue.action == Action.DISCARDED
        and issue.path == ("STMTTRN", "TRNAMT")
        and issue.tag == "TRNAMT"
    )
    assert (issue.account_index, issue.entry_index) == (0, 0)


def test_overwrite_is_explicit(tmp_path: Path) -> None:
    path = tmp_path / "statement.qfx"
    path.write_bytes(b"keep")
    report = ofx.loads(QFX, format="qfx")
    doc = ofx.Editor.loads(QFX, format="qfx")
    with pytest.raises(FileExistsError):
        ofx.dump(report, path, format="qfx")
    with pytest.raises(FileExistsError):
        doc.save(path)
    assert path.read_bytes() == b"keep"
    ofx.dump(report, path, format="qfx", overwrite=True)
    assert path.read_bytes() == ofx.dump_bytes(report, format="qfx")
    doc.save(path, overwrite=True)
    assert ofx.load(path, format="qfx") == report
    assert list(tmp_path.iterdir()) == [path]


def test_encoding_boundary(tmp_path: Path) -> None:
    source = LEGACY.replace("ENCODING:UTF-8", "ENCODING:USASCII").replace(
        "CHARSET:NONE", "CHARSET:1252"
    )
    report = ofx.loads(source)
    next(report.iter_transactions())[1].payee = "東京"
    assert not ofx.validate(report).valid
    editor = ofx.Editor.loads(source)
    editor.findall("stmttrn")[0].set_text("name", "東京")
    assert not editor.validate().valid
    with pytest.raises(ofx.SerializationError):
        editor.save(tmp_path / "bad.ofx")
    assert not (tmp_path / "bad.ofx").exists()


def test_missing_qfx_metadata_in_compatible_mode() -> None:
    source = QFX.replace(BID, "")
    report = ofx.loads(source, format="qfx", mode="compatible")
    assert report.has_warnings and not report.has_errors
    doc = ofx.Editor.loads(source, format="qfx", mode="compatible")
    assert doc.diagnostics[0].code == "MISSING_INSTITUTION_ID"
    with pytest.raises(ofx.ParseError):
        doc.dumps()
    with pytest.raises(ofx.ParseError):
        ofx.dumps(report, format="qfx", mode="compatible")


def test_concurrent_parses() -> None:
    def parse(i: int) -> tuple[str, ...]:
        data = QFX.replace(BID, "") if i % 2 else QFX
        return tuple(d.code for d in ofx.loads(data, format="qfx").diagnostics)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert (
            list(pool.map(parse, range(40))) == [(), ("MISSING_INSTITUTION_ID",)] * 20
        )


def test_bounded_nonseekable_streams() -> None:
    class BinaryPipe(BytesIO):
        def tell(self) -> int:
            raise UnsupportedOperation

        def read(self, size: int | None = -1, /) -> bytes:
            assert size is not None and size > 0
            return super().read(min(size, 13))

    class TextPipe(StringIO):
        def tell(self) -> int:
            raise UnsupportedOperation

        def read(self, size: int | None = -1, /) -> str:
            assert size is not None and size > 0
            return super().read(min(size, 17))

    report = ofx.loads(XML)
    assert ofx.load(BinaryPipe(XML.encode())) == report
    assert ofx.load(TextPipe(XML)) == report
    assert ofx.Editor.load(BinaryPipe(XML.encode())).validate().valid


def test_short_reads_restore_position() -> None:
    class Chunked(BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            assert size is not None and size > 0
            return super().read(min(size, 13))

    stream = Chunked(XML.encode())
    stream.seek(19)
    assert ofx.load(stream) == ofx.loads(XML)
    assert stream.tell() == 19


@pytest.mark.parametrize("first,second", [(b"a", "b"), ("a", b"b")])
def test_reject_stream_switching_data_types(
    first: str | bytes, second: str | bytes
) -> None:
    parts = iter([first, second])

    class Mixed:
        def read(self, size: int) -> bytes | str:
            return next(parts)

    stream: Any = Mixed()
    with pytest.raises(TypeError, match="stream"):
        ofx.load(stream)
