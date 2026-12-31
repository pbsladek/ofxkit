from io import StringIO
from pathlib import Path

import pytest

from ofxkit import (
    Account,
    AccountType,
    InvalidStructureError,
    Statement,
    dump,
    dumps,
    loads,
)
from ofxkit.editor import Editor, TagNode

from .support import bank


def test_tree_operations(tmp_path: Path) -> None:
    doc = Editor(strict=False)
    with pytest.raises(InvalidStructureError):
        doc.reload_xml()
    assert str(doc).endswith("<OFX></OFX>")
    first = doc.add_tag("ITEM")
    first.memo = "one"
    second = doc.add_tag("item")
    second.memo = "two"
    third = doc.add_tag("item")
    third.memo = "three"
    assert [tag.data for tag in doc["memo"]] == ["one", "two", "three"]
    assert len(doc) == 1
    assert list(doc) == [[first, second, third]]
    assert doc.item == [first, second, third]
    assert "MEMO" in third
    del third.memo
    assert "memo" not in third
    with pytest.raises(AttributeError):
        del third.memo
    assert isinstance(third.name, TagNode)
    assert "name" in third
    with pytest.raises(AttributeError):
        _ = doc._absent
    doc.item = [first, second]
    assert len(doc["item"]) == 2
    doc.item = first
    assert doc["memo"][0].data == "one"
    assert ["<MEMO>one", 2] in doc.format()
    path = tmp_path / "test.qfx"
    doc.write(path)
    assert Editor(path, strict=False)["memo"][0].data == "one"
    assert Editor(str(path), strict=False)["memo"][0].data == "one"


@pytest.mark.parametrize(
    "text", ["<OFX><NAME>unclosed", "<OTHER></OTHER>", "missing root"]
)
def test_invalid_tree(text: str) -> None:
    with pytest.raises(InvalidStructureError):
        Editor(text, strict=False)


def test_editing_preserves_encoding(tmp_path: Path) -> None:
    path = tmp_path / "file.ofx"
    doc = Editor("ENCODING:USASCII\nCHARSET:1252\n\n" + bank(), strict=False)
    doc["stmttrn"][0].memo = "Café & Tea"
    doc.write(path)
    assert b"Caf\xe9 &amp; Tea" in path.read_bytes()
    assert Editor(path, strict=False)["memo"][0].data == "Café & Tea"


def test_printer_fields_roundtrip() -> None:
    document = loads(
        bank(
            "<DTUSER>20260506123456.123456</DTUSER><REFNUM>0004</REFNUM>"
            "<CCACCTTO><ACCTID>DEST</ACCTID></CCACCTTO>"
            "<ORIGCURRENCY><CURRATE>1.234</CURRATE><CURSYM>EUR</CURSYM></ORIGCURRENCY>",
            date="00000000",
        ),
        strict=False,
    )
    output = StringIO()
    dump(document, output, strict=False)
    original = document.accounts[0].statement
    parsed = loads(output.getvalue(), strict=False).accounts[0].statement
    assert isinstance(original, Statement) and isinstance(parsed, Statement)
    (before,) = original.transactions
    (after,) = parsed.transactions
    assert after.original_currency == before.original_currency
    assert after.account_to is not None and after.account_to.account_id == "DEST"
    assert after.posted_date is None
    assert after.user_date == before.user_date
    assert after.reference_number == "0004"


def test_writer_after_failure() -> None:
    report = loads(bank(), strict=False)
    closed = StringIO()
    closed.close()
    with pytest.raises(ValueError, match="closed"):
        dump(report, closed, strict=False)
    assert dumps(report, strict=False).endswith("</OFX>")
    report.accounts.append(Account(kind=AccountType.BANK))
    with pytest.raises(TypeError, match="statement"):
        dumps(report, strict=False)


def test_editor_handles_none_encoding(tmp_path: Path) -> None:
    document = Editor(
        "ENCODING:NONE\nCHARSET:NONE\n\n" + bank("<NAME>Café</NAME>"), strict=False
    )
    path = tmp_path / "unicode.ofx"
    document.write(path)
    assert "Café" in path.read_text(encoding="utf-8")
    assert Editor(path, strict=False)["name"][0].data == "Café"
