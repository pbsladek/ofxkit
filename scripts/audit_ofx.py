"""Compare the packaged statement rules with verified local FDX archives."""

import re
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET
from zipfile import ZipFile

if TYPE_CHECKING or __package__:
    from .ofx_references import unpack, verify
else:
    from ofx_references import unpack, verify

from ofxkit._validation.rules import _NAME, _select, _tables

_WRAPPERS = {
    "OFX",
    "BANKMSGSRSV1",
    "CREDITCARDMSGSRSV1",
    "INVSTMTMSGSRSV1",
    "SECLISTMSGSRSV1",
    "SIGNONMSGSRSV1",
    "SIGNUPMSGSRSV1",
}
_OCCURS = {
    ("1", "1"): "",
    ("0", "1"): "?",
    ("0", "unbounded"): "*",
    ("1", "unbounded"): "+",
}


def _simplify(rule: str) -> str:
    while True:
        previous = rule
        rule = re.sub(r"\(([^()|]+)\)(?![?*+{])", r"\1", rule)
        rule = re.sub(r"\(\(([^()]+)\)\)(?![?*+{])", r"(\1)", rule)
        if previous == rule:
            return rule


def _check(version: str, name: str, actual: str, section: str) -> None:
    expected = _select(_tables()[section][name], version)
    if actual != expected:
        raise SystemExit(
            f"{version} {name} differs from {section} rule, expected {expected!r}, found {actual!r}"
        )


def _scalar(node: ET.Element) -> str:
    enum = sorted({e.attrib["value"] for e in node.iter("enumeration")})
    if enum:
        return " ".join(enum)
    kind = node.attrib["name"]
    if kind == "DateTimeType":
        return "date"
    if kind == "EmptyType":
        return "empty"
    size = next(node.iter("maxLength")).attrib["value"]
    if kind in {
        "PositiveQuantityType",
        "PositiveAmountType",
        "UnitPriceType",
        "QuantityType",
        "AmountType",
        "RateType",
    }:
        if size != "32":
            raise SystemExit(f"Unexpected decimal limit in {kind}")
        return (
            "positive"
            if kind.startswith("Positive") or kind == "UnitPriceType"
            else "decimal"
        )
    return (
        "N"
        if next(node.iter("pattern"), None) is not None or kind == "LoanNumPaymentsType"
        else "A"
    ) + size


def _xml(directory: Path, version: str, grammar: dict[str, str]) -> int:
    types: dict[str, ET.Element] = {}
    for path in directory.glob("*.xsd"):
        if "Tax" in path.name or (
            "Protocol" in path.name
            and path.stem not in ("OFXClassic_Protocol", "OFX2_Protocol")
        ):
            continue
        root = ET.parse(path).getroot()
        for node in root.iter():
            node.tag = node.tag.split("}")[-1]
        for node in root:
            if node.tag in ("simpleType", "complexType"):
                types[node.attrib["name"]] = node
    pending = {"OFX": "OFX"}
    checked: set[str] = set()

    def sequence(parent: str, node: ET.Element) -> str:
        parts = []
        for item in node:
            if item.tag == "annotation":
                continue
            if item.tag == "extension":
                parts.append(
                    sequence(parent, types[item.attrib["base"].split(":")[-1]])
                )
            if item.tag == "element":
                name = item.attrib["name"]
                if parent in _WRAPPERS and name not in _NAME.findall(
                    _select(_tables()["children"][parent], version)
                ):
                    continue
                if name == "CONTACTPROFENC":
                    continue
                kind = item.attrib["type"].split(":")[-1]
                key = "SVCSTATUS2" if kind == "ServiceStatus2Enum" else name
                if key in pending and pending[key] != kind:
                    raise SystemExit(f"Conflicting definitions of {key}")
                pending[key] = kind
                expr = name
            else:
                expr = sequence(parent, item)
                if not expr:
                    continue
                if " " in expr or "|" in expr:
                    expr = "(" + expr + ")"
            lo, hi = item.get("minOccurs", "1"), item.get("maxOccurs", "1")
            parts.append(expr + _OCCURS.get((lo, hi), "{" + lo + "," + hi + "}"))
        return ("|" if node.tag == "choice" else " ").join(filter(None, parts))

    while remaining := pending.keys() - checked:
        for name in sorted(remaining):
            node = types[pending[name]]
            if node.tag == "simpleType":
                _check(version, name, _scalar(node), "values")
            else:
                grammar[name] = _simplify(sequence(name, node))
                _check(version, name, grammar[name], "children")
            checked.add(name)
    return len(checked)


