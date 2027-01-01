import os
from collections.abc import Buffer
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from typing import Literal

import pytest

from ofxkit import BankStatement, ParseError, dump, dumps, load, loads
from ofxkit._codec import reader
from ofxkit.editor import Editor, Element
from ofxkit.exceptions import (
    EncodingError,
    ResourceLimitError,
    SerializationError,
    StructureError,
    UnsupportedVersionError,
    ValidationError,
)

from .support import FIXTURES, bank
from .test_standard import BODY, SGML, XML


@pytest.mark.parametrize(
    "source,reason",
    [
        (XML.replace("<OFX>", "<!DOCTYPE OFX><OFX>"), "declaration"),
        (XML.replace("<OFX>", "<!ENTITY sample 'test'><OFX>"), "declaration"),
        (XML.replace("A &amp; B", "A\0B"), "Invalid character"),
        (XML + "<OFX/>", "markup|root|tree"),
    ],
    ids=["doctype", "entity", "null", "second-root"],
)
@pytest.mark.parametrize("binary", [False, True], ids=["text", "utf16"])
def test_document_checks(source: str, reason: str, binary: bool) -> None:
    def encode(text: str) -> bytes | str:
        return text.replace("UTF-8", "UTF-16").encode("utf-16") if binary else text

    for mode in ("strict", "compatible", "recover"):
        assert len(loads(encode(XML), mode=mode).accounts) == 2
        with pytest.raises(StructureError, match=reason):
            loads(encode(source), mode=mode)
    for editor_mode in ("strict", "compatible"):
        assert len(Editor.loads(encode(XML), mode=editor_mode).findall("STMTTRN")) == 2
        with pytest.raises(StructureError, match=reason):
            Editor.loads(encode(source), mode=editor_mode)


@pytest.mark.parametrize("binary", [False, True], ids=["text", "utf16"])
def test_depth_limit_rejects_balanced_overdeep_documents(binary: bool) -> None:
    depth = reader.MAX_DEPTH + 1
    source = XML.replace("<NAME>", "<ITEM>" * depth + "<NAME>", 1).replace(
        "</NAME>", "</NAME>" + "</ITEM>" * depth, 1
    )
    data = source.replace("UTF-8", "UTF-16").encode("utf-16") if binary else source
    for mode in ("strict", "compatible", "recover"):
        with pytest.raises(ResourceLimitError, match="depth"):
            loads(data, mode=mode)
    for editor_mode in ("strict", "compatible"):
        with pytest.raises(ResourceLimitError, match="depth"):
            Editor.loads(data, mode=editor_mode)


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
            loads(data, mode="compatible")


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
        Editor.load(path)
    with pytest.raises(ParseError, match="size"):
        loads(data.decode())

    class ShortReads(BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            assert size is not None and size > 0
            return super().read(min(size, 7))

    short = ShortReads(data)
    with pytest.raises(ParseError, match="size"):
        load(short)
    assert short.tell() == 0


def test_element_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_ELEMENTS", 3)
    with pytest.raises(ParseError, match="elements"):
        loads("<OFX><A/><B/><C/></OFX>", mode="compatible")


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
    valid = SGML + BODY
    report = loads(valid)
    mode: Literal["strict", "compatible"] = "strict" if strict else "compatible"
    editor = Editor.loads(valid, mode=mode)
    assert loads(dumps(report, mode=mode)) == report
    assert editor.validate().valid
    report.headers[name] = value
    editor.headers[name] = value
    if strict:
        error = UnsupportedVersionError if name == "VERSION" else ValidationError
        with pytest.raises(error, match="header|encoding|VERSION"):
            dumps(report, mode=mode)
        with pytest.raises(error, match="header|encoding|VERSION"):
            editor.dumps()
    else:
        with pytest.raises(
            EncodingError if name == "ENCODING" else SerializationError,
            match="header|encoding",
        ):
            dumps(report, mode=mode)
        with pytest.raises(
            EncodingError if name == "ENCODING" else StructureError,
            match="header|encoding",
        ):
            editor.dumps()


def test_editor_rejects_invalid_tag_names() -> None:
    editor = Editor()
    with pytest.raises(StructureError):
        editor.add("NAME><MEMO")
    editor.add("NAME")
    editor.xml[0].tag = "NAME><MEMO"
    with pytest.raises(StructureError):
        editor.dumps()


def test_editor_keeps_interleaved_children() -> None:
    doc = Editor.loads(
        "<OFX><ITEM>A</ITEM><NOTE>B</NOTE><ITEM>C</ITEM></OFX>", mode="compatible"
    )
    assert [
        line.strip() for line in doc.dumps().splitlines() if line.startswith("\t")
    ] == [
        "<ITEM>A",
        "<NOTE>B",
        "<ITEM>C",
    ]
    doc.set_text("note", "edited")
    assert [
        line.strip() for line in doc.dumps().splitlines() if line.startswith("\t")
    ] == [
        "<ITEM>A",
        "<NOTE>edited",
        "<ITEM>C",
    ]


def test_failed_save_keeps_edits_and_original_file(tmp_path: Path) -> None:
    path = tmp_path / "statement.ofx"
    path.write_bytes(XML.encode())
    doc = Editor.load(path)
    first, second = doc.findall("STMTTRN")
    first.set_text("MEMO", "Reviewed")
    first.set_text("TRNAMT", "bad")
    with pytest.raises(ValidationError, match="TRNAMT"):
        doc.save(path, overwrite=True)
    assert path.read_bytes() == XML.encode()
    assert first.get_text("MEMO") == "Reviewed" and first.get_text("TRNAMT") == "bad"
    assert second.get_text("TRNAMT") == "-1,25"
    first.set_decimal("TRNAMT", Decimal("12.50"))
    doc.save(path, overwrite=True)
    assert [
        (t.memo, t.amount.as_tuple()) for _, t in load(path).iter_transactions()
    ] == [
        ("Reviewed", Decimal("12.50").as_tuple()),
        (None, Decimal("-1.25").as_tuple()),
    ]


def test_editor_rejects_lossy_mixed_content() -> None:
    with pytest.raises(StructureError):
        Editor.loads(
            "<OFX><NAME>original<NOTE>text</NOTE></NAME></OFX>", mode="compatible"
        )


@pytest.mark.parametrize("date", ["00000000invalid", "20240101.123", "202401010930.25"])
def test_invalid_dates(date: str) -> None:
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date=date), mode="compatible")


