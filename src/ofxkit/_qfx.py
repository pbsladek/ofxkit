"""Intuit extension handling for statement files."""

import re
from xml.etree.ElementTree import Element

from ._codec.tags import POSITIONS, SECURITIES, TRADES
from ._validation.rules import validate
from .diagnostics import Diagnostic
from .enums import ErrorCode
from .exceptions import ParseError, ValidationError
from .models import QfxExtension

_CREDENTIALS = {"USERPASS", "USERKEY", "TSKEYEXPIRE", "SESSCOOKIE", "ACCESSKEY"}
_IDS = {"INTU.BID", "INTU.USERID"}
MISSING_INSTITUTION = Diagnostic(
    code=ErrorCode.MISSING_INSTITUTION_ID,
    tag="INTU.BID",
    path=("OFX", "SIGNONMSGSRSV1", "SONRS", "INTU.BID"),
)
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
        raise ValidationError(
            f"Invalid or duplicate {key}. Expected one nonempty value",
            code=ErrorCode.DUPLICATE_IDENTIFIER
            if len(matches) > 1
            else ErrorCode.INVALID_IDENTIFIER,
            path=(key,),
        )
    return value


def _check_credentials(node: Element) -> None:
    if any(item.tag.upper() in _CREDENTIALS for item in node.iter()):
        raise ParseError(
            "Unexpected credential in QFX extension",
            code=ErrorCode.FORBIDDEN_CREDENTIAL,
        )


def _check_extension(node: Element) -> None:
    for item in node.iter():
        if (
            item.attrib
            or not _NAME.fullmatch(item.tag.upper())
            or (item.tail or "").strip()
            or (len(item) and (item.text or "").strip())
        ):
            raise ValidationError(
                "Invalid QFX extension structure", code=ErrorCode.INVALID_EXTENSION
            )


def check_institution(
    root: Element, diagnostics: list[Diagnostic] | None = None
) -> None:
    signon = root.find("SIGNONMSGSRSV1/SONRS")
    if signon is not None and identifier(signon, "INTU.BID") is not None:
        return
    if diagnostics is None:
        raise ParseError(
            "QFX export requires INTU.BID",
            code=MISSING_INSTITUTION.code,
            path=MISSING_INSTITUTION.path,
        )
    diagnostics.append(MISSING_INSTITUTION)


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
        raise ParseError(
            "Ambiguous sign-on response", code=ErrorCode.AMBIGUOUS_STATEMENT
        )
    if signons:
        signon = signons[0]
        identifier(signon, "INTU.USERID")
        institutions = [item for item in signon if item.tag.upper() == "FI"]
        if len(institutions) > 1:
            raise ParseError(
                "Ambiguous financial institution", code=ErrorCode.AMBIGUOUS_ACCOUNT
            )
        if institutions:
            identifier(institutions[0], "FID")
    check_institution(root, diagnostics)


def check_compatible_extensions(root: Element, diagnostics: list[Diagnostic]) -> None:
    extra = misplaced = False

    def visit(parent: Element) -> None:
        nonlocal extra, misplaced
        for node in parent:
            tag = node.tag.upper()
            if tag.startswith("INTU."):
                _check_credentials(node)
                _check_extension(node)
                if parent.tag.upper() == "SONRS" and tag in _IDS:
                    continue
                extra = True
                if parent.tag.upper() not in _CONTAINERS or tag in _IDS:
                    misplaced = True
            elif len(node):
                visit(node)

    visit(root)
    if misplaced:
        diagnostics.append(
            Diagnostic(
                code=ErrorCode.MISPLACED_EXTENSION,
                message="Retained Intuit field outside its supported parent",
            )
        )
    if extra:
        diagnostics.append(Diagnostic(code=ErrorCode.UNKNOWN_VENDOR_EXTENSION))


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

    failures: dict[Element, ValidationError] = {}
    extra = False

    def separate(parent: Element) -> None:
        nonlocal extra
        seen: set[str] = set()
        for child in parent:
            identifier_field = child.tag in _IDS and parent.tag == "SONRS"
            if not identifier_field and not (
                (qfx or not writing) and _VENDOR_NAME.fullmatch(child.tag)
            ):
                if len(child):
                    separate(child)
                continue
            extensions.add(child)
            _check_credentials(child)
            if len(failures) >= 100:
                continue
            try:
                if identifier_field:
                    if child.tag in seen:
                        continue
                    seen.add(child.tag)
                    identifier(parent, child.tag)
                elif parent.tag not in _CONTAINERS or child.tag in _IDS:
                    raise ValidationError(
                        "Misplaced QFX extension", code=ErrorCode.MISPLACED_EXTENSION
                    )
                _check_extension(child)
                if not identifier_field:
                    extra = True
            except ValidationError as error:
                failures[child] = error

    separate(root)
    if qfx and root.find("SIGNONMSGSRSV1/SONRS/INTU.BID") is None:
        check_institution(root, None if writing else diagnostics)
    if extra and not writing:
        diagnostics.append(Diagnostic(code=ErrorCode.UNKNOWN_VENDOR_EXTENSION))
    return validate(
        root,
        version,
        writing=writing or qfx,
        extensions=extensions,
        extension_failures=failures,
    )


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
    if extensions and not any(
        d.code == ErrorCode.UNKNOWN_VENDOR_EXTENSION for d in diagnostics
    ):
        diagnostics.append(Diagnostic(code=ErrorCode.UNKNOWN_VENDOR_EXTENSION))
    return tuple(extensions), detached