def _legacy_value(version: str, name: str, code: str, types: dict[str, str]) -> None:
    rule = _select(_tables()["values"][name], version)
    if name == "SECLISTRS":
        _check(version, name, "empty", "values")
    elif name == "COUPONFREQ":
        _check(version, name, "ANNUAL MONTHLY OTHER QUARTERLY SEMIANNUAL", "values")
    elif version == "160":
        expected = types[code]
        if expected == "decimal" and name in {
            "CALLPRICE",
            "COMMISSION",
            "FEES",
            "LIMITPRICE",
            "LOAD",
            "MARKDOWN",
            "MARKUP",
            "STOPPRICE",
            "STRIKEPRICE",
            "TAXES",
            "UNITPRICE",
            "UNITSSTREET",
            "UNITSUSER",
            "WITHHOLDING",
        }:
            expected = "positive"
        _check(version, name, expected, "values")
    else:
        # The early DTDs use generic scalar entities. Their field lengths are in the prose.
        category = (
            "enum" if " " in rule else rule[0] if rule.startswith(("A", "N")) else rule
        )
        permitted = {
            "AMTTYPE": {"positive", "decimal"},
            "BOOLTYPE": {"enum"},
            "DTTMTYPE": {"date"},
            "IDTYPE": {"A", "enum"},
            "INTTYPE": {"N", "positive", "decimal"},
            "RATETYPE": {"decimal"},
            "SRVRIDTYPE": {"A"},
            "STRTYPE": {"A", "enum"},
            "UNITPRICETYPE": {"positive"},
            "UUIDTYPE": {"A"},
        }
        if category not in permitted[code] or (code == "BOOLTYPE" and rule != "N Y"):
            raise SystemExit(f"Unexpected {version} scalar rule for {name}")


def _dtd(directory: Path, version: str, grammar: dict[str, str]) -> int:
    raw = "\n".join(
        p.read_text(encoding="latin1")
        for p in directory.iterdir()
        if p.suffix.lower() == ".dtd"
    )
    text = re.sub(r"<!--.*?-->", "", raw, flags=re.DOTALL)
    macros = dict(re.findall(r'<!ENTITY\s+%\s+(\w+)\s+"([^"]*)"', text))
    definitions = {}
    for tags, end, body in re.findall(
        r"<!ELEMENT\s+(\([^)]+\)|[\w.]+)\s+-\s+([-Oo])\s+([^>]+)>", text
    ):
        for tag in _NAME.findall(tags):
            definitions[tag] = (end, body.strip())
    types = {}
    for code, kind, values in re.findall(
        r"<!--#ENTITY\s+%\s+(\w+)\s+#(\w+)\((.*?)\)\s*-->", raw, re.DOTALL
    ):
        if kind == "Enum":
            types[code] = " ".join(sorted(set(re.findall(r'"([^"]+)"', values))))
        else:
            types[code] = {"N-32": "decimal", "DATE": "date", "BOOL": "N Y"}.get(
                values, values.replace("A-", "A").replace("I-", "N")
            )
    pending = {"OFX"}
    checked: set[str] = set()
    while pending:
        name = pending.pop()
        checked.add(name)
        if name in _WRAPPERS:
            rule = _select(_tables()["children"][name], version)
            if name not in definitions:
                raise SystemExit(f"Missing {name} in {version}")
        else:
            end, body = definitions[name]
            if end != "-" or name == "SECLISTRS":
                code = body.strip("()% ;")
                _legacy_value(version, name, code, types)
                continue
            for _ in range(5):
                body = re.sub(r"%(\w+);?", lambda m: macros[m[1]], body)
            rule = _simplify(re.sub(r"\s+", "", body).replace(",", " "))
            _check(version, name, rule, "children")
        grammar[name] = rule
        pending.update(set(_NAME.findall(rule)) - checked)
    return len(checked)


def audit(directory: Path, version: str) -> dict[str, str]:
    grammar: dict[str, str] = {}
    count = (_dtd if version.startswith("1") else _xml)(directory, version, grammar)
    print(f"OFX {version} checked {count} reachable definitions")
    return grammar


def references() -> Iterator[tuple[str, Path]]:
    with TemporaryDirectory() as tmp:
        for path in verify():
            if path.suffix != ".zip":
                continue
            directory = Path(tmp) / path.parent.name
            directory.mkdir()
            with ZipFile(path) as archive:
                unpack(archive, directory)
            version = directory.name.replace(".", "").ljust(3, "0")
            yield version, directory


def main() -> None:
    for version, directory in references():
        audit(directory, version)


if __name__ == "__main__":
    main()
