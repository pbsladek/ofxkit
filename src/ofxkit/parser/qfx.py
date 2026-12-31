"""Intuit extension handling for statement files."""

import re
from xml.etree.ElementTree import Element

from ..exceptions import ParseError
from ..models import Issue, QfxExtension
from .investment import POSITIONS, SECURITIES, TRADES
from .standard import validate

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
    matches = parent.findall(name)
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


def validate_qfx(
    root: Element, version: str, *, qfx: bool, writing: bool, diagnostics: list[Issue]
) -> None:
    """Validate the OFX structure without letting extensions satisfy required fields."""
    detached: list[tuple[Element, list[Element]]] = []

    def separate(parent: Element) -> None:
        if any(child.tag.startswith("INTU.") for child in parent):
            original = list(parent)
            standard = []
            for child in original:
                if child.tag in _IDS and parent.tag == "SONRS":
                    _check_extension(child)
                    identifier(parent, child.tag)
                elif (qfx or not writing) and _VENDOR_NAME.fullmatch(child.tag):
                    if parent.tag not in _CONTAINERS or child.tag in _IDS:
                        raise ParseError("Misplaced QFX extension")
                    _check_extension(child)
                else:
                    standard.append(child)
            detached.append((parent, original))
            parent[:] = standard
        for child in parent:
            if len(child):
                separate(child)

    signon = root.find("SIGNONMSGSRSV1/SONRS")
    if qfx and (signon is None or identifier(signon, "INTU.BID") is None):
        if writing:
            raise ParseError("QFX export requires INTU.BID")
        diagnostics.append(Issue(code="MISSING_INSTITUTION_ID"))
    separate(root)
    validate(root, version, writing=writing or qfx)
    for parent, original in detached:
        if not qfx and not writing:
            retained = set(parent)
            original = [
                n for n in original if n in retained or _VENDOR_NAME.fullmatch(n.tag)
            ]
        parent[:] = original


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
    root: Element, diagnostics: list[Issue]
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
        diagnostics.append(Issue(code="UNKNOWN_VENDOR_EXTENSION"))
    return tuple(extensions), detached
