"""Offline validation of OFX statement response files."""

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from functools import cache, lru_cache
from pathlib import Path
from xml.etree.ElementTree import Element

from .._codec.dates import date_error, has_standard_date_shape, parse_date
from .._codec.tags import POSITIONS, SECURITIES, TRADES
from .._codes import decimal_code, duplicate_code, missing_code
from ..diagnostics import Diagnostic, ValidationResult
from ..enums import AccountKind, ErrorCode, OfxVersion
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
    keys = XML_KEYS if xml else SGML_KEYS
    if missing := [key for key in keys if key not in headers]:
        raise ValidationError(
            f"Missing required OFX headers {', '.join(missing)}",
            code=ErrorCode.MISSING_HEADER,
            path=(missing[0],),
        )
    if len(headers) != len(keys):
        raise ValidationError(
            f"Unexpected OFX header. Allowed headers are {', '.join(keys)}",
            code=ErrorCode.INVALID_HEADER,
        )
    expected = "200" if xml else "100"
    if headers["OFXHEADER"] != expected:
        raise ValidationError(
            f"Invalid OFXHEADER. Expected {expected}",
            code=ErrorCode.INVALID_HEADER,
            path=("OFXHEADER",),
        )
    if not version or version not in OfxVersion or OfxVersion(version).is_xml != xml:
        supported = ", ".join(v.value for v in OfxVersion if v.is_xml == xml)
        raise UnsupportedVersionError(
            f"Unsupported OFX VERSION. Expected one of {supported} for OFXHEADER {expected}",
            path=("VERSION",),
        )
    for key in ("SECURITY", "COMPRESSION"):
        if headers.get(key) is not None:
            raise ValidationError(
                f"Unsupported OFX header {key}. Expected NONE",
                code=ErrorCode.UNSUPPORTED_SECURITY
                if key == "SECURITY"
                else ErrorCode.UNSUPPORTED_COMPRESSION,
                path=(key,),
            )
    for key in ("OLDFILEUID", "NEWFILEUID"):
        if headers[key] is not None and not re.fullmatch(
            r"[A-Za-z0-9-]{1,36}", headers[key] or ""
        ):
            raise ValidationError(
                f"Invalid OFX header {key}. Use 1 to 36 letters, digits or hyphens",
                code=ErrorCode.INVALID_HEADER,
                path=(key,),
            )
    if not xml:
        for key, choices in (
            ("DATA", ("OFXSGML",)),
            ("ENCODING", ("USASCII", "UTF-8")),
            ("CHARSET", (None, "1252", "ISO-8859-1")),
        ):
            if headers[key] not in choices:
                allowed = ", ".join(value or "NONE" for value in choices)
                raise ValidationError(
                    f"Invalid OFX header {key}. Expected {allowed}",
                    code=ErrorCode.INVALID_ENCODING
                    if key in ("ENCODING", "CHARSET")
                    else ErrorCode.INVALID_HEADER,
                    path=(key,),
                )


def duplicate_header(key: str, line: int | None = None) -> ValidationError:
    return ValidationError(
        "Malformed or duplicate OFX header. Keep only one occurrence",
        code=ErrorCode.DUPLICATE_HEADER,
        path=(key,) if key in SGML_KEYS else (),
        line=line,
    )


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
            if attr and attr[1].upper() in headers:
                raise duplicate_header(attr[1].upper())
            if not attr:
                raise ValidationError(
                    "Invalid OFX processing instruction. Check for duplicate attributes and quote each value",
                    code=ErrorCode.INVALID_HEADER,
                )
            headers[attr[1].upper()] = (
                None
                if attr[3] == "NONE" or (not strict and attr[3].upper() == "NONE")
                else attr[3]
            )
            pos = attr.end()
        if strict:
            if declaration is None:
                raise ValidationError(
                    "Missing XML declaration", code=ErrorCode.MISSING_HEADER
                )
            check_headers(headers, True)
        return headers
    if not strict:
        return None
    if not prefix.startswith("OFXHEADER:"):
        raise ValidationError(
            "Missing OFX header or XML declarations. Start with OFXHEADER:100 or an XML declaration followed by <?OFX ...?>",
            code=ErrorCode.MISSING_HEADER,
        )
    lines = prefix.replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[-2] or lines[-1].strip():
        raise ValidationError(
            "Expected a blank line after OFX headers", code=ErrorCode.INVALID_HEADER
        )
    headers = {}
    for number, line in enumerate(lines[:-2], 1):
        key, sep, value = line.partition(":")
        if key in headers:
            raise duplicate_header(key, number)
        if not sep or not value:
            raise ValidationError(
                "Malformed or duplicate OFX header. Use one KEY:VALUE per line",
                code=ErrorCode.INVALID_HEADER,
                line=number,
                path=(key,) if key in SGML_KEYS else (),
            )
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


