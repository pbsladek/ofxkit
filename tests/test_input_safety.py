import os
import xml.etree.ElementTree as ET
from collections.abc import Buffer
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path

import pytest

from ofxkit import (
    InvalidStructureError,
    ParseError,
    Report,
    Statement,
    dump,
    dumps,
    load,
    loads,
)
from ofxkit.editor import Editor, TagNode
from ofxkit.parser import reader

from .support import FIXTURES, bank


@pytest.mark.parametrize(
    "source",
    [
        "<!DOCTYPE OFX><OFX/>",
        "<!ENTITY sample 'test'><OFX/>",
        "<OFX>\0</OFX>",
        "<OFX>" + "<ITEM>" * 70 + "</ITEM>" * 70 + "</OFX>",
        "<OFX/><OFX/>",
    ],
)
@pytest.mark.parametrize("strict", [True, False])
def test_document_checks(source: str, strict: bool) -> None:
    for data in (source, source.encode("utf-16")):
        with pytest.raises(ParseError):
            loads(data, strict=strict, fail_fast=False)
        with pytest.raises(ParseError):
            Editor(data, strict=strict)


@pytest.mark.parametrize(
    "header",
    [
        "ENCODING:unicode_escape\n",
        "ENCODING:USASCII\nCHARSET:raw_unicode_escape\n",
        '<?xml version="1.0" encoding="unicode_escape"?>',
    ],
)
def test_non_statement_encoding(header: str) -> None:
    for data in (header + "<OFX/>", (header + "<OFX/>").encode()):
        with pytest.raises(ParseError, match="encoding"):
            loads(data, strict=False)


def test_decode_error_is_redacted() -> None:
    with pytest.raises(ParseError) as exc:
        loads(b"ENCODING:PRIVATE\n<OFX/>")
    assert "PRIVATE" not in str(exc.value)


def test_bounded_reads_restore_position(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(reader, "MAX_INPUT_SIZE", 32)
    data = b"<OFX>" + b" " * 32 + b"</OFX>"
    stream = BytesIO(data)
    stream.seek(5)
    with pytest.raises(ParseError, match="size"):
        load(stream)
    assert stream.tell() == 5
    path = tmp_path / "statement.ofx"
    path.write_bytes(data)
    with pytest.raises(ParseError, match="size"):
        Editor(path)
    with pytest.raises(ParseError, match="size"):
        loads(data.decode())


def test_element_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_ELEMENTS", 3)
    with pytest.raises(ParseError, match="elements"):
        loads("<OFX><A/><B/><C/></OFX>", strict=False)


@pytest.mark.parametrize(
    "name,value",
    [
        ("ENCODING", "UTF-8\r\nVERSION:100"),
        ("VERSION\nBAD", "102"),
        ("DATA", "<OFX>"),
        ("ENCODING", "unicode_escape"),
        ("VERSION", "102ENCODING:USASCII"),
    ],
)
@pytest.mark.parametrize("strict", [True, False])
def test_reject_invalid_output_headers(name: str, value: str, strict: bool) -> None:
    with pytest.raises(ValueError):
        dumps(Report(headers={name: value}), strict=strict)
    editor = Editor(strict=strict)
    editor.headers[name] = value
    with pytest.raises(ValueError):
        str(editor)


def test_editor_rejects_invalid_tag_names() -> None:
    editor = Editor()
    with pytest.raises(InvalidStructureError):
        editor.add_tag("NAME><MEMO")
    child = editor.add_tag("NAME")
    child.tag = "NAME><MEMO"
    with pytest.raises(InvalidStructureError):
        str(editor)


def test_editor_keeps_interleaved_children() -> None:
    doc = Editor("<OFX><ITEM>A</ITEM><NOTE>B</NOTE><ITEM>C</ITEM></OFX>", strict=False)
    assert [line for line, depth in doc.format() if depth == 1] == [
        "<ITEM>A",
        "<NOTE>B",
        "<ITEM>C",
    ]
    doc.note = "edited"
    assert [line for line, depth in doc.format() if depth == 1] == [
        "<ITEM>A",
        "<NOTE>edited",
        "<ITEM>C",
    ]


def test_editor_failed_reparse_keeps_original() -> None:
    doc = Editor(bank(), strict=False)
    before = str(doc)
    with pytest.raises(InvalidStructureError):
        doc.parse("VERSION:200\n<OTHER/>")
    assert str(doc) == before
    doc.reload_xml()
    assert str(doc) == before


def test_editor_rejects_lossy_mixed_content() -> None:
    with pytest.raises(InvalidStructureError):
        Editor("<OFX><NAME>original<NOTE>text</NOTE></NAME></OFX>", strict=False)


@pytest.mark.parametrize("date", ["00000000invalid", "20240101.123", "202401010930.25"])
def test_invalid_dates(date: str) -> None:
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date=date), strict=False)


