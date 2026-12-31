from xml.etree import ElementTree as ET

import pytest

from ofxkit import ParseError
from ofxkit._context import ReadOptions
from ofxkit._parser.document import parse
from ofxkit._qfx import validate_qfx
from ofxkit.enums import ParseMode
from tests.support import bank
from tests.test_qfx import QFX
from tests.test_standard import XML


def test_independent_diagnostics() -> None:
    options = ReadOptions(mode=ParseMode.COMPATIBLE)
    first = parse(XML, options)
    second = parse(bank(date="00000000"), options)
    assert first.diagnostics == ()
    assert second.diagnostics


def test_failed_validation_is_pure() -> None:
    tree = ET.fromstring(QFX.replace("-1.25", "null"))
    before = ET.tostring(tree)
    with pytest.raises(ParseError):
        validate_qfx(tree, "230", qfx=True, writing=False, diagnostics=[])
    assert ET.tostring(tree) == before