def known_tag(name: str) -> bool:
    return name in _tables()["children"] or name in _tables()["values"]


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


def _field_code(name: str, rule: str | frozenset[str], value: str) -> ErrorCode:
    if name == "FITID" and not value:
        return ErrorCode.MISSING_TRANSACTION_ID
    if name in {"UNIQUEID", "UNIQUEIDTYPE"}:
        return ErrorCode.INVALID_SECURITY_ID
    if name == "FID" and not value:
        return ErrorCode.INVALID_IDENTIFIER
    if name in {"CORRECTACTION", "CORRECTFITID"}:
        return ErrorCode.INVALID_CORRECTION
    if name in {"TRNAMT", "CURRATE"}:
        return decimal_code(name)
    if not value:
        return ErrorCode.EMPTY_FIELD
    if name in {"ACCTTYPE", "ACCTTYPE2"}:
        return ErrorCode.INVALID_ACCOUNT_TYPE
    if isinstance(rule, frozenset):
        return ErrorCode.INVALID_ENUM_VALUE
    if rule == "date":
        return date_error(value)
    if rule in ("positive", "decimal"):
        return ErrorCode.INVALID_DECIMAL
    if rule.startswith("N"):
        return ErrorCode.INVALID_INTEGER
    if rule.startswith("A"):
        return ErrorCode.FIELD_TOO_LONG
    return ErrorCode.INVALID_FIELD


def _field_problem(rule: str | frozenset[str], value: str) -> str:
    if rule == "empty":
        return "Expected an empty element"
    if not value:
        return "Expected a nonempty value"
    if isinstance(rule, frozenset):
        if len(rule) > 24:
            return "Expected a code from the declared OFX version's list"
        return "Expected one of " + ", ".join(sorted(rule))
    if rule == "date":
        if has_standard_date_shape(value):
            return "Check the calendar date and time, including any leap second"
        return (
            "Expected YYYYMMDD or YYYYMMDDHHMMSS with optional .mmm "
            "and an optional offset after milliseconds, such as .000[-5:EST]"
        )
    if rule in ("positive", "decimal"):
        kind = "a nonnegative decimal" if rule == "positive" else "a decimal"
        return f"Expected {kind} of up to 32 characters without grouping or currency symbols"
    unit = "characters" if rule.startswith("A") else "ASCII digits"
    return f"Expected at most {rule[1:]} {unit}"


