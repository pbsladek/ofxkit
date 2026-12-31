"""Report strict statement coverage, optionally checking verified FDX definitions."""

import argparse
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

from ofxkit import Editor, FileFormat, OfxVersion, dumps, loads, validate_data
from ofxkit._validation.rules import _NAME, _select, _tables
from tests.statement_cases import SIGNON_PRIVATE, envelope, statement, wire_tree

from .audit_ofx import audit, references


def reachable(version: OfxVersion) -> set[str]:
    children = _tables()["children"]
    pending = {"OFX"}
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        seen.add(name)
        if name in children:
            pending.update(set(_NAME.findall(_select(children[name], version))) - seen)
    return seen


def check_xml(wire: str, schema: Path, *, valid: bool) -> None:
    root = ET.fromstring(wire)
    for parent in root.iter():
        for child in list(parent):
            if child.tag.startswith("INTU."):
                parent.remove(child)
    result = subprocess.run(
        ["xmllint", "--nonet", "--noout", "--schema", str(schema), "-"],
        input=ET.tostring(root),
        check=False,
        capture_output=True,
        timeout=15,
    )
    if result.returncode != (0 if valid else 3):
        raise SystemExit(result.stderr.decode(errors="replace"))


def check(version: OfxVersion, directory: Path | None = None) -> None:
    grammar = audit(directory, version) if directory else None
    schema = None
    if directory and version.is_xml:
        schema = directory / (
            "OFXClassic_Protocol.xsd" if version == "203" else "OFX2_Protocol.xsd"
        )
    expected = reachable(version)
    for fmt in FileFormat:
        imported: set[str] = set()
        exported: set[str] = set()
        for variant in range(3):
            root = statement(version, fmt, variant, grammar=grammar)
            src = envelope(root, version)
            report = loads(src, format=fmt)
            model = dumps(report)
            editor = Editor.loads(src, format=fmt).dumps()
            if (
                loads(model, format=fmt) != report
                or loads(editor, format=fmt) != report
            ):
                raise SystemExit(
                    f"Round trip changed {version} {fmt} variant {variant}"
                )
            edited = wire_tree(editor, version)
            written = wire_tree(model, version)
            imported.update(
                {n.tag for n in root.iter()} & {n.tag for n in edited.iter()}
            )
            exported.update(n.tag for n in written.iter())
            if schema:
                check_xml(model, schema, valid=True)
                check_xml(editor, schema, valid=True)
            balance = written.find(".//AVAILBAL")
            if balance is None:
                raise SystemExit("Missing available balance")
            balance.remove(balance[0])
            invalid = envelope(written, version)
            if validate_data(invalid, format=fmt).valid:
                raise SystemExit("Accepted incomplete balance")
            if schema:
                written.tag = ET.fromstring(model).tag
                check_xml(ET.tostring(written, encoding="unicode"), schema, valid=False)
        missing = expected - imported
        lost = expected - SIGNON_PRIVATE - exported
        if exported & SIGNON_PRIVATE:
            raise SystemExit("Model exported private sign-on data")
        if missing or lost:
            raise SystemExit(
                f"{version} {fmt} missing {sorted(missing)}, lost {sorted(lost)}"
            )
        print(
            f"| {version} | {fmt} | {len(imported & expected)}/{len(expected)} | {len(exported & expected)}/{len(expected - SIGNON_PRIVATE)} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--references",
        action="store_true",
        help="Require the verified local archives and xmllint",
    )
    args = parser.parse_args()
    if args.references:
        checked = set()
        for key, directory in references():
            version = OfxVersion(key)
            check(version, directory)
            checked.add(version)
        if checked != set(OfxVersion):
            raise SystemExit("Missing version in offline audit")
        return
    print("### Strict statement element coverage\n")
    print("| Version | Format | Import and editor | Model export |")
    print("| --- | --- | ---: | ---: |")
    for version in OfxVersion:
        check(version)
    print(
        "\nGenerated cases count distinct supported OFX tags. Model export omits private sign-on fields."
    )


if __name__ == "__main__":
    main()
