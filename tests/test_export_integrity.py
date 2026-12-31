from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from ofxkit import Editor, SerializationError, dump, dump_bytes, dumps, loads

from .test_qfx import QFX
from .test_standard import BODY, SGML, XML


@pytest.mark.parametrize("value", ["false", 1, object()])
def test_only_boolean_consent_can_replace_or_discard(
    tmp_path: Path, value: Any
) -> None:
    path = tmp_path / "existing.ofx"
    path.write_bytes(b"original")
    report = loads(XML)
    with pytest.raises(TypeError, match="overwrite"):
        dump(report, path, overwrite=value)
    assert path.read_bytes() == b"original"
    with pytest.raises(TypeError, match="overwrite"):
        Editor.loads(XML).save(path, overwrite=value)
    assert path.read_bytes() == b"original"
    recovered = loads(XML.replace("-1,25", "bad", 1), mode="recover")
    assert recovered.discarded_count == 1
    with pytest.raises(TypeError, match="allow_data_loss"):
        dump(recovered, path, overwrite=True, allow_data_loss=value)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    "literal", ["." + "1" * 31, "-." + "2" * 30, "," + "0" * 30 + "1", "-," + "0" * 30]
)
def test_amount_exactly_fills_wire_field(literal: str) -> None:
    assert len(literal) == 32
    expected = Decimal(literal.replace(",", "."))
    data = XML.replace("-1,25", literal, 1)
    report = loads(data)
    assert next(report.iter_transactions())[1].amount.as_tuple() == expected.as_tuple()
    editor = Editor.loads(data)
    trn = editor.find("STMTTRN")
    assert trn
    trn.set_decimal("TRNAMT", expected)
    for encoded in (dump_bytes(report), editor.dump_bytes()):
        raw = ET.fromstring(encoded).findtext(".//TRNAMT")
        assert raw == literal.replace(",", ".")
        assert (
            next(loads(encoded).iter_transactions())[1].amount.as_tuple()
            == expected.as_tuple()
        )
    next(report.iter_transactions())[1].amount = Decimal(
        literal.replace(",", ".") + "1"
    )
    with pytest.raises(SerializationError, match="Out-of-range TRNAMT"):
        dumps(report)


@pytest.mark.parametrize("source", [XML, SGML + BODY], ids=["xml", "sgml"])
@pytest.mark.parametrize("text", ["one\rtwo", "one\r\ntwo", "one\n& <two>"])
def test_embedded_line_endings_survive_serialization(source: str, text: str) -> None:
    report = loads(source)
    next(report.iter_transactions())[1].memo = text
    doc = Editor.loads(source)
    trn = doc.find("STMTTRN")
    assert trn
    trn.set_text("MEMO", text)
    for encoded in (doc.dump_bytes(), dump_bytes(report)):
        if "\r" in text:
            assert b"&#13;" in encoded
        if source == XML:
            assert ET.fromstring(encoded).findtext(".//MEMO") == text
        for mode in ("strict", "compatible"):
            assert next(loads(encoded, mode=mode).iter_transactions())[1].memo == text


@pytest.mark.parametrize(
    "reference,expected", [("&#233;", "é"), ("&#x1F4B3;", "💳"), ("&#128;", "\u0080")]
)
def test_qualified_xml_numeric_references_keep_xml_meaning(
    reference: str, expected: str
) -> None:
    data = dumps(loads(QFX, format="qfx")).replace("Café", f"A{reference}B")
    assert "<ofx:OFX" in data and reference in data
    for mode in ("strict", "compatible", "recover"):
        report = loads(data, format="qfx", mode=mode)
        assert next(report.iter_transactions())[1].payee == f"A{expected}B & Tea"
        assert report.diagnostics == ()


def test_legacy_zone_separator_is_removed_for_strict_xml() -> None:
    legacy = SGML + BODY.replace(".123[-5:EST]", ".123 [-5:EST]")
    report = loads(legacy)
    report.headers = loads(XML).headers
    output = dumps(report)
    assert ET.fromstring(output).findtext(".//DTPOSTED") == "20260402123456.123[-5:EST]"
    assert loads(output).accounts == report.accounts