def test_mixed_custom_and_standard_dates() -> None:
    statement = (
        loads(
            bank("<DTUSER>202402021200</DTUSER>", date="010224"),
            strict=False,
            custom_date_format="%d%m%y",
        )
        .accounts[0]
        .statement
    )
    assert isinstance(statement, Statement)
    assert statement.transactions[0].posted_date == datetime(2024, 2, 1)
    assert statement.transactions[0].user_date == datetime(2024, 2, 2, 12)


@pytest.mark.parametrize(
    "extra", ["<TRNAMT>2</TRNAMT>", "<FITID>B</FITID>", "<DTPOSTED>20240402</DTPOSTED>"]
)
def test_duplicate_transaction_fields(extra: str) -> None:
    with pytest.raises(ParseError):
        loads(bank(extra), strict=False)
    statement = loads(bank(extra), strict=False, fail_fast=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert not statement.transactions and len(statement.discarded_entries) == 1


def test_reject_nested_amount_markup() -> None:
    with pytest.raises(ParseError):
        loads(bank(amount="1<OTHER>ignored</OTHER>2"))


def test_prevent_transaction_field_borrowing() -> None:
    data = bank().replace(
        "<TRNAMT>1.25</TRNAMT>", "<OTHER><TRNAMT>1.25</TRNAMT></OTHER>"
    )
    with pytest.raises(ParseError):
        loads(data)


def test_aware_date_writes_utc() -> None:
    report = loads(bank(), strict=False)
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    entry = statement.transactions[0]
    entry.posted_date = datetime(2025, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1)))
    parsed = loads(dumps(report, strict=False), strict=False).accounts[0].statement
    assert isinstance(parsed, Statement)
    assert parsed.transactions[0].posted_date == entry.posted_date.astimezone(
        UTC
    ).replace(tzinfo=None)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_refuse_invalid_money_before_writing(value: str, tmp_path: Path) -> None:
    report = loads(bank(), strict=False)
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.transactions[0].amount = Decimal(value)
    path = tmp_path / "statement.ofx"
    path.write_bytes(b"original")
    with pytest.raises(ValueError):
        dump(report, path, strict=False)
    assert path.read_bytes() == b"original"


def test_writer_rejects_empty_id() -> None:
    report = loads(bank(), strict=False)
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    statement.transactions[0].id = " "
    with pytest.raises(ValueError):
        dumps(report, strict=False)


def test_short_writes_are_reported() -> None:
    class ShortStream(StringIO):
        def write(self, text: str, /) -> int:
            return super().write(text[:2])

    with pytest.raises(OSError):
        dump(loads(bank(), strict=False), ShortStream(), strict=False)


def test_statement_outputs_are_private(tmp_path: Path) -> None:
    path = tmp_path / "statement.ofx"
    dump(loads(bank(), strict=False), path, strict=False)
    assert path.stat().st_mode & 0o077 == 0
    other = tmp_path / "edit.ofx"
    Editor(bank(), strict=False).write(other)
    assert other.stat().st_mode & 0o077 == 0


def test_binary_short_write() -> None:
    class Partial(BytesIO):
        def write(self, data: Buffer, /) -> int:
            return super().write(bytes(data)[:1])

    with pytest.raises(OSError, match="binary"):
        dump(loads(bank(), strict=False), Partial(), strict=False)


def test_path_write_failure_preserves_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "old.ofx"
    path.write_bytes(b"previous")

    def fail_replace(source: str, target: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        dump(loads(bank(), strict=False), path, strict=False)
    assert path.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [path]


def test_symlink_output_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "existing.ofx"
    target.write_bytes(b"old")
    link = tmp_path / "output.ofx"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="regular"):
        dump(loads(bank(), strict=False), link, strict=False)
    with pytest.raises(ValueError, match="regular"):
        Editor(bank(), strict=False).write(link)
    assert link.is_symlink() and target.read_bytes() == b"old"


def test_read_only_output_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "readonly.ofx"
    path.write_bytes(b"old")
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    with pytest.raises(PermissionError):
        dump(loads(bank(), strict=False), path, strict=False)
    assert path.read_bytes() == b"old"


