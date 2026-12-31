"""Intuit extension handling for statement files."""

import re
from xml.etree.ElementTree import Element

from ._codec.tags import POSITIONS, SECURITIES, TRADES
from ._validation.rules import validate
from .diagnostics import Diagnostic
from .exceptions import ParseError
from .models import QfxExtension

_CREDENTIALS = {"USERPASS", "USERKEY", "TSKEYEXPIRE", "SESSCOOKIE", "ACCESSKEY"}
_IDS = {"INTU.BID", "INTU.USERID"}
_CONTAINERS = {
    *(name.upper() for name in TRADES | POSITIONS | SECURITIES),
    "SONRS",
    "FI",
    "STATUS",
    "STMTTRNRS",
    "CCSTMTTRNRS",
    "INVSTMTTRNRS",
    "STMTRS",
    "CCSTMTRS",
    "INVSTMTRS",
    "BANKACCTFROM",
    "CCACCTFROM",
    "INVACCTFROM",
    "BANKACCTTO",
    "CCACCTTO",
    "STMTTRN",
    "STMTTRNP",
    "PAYEE",
    "PAYEE2",
    "INVTRAN",
    "INVBUY",
    "INVSELL",
    "INVBANKTRAN",
    "INVPOS",
    "INVBAL",
    "BAL",
    "SECINFO",
    "LEDGERBAL",
    "AVAILBAL",
}
_VENDOR_NAME = re.compile(r"INTU\.[A-Z0-9_.-]+")
_NAME = re.compile(r"[A-Z_][A-Z0-9_.-]*")


def identifier(parent: Element, name: str) -> str | None:
    key = name.upper()
    matches = [item for item in parent if item.tag.upper() == key]
    if not matches:
        return None
    if (
        len(matches) != 1
        or len(matches[0])
        or not (value := (matches[0].text or "").strip())
    ):
        raise ParseError(f"Invalid or duplicate {name.upper()}")
    return value


def _check_credentials(node: Element) -> None:
    if any(item.tag.upper() in _CREDENTIALS for item in node.iter()):
        raise ParseError("Unexpected credential in QFX extension")


def _check_extension(node: Element) -> None:
    _check_credentials(node)
    for item in node.iter():
        if (
            item.attrib
            or not _NAME.fullmatch(item.tag)
            or (item.tail or "").strip()
            or (len(item) and (item.text or "").strip())
        ):
            raise ParseError("Invalid QFX extension structure")


def check_institution(
    root: Element, diagnostics: list[Diagnostic] | None = None
) -> None:
    signon = root.find("SIGNONMSGSRSV1/SONRS")
    if signon is not None and identifier(signon, "INTU.BID") is not None:
        return
    if diagnostics is None:
        raise ParseError("QFX export requires INTU.BID", code="MISSING_INSTITUTION_ID")
    diagnostics.append(Diagnostic(code="MISSING_INSTITUTION_ID"))


def check_editor_qfx(
    root: Element, diagnostics: list[Diagnostic] | None = None
) -> None:
    signons = [
        node
        for group in root
        if group.tag.upper() == "SIGNONMSGSRSV1"
        for node in group
        if node.tag.upper() == "SONRS"
    ]
    if len(signons) > 1:
        raise ParseError("Ambiguous sign-on response")
    if signons:
        signon = signons[0]
        identifier(signon, "INTU.USERID")
        institutions = [item for item in signon if item.tag.upper() == "FI"]
        if len(institutions) > 1:
            raise ParseError("Ambiguous financial institution")
        if institutions:
            identifier(institutions[0], "FID")
    for node in root.iter():
        if node.tag.upper().startswith("INTU."):
            _check_credentials(node)
    check_institution(root, diagnostics)


def validate_qfx(
    root: Element,
    version: str,
    *,
    qfx: bool,
    writing: bool,
    diagnostics: list[Diagnostic],
) -> list[tuple[Element, list[Element]]]:
    """Validate extension subtrees separately, leaving the supplied document intact."""
    extensions: set[Element] = set()

    def separate(parent: Element) -> None:
        for child in parent:
            if child.tag in _IDS and parent.tag == "SONRS":
                _check_extension(child)
                identifier(parent, child.tag)
                extensions.add(child)
            elif (qfx or not writing) and _VENDOR_NAME.fullmatch(child.tag):
                if parent.tag not in _CONTAINERS or child.tag in _IDS:
                    raise ParseError("Misplaced QFX extension")
                _check_extension(child)
                extensions.add(child)
            elif len(child):
                separate(child)

    if qfx:
        check_institution(root, None if writing else diagnostics)
    separate(root)
    return validate(root, version, writing=writing or qfx, extensions=extensions)


def _describe(node: Element, path: tuple[str, ...], index: int) -> QfxExtension:
    name = node.tag.upper()
    return QfxExtension(
        name=name,
        path=path,
        index=index,
        value=(node.text or "").strip() or None,
        children=tuple(
            _describe(item, (*path, name), i) for i, item in enumerate(node)
        ),
    )


def isolate(
    root: Element, diagnostics: list[Diagnostic]
) -> tuple[tuple[QfxExtension, ...], list[tuple[Element, list[Element]]]]:
    """Hide nested vendor fields from OFX searches while binding the model."""
    extensions = []
    detached = []

    def visit(parent: Element, path: tuple[str, ...]) -> None:
        for index, node in enumerate(parent):
            if node.tag.startswith("intu."):
                if parent.tag == "sonrs" and node.tag.upper() in _IDS:
                    continue
                _check_credentials(node)
                extensions.append(_describe(node, path, index))
                detached.append((node, list(node)))
                del node[:]
            elif len(node):
                visit(node, (*path, node.tag.upper()))

    visit(root, ("OFX",))
    if extensions:
        diagnostics.append(Diagnostic(code="UNKNOWN_VENDOR_EXTENSION"))
    return tuple(extensions), detached