_ACCOUNTS = {
    "STMTRS": AccountKind.BANK,
    "CCSTMTRS": AccountKind.CREDIT_CARD,
    "INVSTMTRS": AccountKind.INVESTMENT,
}
_LISTINGS = {"BANKACCTINFO", "CCACCTINFO", "INVACCTINFO"}
_ENTRIES = {t.upper() for t in TRADES | POSITIONS | SECURITIES} | {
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
        if len(diagnostics) >= 100:
            return
        tag = "OFX" if node is root else node.tag
        if tag.startswith("INTU.") and tag not in {"INTU.BID", "INTU.USERID"}:
            tag = "INTU.*"
        elif not known_tag(tag) and tag not in {"INTU.BID", "INTU.USERID"}:
            tag = "*"
        if tag in _ACCOUNTS or tag in _LISTINGS:
            current += 1
            account = current
        path = (*path, tag)
        if error := failures.get(node):
            issue = error.diagnostics[0]
            diagnostics.append(
                replace(
                    issue,
                    tag=issue.tag or tag,
                    path=path if issue.path == (tag,) else (*path, *issue.path),
                    account_index=account,
                    entry_index=entry,
                )
            )
        if node in ignored:
            return
        index = 0
        for child in node:
            if child in ignored:
                if child in failures:
                    walk(child, path, account, entry)
                continue
            if child.tag in _ENTRIES and tag in (
                "BANKTRANLIST",
                "BANKTRANLISTP",
                "INVTRANLIST",
                "INVPOSLIST",
                "SECLIST",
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
    misplaced = None
    for position, child in enumerate(children, 1):
        if child.tag not in order:
            hint = f"Check whether this field belongs here in OFX {version}"
            if child.tag.startswith("INTU."):
                hint = 'For Intuit extensions use format="qfx"'
            elif known_tag(child.tag):
                hint = f"{child.tag} is not allowed here in OFX {version}"
            return node, ValidationError(
                f"Unexpected field in {name} at position {position}. {hint}",
                code=ErrorCode.UNEXPECTED_FIELD,
            )
        if (
            misplaced is None
            and previous is not None
            and order[child.tag] < order[previous.tag]
            and not (
                name == "INVTRANLIST"
                and child.tag.lower() in TRADES
                and previous.tag.lower() in TRADES
            )
        ):
            misplaced = (child, previous)
        previous = child
    problem = _sequence_problem(name, children, version, order)
    if misplaced and problem.code == ErrorCode.INVALID_STRUCTURE:
        child, prior = misplaced
        return child, ValidationError(
            f"{child.tag} must appear before {prior.tag}",
            code=ErrorCode.INVALID_FIELD_ORDER,
        )
    return node, problem


def _sequence_problem(
    name: str, children: Element | list[Element], version: str, order: dict[str, int]
) -> ValidationError:
    if name in {"BANKTRANLIST", "BANKTRANLISTP", "INVTRANLIST"}:
        dates = [tag for tag in order if tag not in _ENTRIES]
        present = {child.tag for child in children}
        if absent := [tag for tag in dates if tag not in present]:
            return ValidationError(
                f"Missing required {', '.join(absent)} in {name}",
                code=ErrorCode.MISSING_REQUIRED_FIELD,
                path=tuple(absent) if len(absent) == 1 else (),
            )
    # Bound the extra grammar checks even for a malformed list of thousands of entries.
    if len(children) <= 64:
        pattern, _ = _children(name, version)
        tags = [child.tag for child in children]
        removable = []
        for i, tag in enumerate(tags):
            if pattern.fullmatch("".join(t + "," for t in tags[:i] + tags[i + 1 :])):
                if tags.count(tag) > 1:
                    return ValidationError(
                        f"Repeated {tag} in {name}",
                        code=duplicate_code(tag),
                        path=(tag,),
                    )
                removable.append(tag)
        if len(removable) == 2:
            return ValidationError(
                f"Use only one of {removable[0]} or {removable[1]} in {name}",
                code=ErrorCode.CONFLICTING_FIELDS,
            )
        missing = []
        for tag, position in order.items():
            if tag in tags:
                continue
            i = next((i for i, t in enumerate(tags) if order[t] > position), len(tags))
            if pattern.fullmatch("".join(t + "," for t in tags[:i] + [tag] + tags[i:])):
                missing.append(tag)
        if missing:
            return ValidationError(
                f"Missing required {' or '.join(missing)} in {name}",
                code=missing_code(missing[0])
                if len(missing) == 1
                else ErrorCode.MISSING_REQUIRED_FIELD,
                path=tuple(missing) if len(missing) == 1 else (),
            )
    return ValidationError(
        f"Check required fields and mutually exclusive choices for OFX {version} in {name}",
        code=ErrorCode.INVALID_STRUCTURE,
    )


def validate(
    root: Element,
    version: str,
    *,
    writing: bool = False,
    extensions: set[Element] | None = None,
    extension_failures: dict[Element, ValidationError] | None = None,
) -> list[tuple[Element, list[Element]]]:
    """Check a tree and return legacy import filters without modifying the input."""
    filters: list[tuple[Element, list[Element]]] = []
    failures: dict[Element, ValidationError] = {}
    if root.tag != "OFX" and not (root.tag == XML_ROOT and version.startswith("2")):
        raise ValidationError("Expected OFX root", code=ErrorCode.INVALID_ROOT)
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
            raise ValidationError(
                "Unexpected OFX attributes", code=ErrorCode.INVALID_STRUCTURE
            )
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
                if len(node):
                    reason = "Expected a value without child elements"
                elif spaced_offset:
                    reason = "Remove whitespace before the time zone offset"
                else:
                    reason = _field_problem(constraint, value)
                raise ValidationError(
                    f"Invalid {name}. {reason}",
                    code=ErrorCode.INVALID_STRUCTURE
                    if len(node)
                    else _field_code(name, constraint, value),
                )
            return
        pattern, allowed = _children(name, version)
        if value or any((child.tail or "").strip() for child in node):
            raise ValidationError(
                f"Mixed text in {name}", code=ErrorCode.INVALID_STRUCTURE
            )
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
                    "Duplicate FITID within account", code=ErrorCode.DUPLICATE_FITID
                )
            seen.add(fitid)

    try:
        visit(root, set())
    except ValidationError as error:
        failures[root] = error
    if extension_failures:
        failures.update(extension_failures)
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
