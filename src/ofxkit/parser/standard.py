"""Offline validation of OFX statement response files."""

import json
import re
from collections.abc import Mapping
from decimal import Decimal, localcontext
from functools import cache
from pathlib import Path
from xml.etree.ElementTree import Element

from ..exceptions import ParseError
from .values import parse_date

SGML_KEYS = (
    "OFXHEADER",
    "DATA",
    "VERSION",
    "SECURITY",
    "ENCODING",
    "CHARSET",
    "COMPRESSION",
    "OLDFILEUID",
    "NEWFILEUID",
)
XML_KEYS = ("OFXHEADER", "VERSION", "SECURITY", "OLDFILEUID", "NEWFILEUID")
XML_ROOT = "{http://ofx.net/types/2003/04}OFX"
XML_START = '<ofx:OFX xmlns:ofx="http://ofx.net/types/2003/04">'
_XML = re.compile(r"""<\?xml\s+version\s*=\s*(['"])1\.0\1[^?]*\?>\s*""")
_PI = re.compile(r"<\?OFX\s+([^?]+)\?>")
_ATTR = re.compile(r"""([A-Z]+)\s*=\s*(['"])([^'"<>\s&]+)\2(?:\s+|$)""")
_VENDOR_PI = re.compile(_PI.pattern, re.IGNORECASE | re.ASCII)
_VENDOR_ATTR = re.compile(
    r"""([A-Z]+)\s*=\s*(['"]?)([A-Z0-9_.-]+)\2(?:\s+|$)""", re.IGNORECASE | re.ASCII
)
_NAME = re.compile(r"[A-Z][A-Z_0-9.]*")
_DATE = re.compile(
    r"[0-9]{8}(?:[0-9]{6}(?:\.[0-9]{3}(?:\s*\[([+-]?[0-9]{1,2}(?:\.[0-9]{1,2})?)(?::[^\[\]]+)?\])?)?)?"
)
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)")


def check_headers(headers: Mapping[str, str | None], xml: bool) -> None:
    version = headers.get("VERSION")
    if set(headers) != set(XML_KEYS if xml else SGML_KEYS):
        raise ParseError("Incomplete or unexpected OFX headers")
    if headers["OFXHEADER"] != ("200" if xml else "100"):
        raise ParseError("Invalid OFXHEADER")
    if not version or version not in (
        ("203", "211", "220", "230") if xml else ("102", "103", "160")
    ):
        raise ParseError("Unsupported OFX VERSION")
    if headers["SECURITY"] is not None or headers.get("COMPRESSION") is not None:
        raise ParseError("Unsupported OFX security or compression")
    for key in ("OLDFILEUID", "NEWFILEUID"):
        if headers[key] is not None and not re.fullmatch(
            r"[A-Za-z0-9-]{1,36}", headers[key] or ""
        ):
            raise ParseError("Invalid OFX file UID")
    if not xml and (
        headers["DATA"] != "OFXSGML"
        or headers["ENCODING"] not in ("USASCII", "UTF-8")
        or headers["CHARSET"] not in (None, "1252", "ISO-8859-1")
    ):
        raise ParseError("Invalid OFX data or encoding")


def read_headers(prefix: str, strict: bool) -> dict[str, str | None] | None:
    declaration = _XML.match(prefix)
    pi = (_PI if strict else _VENDOR_PI).match(
        prefix, declaration.end() if declaration else 0
    )
    if pi:
        headers: dict[str, str | None] = {}
        pos = 0
        while pos < len(pi[1]):
            attr = (_ATTR if strict else _VENDOR_ATTR).match(pi[1], pos)
            if not attr or attr[1].upper() in headers:
                raise ParseError("Invalid OFX processing instruction")
            headers[attr[1].upper()] = (
                None
                if attr[3] == "NONE" or (not strict and attr[3].upper() == "NONE")
                else attr[3]
            )
            pos = attr.end()
        if strict:
            if declaration is None:
                raise ParseError("Missing XML declaration")
            check_headers(headers, True)
        return headers
    if not strict:
        return None
    if not prefix.startswith("OFXHEADER:"):
        raise ParseError("Missing OFX header or XML declarations")
    lines = prefix.replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[-2] or lines[-1].strip():
        raise ParseError("Expected a blank line after OFX headers")
    headers = {}
    for line in lines[:-2]:
        key, sep, value = line.partition(":")
        if not sep or not value or key in headers:
            raise ParseError("Malformed or duplicate OFX header")
        headers[key] = None if value == "NONE" else value
    check_headers(headers, False)
    return headers


type Rule = str | dict[str, str]


@cache
def _tables() -> dict[str, dict[str, Rule]]:
    path = Path(__file__).with_name("statement_rules.json")
    with path.open(encoding="utf-8") as stream:
        tables: dict[str, dict[str, Rule]] = json.load(stream)
    return tables


def is_leaf(name: str) -> bool:
    return name in _tables()["values"] and name != "SECLISTRS"


