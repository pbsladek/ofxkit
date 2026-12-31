"""Offline validation of OFX statement response files."""

import json
import re
from collections.abc import Mapping
from functools import cache, lru_cache
from pathlib import Path
from xml.etree.ElementTree import Element

from .._codec.dates import has_standard_date_shape, parse_date
from .._codec.tags import POSITIONS, TRADES
from ..diagnostics import Diagnostic, ValidationResult
from ..enums import AccountKind, OfxVersion
from ..exceptions import UnsupportedVersionError, ValidationError
from ..models import AccountIdentity, Institution
from .banking import validate_transaction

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
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)")


def check_headers(headers: Mapping[str, str | None], xml: bool) -> None:
    version = headers.get("VERSION")
    if set(headers) != set(XML_KEYS if xml else SGML_KEYS):
        raise ValidationError("Incomplete or unexpected OFX headers")
    if headers["OFXHEADER"] != ("200" if xml else "100"):
        raise ValidationError("Invalid OFXHEADER")
    if not version or version not in OfxVersion or OfxVersion(version).is_xml != xml:
        raise UnsupportedVersionError("Unsupported OFX VERSION")
    if headers["SECURITY"] is not None or headers.get("COMPRESSION") is not None:
        raise ValidationError("Unsupported OFX security or compression")
    for key in ("OLDFILEUID", "NEWFILEUID"):
        if headers[key] is not None and not re.fullmatch(
            r"[A-Za-z0-9-]{1,36}", headers[key] or ""
        ):
            raise ValidationError("Invalid OFX file UID")
    if not xml and (
        headers["DATA"] != "OFXSGML"
        or headers["ENCODING"] not in ("USASCII", "UTF-8")
        or headers["CHARSET"] not in (None, "1252", "ISO-8859-1")
    ):
        raise ValidationError("Invalid OFX data or encoding")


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
                raise ValidationError("Invalid OFX processing instruction")
            headers[attr[1].upper()] = (
                None
                if attr[3] == "NONE" or (not strict and attr[3].upper() == "NONE")
                else attr[3]
            )
            pos = attr.end()
        if strict:
            if declaration is None:
                raise ValidationError("Missing XML declaration")
            check_headers(headers, True)
        return headers
    if not strict:
        return None
    if not prefix.startswith("OFXHEADER:"):
        raise ValidationError("Missing OFX header or XML declarations")
    lines = prefix.replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[-2] or lines[-1].strip():
        raise ValidationError("Expected a blank line after OFX headers")
    headers = {}
    for line in lines[:-2]:
        key, sep, value = line.partition(":")
        if not sep or not value or key in headers:
            raise ValidationError("Malformed or duplicate OFX header")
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
        if not has_standard_date_shape(value):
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


_ACCOUNTS = {
    "STMTRS": AccountKind.BANK,
    "CCSTMTRS": AccountKind.CREDIT_CARD,
    "INVSTMTRS": AccountKind.INVESTMENT,
}
_LISTINGS = {"BANKACCTINFO", "CCACCTINFO", "INVACCTINFO"}
_ENTRIES = {t.upper() for t in TRADES | POSITIONS} | {
    "STMTTRN",
    "STMTTRNP",
    "INVBANKTRAN",
}


def _report_errors(
    root: Element, failures: dict[Element, ValidationError], ignored: set[Element]
) -> None:
    diagnostics: list[Diagnostic] = []
    current = -1

    def walk(
        node: Element,
        path: tuple[str, ...],
        account: int | None = None,
        entry: int | None = None,
    ) -> None:
        nonlocal current
        tag = "OFX" if node is root else node.tag
        if tag in _ACCOUNTS or tag in _LISTINGS:
            current += 1
            account = current
        path = (*path, tag)
        if error := failures.get(node):
            diagnostics.append(
                Diagnostic._rejected(
                    error,
                    path=path,
                    account_index=account,
                    entry_index=entry,
                )
            )
        index = 0
        for child in node:
            if child in ignored:
                continue
            if child.tag in _ENTRIES and tag in (
                "BANKTRANLIST",
                "BANKTRANLISTP",
                "INVTRANLIST",
                "INVPOSLIST",
            ):
                walk(child, path, account, index)
                index += 1
            else:
                walk(child, path, account, entry)

    walk(root, ())
    if not diagnostics:
        raise next(iter(failures.values()))
    ValidationResult(diagnostics=tuple(diagnostics)).raise_for_errors()


