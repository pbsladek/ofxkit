"""Generate synthetic response trees from the versioned DTD and XSD rules."""

import re
from collections import Counter
from collections.abc import Mapping
from itertools import product
from xml.etree import ElementTree as ET

from ofxkit import FileFormat, OfxVersion
from ofxkit._validation.rules import _select, _tables

from .test_standard import DECL, PI, SGML

CASES = list(product(OfxVersion, FileFormat, range(3)))
SIGNON_PRIVATE = {"USERKEY", "TSKEYEXPIRE", "SESSCOOKIE", "ACCESSKEY"}
_VALUES = {
    "CODE": "0",
    "SEVERITY": "INFO",
    "LANGUAGE": "ENG",
    "CURDEF": "USD",
    "CURSYM": "CAD",
    "CORRECTACTION": "REPLACE",
    "IMAGEREFTYPE": "OPAQUE",
    "ACCTTYPE": "CHECKING",
    "ACCTTYPE2": "CMA",
    "SUBACCTTO": "MARGIN",
    "CLTCOOKIE": "placeholder",
    "SESSCOOKIE": "placeholder",
    "USERKEY": "placeholder",
    "ACCESSKEY": "placeholder",
    "USERID": "placeholder",
    "ESCRWTOTAL": "5",
    "TRNAMT": "10",
    "BALAMT": "123.45",
    "DTSTART": "20260101",
    "DTEND": "20260401",
}


def _members(rule: str, variant: int) -> list[str]:
    """Include optional fields and each branch of repeatable choices once."""
    rule = re.sub(r"\(\(([^()]+)\)\)\+", r"(\1)+", rule)
    rule = rule.replace("(NAME|(PAYEE|PAYEE2))", "(NAME|PAYEE|PAYEE2)")
    tokens = re.findall(r"[A-Z][A-Z0-9_.]*|[()|]|\{0,2\}|[+*?]", rule)

    def group() -> list[list[str]]:
        choices: list[list[str]] = [[]]
        while tokens:
            token = tokens.pop(0)
            if token == ")":
                break
            if token == "|":
                choices.append([])
            elif token == "(":
                nested = group()
                if tokens and tokens[0] in ("+", "*"):
                    for branch in nested:
                        choices[-1].extend(branch)
                else:
                    choices[-1].extend(nested[variant % len(nested)])
            elif token not in ("?", "{0,2}", "+", "*"):
                choices[-1].append(token)
        return choices

    return group()[0]


def statement(
    version: OfxVersion,
    fmt: FileFormat,
    variant: int,
    *,
    grammar: Mapping[str, str] | None = None,
) -> ET.Element:
    rules = _tables()
    counts: Counter[str] = Counter()

    def build(tag: str, parent: str = "") -> ET.Element:
        node = ET.Element(tag)
        counts[tag] += 1
        if tag in rules["children"]:
            rule = (
                grammar[tag]
                if grammar is not None
                else _select(rules["children"][tag], version)
            )
            for name in _members(rule, variant):
                node.append(build(name, tag))
            if fmt == FileFormat.QFX:
                if tag == "SONRS":
                    ET.SubElement(node, "INTU.BID").text = f"000{variant}"
                if tag in ("AVAILBAL", "INVTRAN", "BANKACCTTO", "STMTTRNP"):
                    ET.SubElement(node, "INTU.EXTRA").text = f"{tag}-{counts[tag]}"
            return node
        value = _select(rules["values"][tag], version)
        if tag == "ORG":
            node.text = ("Example Bank", "Demo Credit Union", "Example Brokerage")[
                variant
            ]
        elif tag == "FID":
            node.text = f"000{variant + 1}"
        elif tag in _VALUES:
            node.text = _VALUES[tag]
        elif tag == "TRNTYPE":
            node.text = "HOLD" if parent == "STMTTRNP" else "XFER"
        elif tag in ("FITID", "TRNUID", "ACCTID", "UNIQUEID"):
            node.text = f"{counts[tag]:05}"
        elif " " in value:
            node.text = value.split()[0]
        elif value == "date":
            node.text = "20260301"
        elif value == "empty":
            node.text = ""
        elif value.startswith("A"):
            node.text = f"{tag}-{counts[tag]}"[: int(value[1:])]
        else:
            node.text = "1"
        return node

    return build("OFX")


def envelope(root: ET.Element, version: OfxVersion) -> str:
    header = (
        DECL + PI.replace("230", version)
        if version.is_xml
        else SGML.replace("102", version)
    )
    return header + ET.tostring(root, encoding="unicode", short_empty_elements=False)


def wire_tree(wire: str, version: OfxVersion) -> ET.Element:
    if not version.is_xml:
        wire = wire[wire.index("<OFX>") :]
        wire = re.sub(r"<([A-Z0-9_.]+)>([^<\r\n]+)(?=\r?\n)", r"<\1>\2</\1>", wire)
    root = ET.fromstring(wire)
    root.tag = "OFX"
    return root