def _select(rule: Rule, version: str) -> str:
    if isinstance(rule, str):
        return rule
    return next(
        (r for versions, r in rule.items() if version in versions.split(",")), ""
    )


@cache
def _children(name: str, version: str) -> tuple[re.Pattern[str], frozenset[str]]:
    rule = _select(_tables()["children"][name], version)
    # Only the packaged grammar is compiled. A delimiter separates tags with common prefixes.
    pattern = _NAME.sub(lambda m: "(?:" + re.escape(m[0]) + ",)", rule).replace(" ", "")
    return re.compile(pattern), frozenset(_NAME.findall(rule))


@cache
def _field(name: str, version: str) -> str | frozenset[str]:
    rule = _select(_tables()["values"][name], version)
    return frozenset(rule.split()) if " " in rule else rule


def _valid(value: str, rule: str | frozenset[str]) -> bool:
    if isinstance(rule, frozenset):
        return value in rule
    if rule == "empty":
        return not value
    if not value:
        return False
    if rule == "date":
        match = _DATE.fullmatch(value)
        if not match or (match[1] and abs(float(match[1])) > 12):
            return False
        try:
            return parse_date(value) is not None
        except ValueError, OverflowError:
            return False
    if rule in ("positive", "decimal"):
        return (
            len(value) <= 32
            and (rule != "positive" or value[0] != "-")
            and bool(_DECIMAL.fullmatch(value))
        )
    return len(value) <= int(rule[1:]) and (
        rule[0] == "A" or value.isascii() and value.isdecimal()
    )


def _check_loan_payment(node: Element, loan: Element) -> None:
    with localcontext() as context:
        # The sum can span 32 integral and 31 fractional digits plus carry.
        context.prec = 70
        parts = Decimal(0)
        for part in loan:
            text = (
                part.findtext("ESCRWTOTAL", "")
                if part.tag == "ESCRWAMT"
                else part.text or ""
            )
            parts += Decimal(text.replace(",", "."))
        if parts != Decimal(node.findtext("TRNAMT", "").replace(",", ".")):
            raise ParseError("Loan payment components do not match TRNAMT")


def validate(root: Element, version: str, *, writing: bool = False) -> None:
    if root.tag == XML_ROOT and version.startswith("2"):
        root.tag = "OFX"
    if root.tag != "OFX":
        raise ParseError("Expected OFX root")
    tables = _tables()
    legacy = version.startswith("1") and not writing
    identifiers: dict[tuple[str, ...], set[str]] = {}

    def visit(node: Element, seen: set[str], parent: str = "") -> None:
        name = node.tag
        value = (node.text or "").strip()
        if node.attrib:
            raise ParseError("Unexpected OFX attributes")
        if name in tables["values"]:
            rule = (
                "SVCSTATUS2"
                if name == "SVCSTATUS" and parent == "PRESACCTINFO"
                else name
            )
            constraint = _field(rule, version)
            if (
                constraint == "date"
                and version.startswith("2")
                and re.search(r"\s\[", value)
            ):
                raise ParseError(f"Invalid {name}")
            if len(node) or not _valid(value, constraint):
                raise ParseError(f"Invalid {name}")
            return
        pattern, allowed = _children(name, version)
        if value or any((child.tail or "").strip() for child in node):
            raise ParseError(f"Mixed text in {name}")
        if legacy:
            node[:] = [c for c in node if c.tag in allowed]
        if not pattern.fullmatch("".join(c.tag + "," for c in node)):
            raise ParseError(f"Invalid, missing or out-of-order fields in {name}")
        if name in ("STMTRS", "CCSTMTRS", "INVSTMTRS"):
            source = next(child for child in node if child.tag.endswith("ACCTFROM"))
            key = (
                name,
                *(
                    (source.findtext(k) or "").strip()
                    for k in ("BANKID", "BRANCHID", "BROKERID", "ACCTID")
                ),
            )
            key += (
                (
                    source.findtext("ACCTTYPE") or source.findtext("ACCTTYPE2") or ""
                ).strip(),
            )
            seen = identifiers.setdefault(key, set())
        for child in node:
            visit(child, seen, name)
        if name == "STMTTRN" and (loan := node.find("LOANPMTINFO")) is not None:
            _check_loan_payment(node, loan)
        if name == "STMTTRN" and node.findtext("TRNTYPE", "").strip() == "HOLD":
            raise ParseError("HOLD is only valid for pending transactions")
        if (
            name == "STMTTRNP"
            and node.find("DTEXPIRE") is not None
            and node.findtext("TRNTYPE", "").strip() != "HOLD"
        ):
            raise ParseError("DTEXPIRE requires a pending HOLD")
        if name in ("STMTTRN", "INVTRAN"):
            fitid = (node.findtext("FITID") or "").strip()
            if fitid in seen:
                raise ParseError("Duplicate FITID within account")
            seen.add(fitid)

    visit(root, set())


@cache
def field_order(name: str, version: str) -> dict[str, int]:
    rule = _select(_tables()["children"][name], version)
    return {key: index for index, key in enumerate(_NAME.findall(rule))}