def test_editor_guards_apply_to_edits() -> None:
    doc = Editor("<OFX><NAME>text</NAME></OFX>", strict=False)
    doc["name"][0].add_tag("NOTE")
    with pytest.raises(InvalidStructureError, match="Mixed"):
        str(doc)
    doc = Editor("<OFX/>", strict=False)
    assert doc.xml is not None
    element = doc.xml
    node: TagNode = doc
    for _ in range(reader.MAX_DEPTH):
        node = node.add_tag("ITEM")
        element = ET.SubElement(element, "ITEM")
    with pytest.raises(InvalidStructureError, match="depth"):
        str(doc)
    with pytest.raises(InvalidStructureError, match="depth"):
        doc.reload_xml()


def test_editor_round_trip_reviewed_samples() -> None:
    for sample in FIXTURES.rglob("*"):
        if sample.is_file():
            doc = Editor(sample, strict=False)
            assert Editor(str(doc), strict=False).format() == doc.format(), sample.name


def test_input_size_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_INPUT_SIZE", 6)
    assert loads(b"<OFX/>", strict=False).accounts == []
    with pytest.raises(ParseError, match="size"):
        loads(b"<OFX/> ", strict=False)


def test_encoding_failures_and_utf32() -> None:
    with pytest.raises(ParseError, match="encoding"):
        loads(b"ENCODING:cp9999\n<OFX/>", strict=False)
    with pytest.raises(ParseError, match="encoding"):
        loads(b"<OFX>\xff</OFX>", strict=False)
    assert (
        loads(bank().encode("utf-32"), strict=False).accounts
        == loads(bank(), strict=False).accounts
    )


def test_size_of_header_is_limited() -> None:
    with pytest.raises(ParseError, match="header size"):
        loads(b"A" * (65 * 1024) + b"<OFX/>")


def test_nested_balance_markup_is_invalid() -> None:
    data = bank().replace(
        "</STMTRS>", "<LEDGERBAL><BALAMT>1<OTHER/>2</BALAMT></LEDGERBAL></STMTRS>"
    )
    with pytest.raises(ParseError, match="balamt"):
        loads(data, strict=False)


def test_multiple_amounts_never_select_the_first_silently() -> None:
    source = "<OFX><INVSTMTRS><BUYMF><TOTAL>1</TOTAL><TOTAL>2</TOTAL></BUYMF></INVSTMTRS></OFX>"
    with pytest.raises(ParseError, match="total"):
        loads(source, strict=False)
    statement = loads(source, strict=False, fail_fast=False).accounts[0].statement
    assert (
        statement
        and not statement.transactions
        and len(statement.discarded_entries) == 1
    )


def test_duplicate_balance_recovery() -> None:
    data = bank().replace(
        "</STMTRS>",
        "<LEDGERBAL><BALAMT>1</BALAMT><BALAMT>2</BALAMT></LEDGERBAL></STMTRS>",
    )
    with pytest.raises(ParseError, match="balamt"):
        loads(data, strict=False)
    statement = loads(data, strict=False, fail_fast=False).accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.balance is None and len(statement.warnings) == 1


def test_explicit_eight_digit_custom_date() -> None:
    report = loads(bank(date="31122024"), strict=False, custom_date_format="%d%m%Y")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].posted_date == datetime(2024, 12, 31)


@pytest.mark.parametrize("strict", [True, False])
def test_prevent_nested_statement_duplication(strict: bool) -> None:
    with pytest.raises(ParseError):
        loads("<OFX><STMTRS>" + bank()[5:-6] + "</STMTRS></OFX>", strict=strict)


@pytest.mark.parametrize(
    "source",
    [
        "<OFX><!-- unfinished</OFX>",
        "<OFX><![CDATA[unfinished</OFX>",
        "<?xml version='1.0'><OFX/>",
    ],
)
@pytest.mark.parametrize("strict", [True, False])
def test_unterminated_markup_is_rejected(source: str, strict: bool) -> None:
    with pytest.raises(ParseError):
        loads(source, strict=strict)


def test_markup_in_cdata_remains_text() -> None:
    statement = (
        loads(bank("<MEMO><![CDATA[<!DOCTYPE OFX>]]></MEMO>"), strict=False)
        .accounts[0]
        .statement
    )
    assert isinstance(statement, Statement)
    assert statement.transactions[0].memo == "<!DOCTYPE OFX>"


def test_custom_date_fallback_and_failure() -> None:
    report = loads(bank(date="20240210"), strict=False, custom_date_format="%d%m%y")
    statement = report.accounts[0].statement
    assert isinstance(statement, Statement)
    assert statement.transactions[0].posted_date == datetime(2024, 2, 10)
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date="310224"), strict=False, custom_date_format="%d%m%y")