def test_mixed_custom_and_standard_dates() -> None:
    statement = (
        loads(
            bank("<DTUSER>202402021200</DTUSER>", date="010224"),
            mode="compatible",
            date_format="%d%m%y",
        )
        .accounts[0]
        .statement
    )
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].posted_date == date(2024, 2, 1)
    assert statement.transactions[0].user_date == datetime(2024, 2, 2, 12)


@pytest.mark.parametrize(
    "extra", ["<TRNAMT>2</TRNAMT>", "<FITID>B</FITID>", "<DTPOSTED>20240402</DTPOSTED>"]
)
def test_duplicate_transaction_fields(extra: str) -> None:
    with pytest.raises(ParseError):
        loads(bank(extra), mode="compatible")
    report = loads(bank(extra), mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert not statement.transactions and report.discarded_count == 1


@pytest.mark.parametrize(
    "tag,original",
    [("TRNAMT", "-1,25"), ("FITID", "001"), ("DTPOSTED", "20260402123456.123[-5:EST]")],
)
@pytest.mark.parametrize(
    "nested", [False, True], ids=["nested-content", "borrowed-field"]
)
def test_transaction_fields_must_be_direct_scalars(
    tag: str, original: str, nested: bool
) -> None:
    field = f"<{tag}>{original}</{tag}>"
    malformed = (
        f"<OTHER>{field}</OTHER>"
        if nested
        else f"<{tag}>{original}<OTHER>2</OTHER></{tag}>"
    )
    source = XML.replace(field, malformed, 1)
    assert source != XML
    control = loads(XML)
    with pytest.raises(
        ValidationError,
        match="Unexpected field in STMTTRN" if nested else f"Invalid {tag}",
    ):
        loads(source)
    assert loads(XML, mode="compatible") == control
    with pytest.raises(ParseError, match=f"Ambiguous transaction {tag.lower()}"):
        loads(source, mode="compatible")
    recovered = loads(source, mode="recover")
    (issue,) = recovered.diagnostics
    assert (issue.account_index, issue.entry_index, issue.action) == (0, 0, "discarded")
    assert recovered.accounts[1] == control.accounts[1]
    assert [account.kind for account, _ in recovered.iter_transactions()] == [
        control.accounts[1].kind
    ]


def test_aware_date_preserves_offset() -> None:
    report = loads(bank(), mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    entry = statement.transactions[0]
    entry.posted_date = datetime(2025, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1)))
    parsed = (
        loads(dumps(report, mode="compatible"), mode="compatible").accounts[0].statement
    )
    assert isinstance(parsed, BankStatement)
    assert parsed.transactions[0].posted_date == entry.posted_date.astimezone(UTC)
    assert isinstance(parsed.transactions[0].posted_date, datetime)
    assert parsed.transactions[0].posted_date.utcoffset() == timedelta(hours=1)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_refuse_invalid_money_before_writing(value: str, tmp_path: Path) -> None:
    report = loads(bank(), mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].amount = Decimal(value)
    path = tmp_path / "statement.ofx"
    path.write_bytes(b"original")
    with pytest.raises(SerializationError, match="Non-finite TRNAMT"):
        dump(report, path, mode="compatible", overwrite=True)
    assert path.read_bytes() == b"original"