def _structure_error(
    node: Element, children: Element | list[Element], version: str
) -> tuple[Element, ValidationError]:
    name = "OFX" if node.tag == XML_ROOT else node.tag
    order = field_order(name, version)
    previous = None
    for child in children:
        if child.tag not in order:
            return node, ValidationError(
                f"Unexpected field in {name}", code="UNEXPECTED_FIELD"
            )
        if previous is not None and order[child.tag] < order[previous.tag]:
            return child, ValidationError(
                f"{child.tag} must appear before {previous.tag}",
                code="INVALID_FIELD_ORDER",
            )
        previous = child
    return node, ValidationError(
        f"Invalid, missing or out-of-order fields in {name}", code="INVALID_STRUCTURE"
    )


def validate(
    root: Element,
    version: str,
    *,
    writing: bool = False,
    extensions: set[Element] | None = None,
) -> list[tuple[Element, list[Element]]]:
    """Check a tree and return legacy import filters without modifying the input."""
    filters: list[tuple[Element, list[Element]]] = []
    failures: dict[Element, ValidationError] = {}
    if root.tag != "OFX" and not (root.tag == XML_ROOT and version.startswith("2")):
        raise ValidationError("Expected OFX root")
    tables = _tables()
    legacy = version.startswith("1") and not writing
    identifiers: dict[AccountIdentity, set[str]] = {}
    fi = root.find("SIGNONMSGSRSV1/SONRS/FI")
    institution = (
        Institution(organization=fi.findtext("ORG"), id=fi.findtext("FID"))
        if fi is not None
        else None
    )

    def visit(node: Element, seen: set[str], parent: str = "") -> None:
        name = "OFX" if node is root else node.tag
        value = (node.text or "").strip()
        if node.attrib:
            raise ValidationError("Unexpected OFX attributes")
        if name in tables["values"]:
            rule = (
                "SVCSTATUS2"
                if name == "SVCSTATUS" and parent == "PRESACCTINFO"
                else name
            )
            constraint = _field(rule, version)
            spaced_offset = (
                constraint == "date"
                and version.startswith("2")
                and re.search(r"\s\[", value)
            )
            if spaced_offset or len(node) or not _valid(value, constraint):
                raise ValidationError(
                    f"Invalid {name}",
                    code="INVALID_TRANSACTION_AMOUNT"
                    if name == "TRNAMT"
                    else "INVALID_FIELD",
                )
            return
        pattern, allowed = _children(name, version)
        if value or any((child.tail or "").strip() for child in node):
            raise ValidationError(f"Mixed text in {name}")
        children: Element | list[Element] = node
        if extensions:
            children = [c for c in node if c not in extensions]
        if legacy:
            kept = [c for c in children if c.tag in allowed]
            if len(kept) != len(children):
                filters.append(
                    (
                        node,
                        [
                            c
                            for c in node
                            if c.tag in allowed or (extensions and c in extensions)
                        ],
                    )
                )
            children = kept
        if not pattern.fullmatch("".join(c.tag + "," for c in children)):
            target, error = _structure_error(node, children, version)
            failures[target] = error
            return
        if name in _ACCOUNTS:
            source = next(child for child in children if child.tag.endswith("ACCTFROM"))

            def field(tag: str) -> str | None:
                return (source.findtext(tag) or "").strip() or None

            key = AccountIdentity(
                kind=_ACCOUNTS[name],
                institution=institution,
                account_id=field("ACCTID"),
                routing_number=field("BANKID"),
                branch_id=field("BRANCHID"),
                broker_id=field("BROKERID"),
                account_type=field("ACCTTYPE") or field("ACCTTYPE2"),
            )
            seen = identifiers.setdefault(key, set())
        before = len(failures)
        for child in children:
            if len(failures) >= 100:
                return
            try:
                visit(child, seen, name)
            except ValidationError as error:
                failures[child] = error
        if len(failures) != before:
            return
        if name in ("STMTTRN", "STMTTRNP"):
            validate_transaction(node, allowed)
        if name in ("STMTTRN", "INVTRAN"):
            fitid = (node.findtext("FITID") or "").strip()
            if fitid in seen:
                identifier = node.find("FITID")
                assert identifier is not None
                failures[identifier] = ValidationError(
                    "Duplicate FITID within account", code="DUPLICATE_FITID"
                )
            seen.add(fitid)

    try:
        visit(root, set())
    except ValidationError as error:
        failures[root] = error
    if failures:
        ignored = set(extensions or ())
        for parent, kept in filters:
            ignored.update(set(parent).difference(kept))
        _report_errors(root, failures, ignored)
    return filters


@lru_cache(maxsize=2048)
def field_order(name: str, version: str) -> dict[str, int]:
    rule = _select(_tables()["children"].get(name, ""), version)
    return {key: index for index, key in enumerate(_NAME.findall(rule))}
