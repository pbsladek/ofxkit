from io import BytesIO
from pathlib import Path
from typing import Literal

import pytest

import ofxkit
from ofxkit import BankAccount, BankStatement, dump, dumps, loads
from ofxkit.editor import Editor
from ofxkit.exceptions import StructureError

from .support import bank


def test_tree_operations(tmp_path: Path) -> None:
    doc = Editor(mode="compatible")
    assert doc.find("item") is None
    assert doc.findall("item") == []
    first = doc.add("item")
    first.set_text("memo", "one")
    second = doc.add("ITEM")
    second.set_text("memo", "two")
    third = doc.add("item")
    third.set_text("memo", "three")
    assert [tag.text for tag in doc.findall("memo")] == ["one", "two", "three"]
    assert third.get_text("memo") == "three"
    assert third.tag == "ITEM"
    assert first.find("item") is None
    with pytest.raises(StructureError):
        doc.set_text("item", "ambiguous")
    third.remove(third.findall("memo")[0])
    assert third.get_text("memo") is None
    assert not hasattr(third, "missing")
    doc.remove(third)
    assert len(doc.findall("item")) == 2
    doc.remove(second)
    assert doc.findall("memo")[0].text == "one"
    assert "\t\t<MEMO>one" in doc.dumps()
    path = tmp_path / "test.qfx"
    doc.save(path)
    assert Editor.load(path, mode="compatible").findall("memo")[0].text == "one"
    assert Editor.load(str(path), mode="compatible").findall("memo")[0].text == "one"


@pytest.mark.parametrize(
    "text", ["<OFX><NAME>unclosed", "<OTHER></OTHER>", "missing root"]
)
def test_invalid_tree(text: str) -> None:
    with pytest.raises(StructureError):
        Editor.loads(text, mode="compatible")


def test_editing_preserves_encoding(tmp_path: Path) -> None:
    path = tmp_path / "file.ofx"
    doc = Editor.loads("ENCODING:USASCII\nCHARSET:1252\n\n" + bank(), mode="compatible")
    doc.findall("stmttrn")[0].set_text("memo", "Café & Tea")
    doc.save(path)
    assert b"Caf\xe9 &amp; Tea" in path.read_bytes()
    assert Editor.load(path, mode="compatible").findall("memo")[0].text == "Café & Tea"


def test_printer_fields_roundtrip() -> None:
    document = loads(
        bank(
            "<DTUSER>20260506123456.123456</DTUSER><REFNUM>0004</REFNUM>"
            "<CCACCTTO><ACCTID>DEST</ACCTID></CCACCTTO>"
            "<ORIGCURRENCY><CURRATE>1.234</CURRATE><CURSYM>EUR</CURSYM></ORIGCURRENCY>",
            date="00000000",
        ),
        mode="compatible",
    )
    output = BytesIO()
    dump(document, output, mode="compatible")
    original = document.accounts[0].statement
    parsed = loads(output.getvalue().decode(), mode="compatible").accounts[0].statement
    assert isinstance(original, BankStatement) and isinstance(parsed, BankStatement)
    (before,) = original.transactions
    (after,) = parsed.transactions
    assert after.original_currency == before.original_currency
    assert after.account_to is not None and after.account_to.account_id == "DEST"
    assert after.posted_date is None
    assert after.user_date == before.user_date
    assert after.reference_number == "0004"


def test_writer_after_failure() -> None:
    report = loads(bank(), mode="compatible")
    closed = BytesIO()
    closed.close()
    with pytest.raises(ValueError, match="closed"):
        dump(report, closed, mode="compatible")
    assert dumps(report, mode="compatible").endswith("</OFX>")
    report.accounts.append(BankAccount())
    with pytest.raises(ofxkit.SerializationError, match="statement"):
        dumps(report, mode="compatible")


def test_editor_handles_none_encoding(tmp_path: Path) -> None:
    document = Editor.loads(
        "ENCODING:NONE\nCHARSET:NONE\n\n" + bank("<NAME>Café</NAME>"), mode="compatible"
    )
    path = tmp_path / "unicode.ofx"
    document.save(path)
    assert "Café" in path.read_text(encoding="utf-8")
    assert Editor.load(path, mode="compatible").findall("name")[0].text == "Café"


@pytest.mark.parametrize("mode", ["strict", "compatible"])
def test_live_root_edit_cannot_be_silently_rewritten(
    mode: Literal["strict", "compatible"], tmp_path: Path
) -> None:
    from .test_standard import XML

    doc = Editor.loads(XML, mode=mode)
    path = tmp_path / "statement.ofx"
    doc.save(path)
    original = path.read_bytes()
    doc.xml.tag = "OTHER"
    assert not doc.validate().valid
    with pytest.raises(StructureError, match="root"):
        doc.save(path, overwrite=True)
    assert path.read_bytes() == original
    doc.xml.tag = "OFX"
    assert doc.validate().valid


@pytest.mark.parametrize(
    "children", ["<NAME>one</NAME><NAME>two</NAME>", "<NAME><OTHER>two</OTHER></NAME>"]
)
def test_text_reads_reject_ambiguous_scalars(children: str) -> None:
    doc = Editor.loads(f"<OFX>{children}</OFX>", mode="compatible")
    with pytest.raises(StructureError, match="unique|scalar"):
        doc.get_text("NAME")
    assert doc.find("NAME") is not None


def test_compatible_editor_rejects_nested_document() -> None:
    with pytest.raises(StructureError, match="root"):
        Editor.loads("<OFX><EXTRA><OFX/></EXTRA></OFX>", mode="compatible")
    doc = Editor.loads("<OFX><EXTRA/></OFX>", mode="compatible")
    doc.require("EXTRA").add("OFX")
    with pytest.raises(StructureError, match="root"):
        doc.dumps()