def test_writer_rejects_empty_id() -> None:
    report = loads(bank(), mode="compatible")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    statement.transactions[0].fitid = " "
    with pytest.raises(SerializationError, match="Missing transaction ID"):
        dumps(report, mode="compatible")


def test_text_streams_are_rejected_before_writing() -> None:
    class ShortStream(StringIO):
        def write(self, text: str, /) -> int:
            return super().write(text[:2])

    from typing import Any

    stream: Any = ShortStream()
    with pytest.raises(TypeError, match="binary stream"):
        dump(loads(bank(), mode="compatible"), stream, mode="compatible")
    assert not stream.getvalue()


def test_statement_outputs_are_private(tmp_path: Path) -> None:
    path = tmp_path / "statement.ofx"
    dump(loads(bank(), mode="compatible"), path, mode="compatible")
    assert path.stat().st_mode & 0o077 == 0
    other = tmp_path / "edit.ofx"
    Editor.loads(bank(), mode="compatible").save(other)
    assert other.stat().st_mode & 0o077 == 0


def test_binary_short_write() -> None:
    class Partial(BytesIO):
        def write(self, data: Buffer, /) -> int:
            return super().write(bytes(data)[:1])

    with pytest.raises(OSError, match="binary"):
        dump(loads(bank(), mode="compatible"), Partial(), mode="compatible")


def test_path_write_failure_preserves_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "old.ofx"
    path.write_bytes(b"previous")

    def fail_replace(source: str, target: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        dump(loads(bank(), mode="compatible"), path, mode="compatible", overwrite=True)
    assert path.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [path]


def test_symlink_output_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "existing.ofx"
    target.write_bytes(b"old")
    link = tmp_path / "output.ofx"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="regular"):
        dump(loads(bank(), mode="compatible"), link, mode="compatible")
    with pytest.raises(ValueError, match="regular"):
        Editor.loads(bank(), mode="compatible").save(link)
    assert link.is_symlink() and target.read_bytes() == b"old"


def test_read_only_output_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "readonly.ofx"
    path.write_bytes(b"old")
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    with pytest.raises(PermissionError):
        dump(loads(bank(), mode="compatible"), path, mode="compatible")
    assert path.read_bytes() == b"old"


def test_editor_guards_apply_to_edits() -> None:
    doc = Editor.loads("<OFX><NAME>text</NAME></OFX>", mode="compatible")
    doc.findall("name")[0].add("NOTE")
    with pytest.raises(StructureError, match="Mixed"):
        doc.dumps()
    doc = Editor.loads("<OFX/>", mode="compatible")
    assert doc.xml is not None
    node: Element = doc
    for _ in range(reader.MAX_DEPTH):
        node = node.add("ITEM")
    with pytest.raises(StructureError, match="depth"):
        doc.dumps()
    assert not doc.validate().valid


def test_editor_round_trip_reviewed_samples() -> None:
    def fields(document: Editor) -> list[tuple[str, str]]:
        return [
            (n.tag, (n.text or "").strip()) for n in document.xml.iter() if len(n) == 0
        ]

    samples = [sample for sample in FIXTURES.rglob("*") if sample.is_file()]
    assert samples
    for sample in samples:
        doc = Editor.load(sample, mode="compatible")
        original = fields(doc)
        wire = doc.dumps()
        reopened = Editor.loads(wire, mode="compatible")
        assert fields(reopened) == original, sample.name
        assert reopened.dumps() == wire, sample.name


def test_input_size_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_INPUT_SIZE", 6)
    assert loads(b"<OFX/>", mode="compatible").accounts == []
    with pytest.raises(ParseError, match="size"):
        loads(b"<OFX/> ", mode="compatible")


def test_encoding_failures_and_utf32() -> None:
    with pytest.raises(ParseError, match="encoding"):
        loads(b"ENCODING:cp9999\n<OFX/>", mode="compatible")
    with pytest.raises(ParseError, match="encoding"):
        loads(b"<OFX>\xff</OFX>", mode="compatible")
    assert (
        loads(bank().encode("utf-32"), mode="compatible").accounts
        == loads(bank(), mode="compatible").accounts
    )


def test_size_of_header_is_limited() -> None:
    with pytest.raises(ParseError, match="header size"):
        loads(b"A" * (65 * 1024) + b"<OFX/>")


def test_nested_balance_markup_is_invalid() -> None:
    data = bank().replace(
        "</STMTRS>", "<LEDGERBAL><BALAMT>1<OTHER/>2</BALAMT></LEDGERBAL></STMTRS>"
    )
    with pytest.raises(ParseError, match="balamt"):
        loads(data, mode="compatible")


def test_multiple_amounts_never_select_the_first_silently() -> None:
    source = "<OFX><INVSTMTRS><BUYMF><TOTAL>1</TOTAL><TOTAL>2</TOTAL></BUYMF></INVSTMTRS></OFX>"
    with pytest.raises(ParseError, match="total"):
        loads(source, mode="compatible")
    report = loads(source, mode="recover")
    statement = report.accounts[0].statement
    assert statement and not statement.transactions and report.discarded_count == 1


def test_duplicate_balance_recovery() -> None:
    data = bank().replace(
        "</STMTRS>",
        "<LEDGERBAL><BALAMT>1</BALAMT><BALAMT>2</BALAMT></LEDGERBAL></STMTRS>",
    )
    with pytest.raises(ParseError, match="balamt"):
        loads(data, mode="compatible")
    report = loads(data, mode="recover")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert (
        statement.balance is None
        and len([d.message for d in report.diagnostics if d.code == "DUPLICATE_FIELD"])
        == 1
    )


def test_explicit_eight_digit_custom_date() -> None:
    report = loads(bank(date="31122024"), mode="compatible", date_format="%d%m%Y")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].posted_date == date(2024, 12, 31)


def test_prevent_nested_statement_duplication() -> None:
    nested = XML.replace("<STMTRS>", "<STMTRS><STMTRS>", 1).replace(
        "</STMTRS>", "</STMTRS></STMTRS>", 1
    )
    with pytest.raises(ValidationError, match="Unexpected field in STMTRS"):
        loads(nested)
    for mode in ("compatible", "recover"):
        with pytest.raises(ParseError, match="Nested OFX statements"):
            loads(nested, mode=mode)


@pytest.mark.parametrize(
    "markup", ["<!-- unfinished", "<![CDATA[unfinished", "<?xml version='1.0'>"]
)
def test_unterminated_markup_is_rejected(markup: str) -> None:
    source = XML.replace("<NAME>", markup + "<NAME>", 1)
    for mode in ("strict", "compatible", "recover"):
        with pytest.raises(StructureError, match="declaration"):
            loads(source, mode=mode)


def test_markup_in_cdata_remains_text() -> None:
    statement = (
        loads(bank("<MEMO><![CDATA[<!DOCTYPE OFX>]]></MEMO>"), mode="compatible")
        .accounts[0]
        .statement
    )
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].memo == "<!DOCTYPE OFX>"


def test_custom_date_fallback_and_failure() -> None:
    report = loads(bank(date="20240210"), mode="compatible", date_format="%d%m%y")
    statement = report.accounts[0].statement
    assert isinstance(statement, BankStatement)
    assert statement.transactions[0].posted_date == date(2024, 2, 10)
    with pytest.raises(ParseError, match="dtposted"):
        loads(bank(date="310224"), mode="compatible", date_format="%d%m%y")


@pytest.mark.parametrize("prefix", ["<", "<!--prefix-->", '<?xml version="1.0"?>'])
def test_misplaced_xml_declaration_fails_before_markup_recovery(prefix: str) -> None:
    for mode in ("compatible", "recover"):
        with pytest.raises(StructureError, match="Misplaced XML declaration"):
            loads(prefix + XML, mode=mode)
    assert loads(
        XML.replace("A &amp; B", "<![CDATA[<?xml version='1.0'?>]]>"), mode="compatible"
    ).accounts
