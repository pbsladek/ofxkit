import re
from io import StringIO

from .._validation.rules import is_leaf, known_tag
from ..diagnostics import Diagnostic
from ..enums import Action, ErrorCode
from ..exceptions import ResourceLimitError, StructureError

_TOKEN = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|<!|<\?|"
    r"<(/?)([\w.:-]++)([^<>]*+)>",
    re.DOTALL,
)


def markup_error(
    message: str, text: str, offset: int, code: ErrorCode = ErrorCode.MALFORMED_MARKUP
) -> StructureError:
    prefix = text[:offset].replace("\r\n", "\n").replace("\r", "\n")
    return StructureError(
        message,
        code=code,
        line=prefix.count("\n") + 1,
        column=len(prefix) - prefix.rfind("\n"),
    )


def _closing_tags(
    text: str, header: str | None, max_depth: int, max_elements: int
) -> set[str] | None:
    """Validate tokens and return the closing tags only if SGML repair is needed."""
    stack: list[str] | None = []
    closing: set[str] = set()
    count = 0
    declared = False
    for token in _TOKEN.finditer(text):
        if not token[2]:
            if (
                token.start()
                and token[0][:5].lower() == "<?xml"
                and token[0][5:6].isspace()
            ):
                raise markup_error("Misplaced XML declaration", text, token.start())
            if header == "100" and token[0].startswith("<?"):
                raise markup_error(
                    "Unexpected processing instruction in SGML", text, token.start()
                )
            if header and token[0].startswith("<?OFX") and token[0][5:6].isspace():
                if declared or count:
                    raise markup_error(
                        "Duplicate or misplaced OFX declaration",
                        text,
                        token.start(),
                        ErrorCode.DUPLICATE_HEADER,
                    )
                declared = True
            if token[0] in ("<!", "<?"):
                raise markup_error(
                    "Unsupported or unterminated OFX declaration",
                    text,
                    token.start(),
                    ErrorCode.FORBIDDEN_DECLARATION,
                )
            continue
        name = token[2].upper()
        if header and token[2] != name and not token[2].endswith(":OFX"):
            raise markup_error("Expected uppercase OFX tags", text, token.start())
        if token[1]:
            closing.add(name)
            if stack is not None:
                expected = stack.pop() if stack else None
                if expected != name:
                    if header == "200":
                        hint = "Check the preceding open element"
                        if expected is None:
                            hint = "Unexpected closing tag"
                        elif known_tag(expected):
                            hint = f"Expected </{expected}>"
                        raise markup_error(
                            f"Unbalanced OFX XML tags. {hint}",
                            text,
                            token.start(),
                            ErrorCode.UNBALANCED_TAGS,
                        )
                    stack = None
        else:
            count += 1
            if count > max_elements:
                raise ResourceLimitError("Too many OFX elements", resource="elements")
            if stack is not None:
                if len(stack) >= max_depth:
                    if header == "200":
                        raise ResourceLimitError(
                            "OFX nesting depth limit exceeded", resource="depth"
                        )
                    # SGML leaves can look nested until their closing tags are inferred.
                    stack = None
                elif not token[3].endswith("/"):
                    stack.append(name)
    return None if stack == [] else closing


def normalize(
    text: str,
    header: str | None,
    strict: bool,
    diagnostics: list[Diagnostic],
    max_depth: int,
    max_elements: int,
) -> str:
    closing = _closing_tags(text, header if strict else None, max_depth, max_elements)
    if closing is None:
        return text
    if strict and header == "200":
        raise markup_error(
            "Unbalanced OFX XML tags. Missing closing tag at end of document",
            text,
            len(text),
            ErrorCode.UNBALANCED_TAGS,
        )
    stack: list[str] = []
    result = StringIO()
    start = 0
    pending = None
    for match in _TOKEN.finditer(text):
        end_tag, name, suffix = match.groups()
        if not name:
            continue
        key = name.upper()
        self_closing = suffix.endswith("/")
        leaf = is_leaf(key) or key in ("INTU.BID", "INTU.USERID")
        if pending and end_tag and name == pending:
            pending = None
        if end_tag:
            if stack and stack[-1] == key:
                stack.pop()
        elif len(stack) >= max_depth:
            raise ResourceLimitError(
                "OFX nesting depth limit exceeded", resource="depth"
            )
        elif not self_closing and not leaf and (key in closing or suffix.strip()):
            stack.append(key)
        if suffix.strip() not in ("", "/"):
            continue
        if pending:
            result.write(text[start : match.start()])
            result.write(f"</{pending}>")
            start = match.start()
            pending = None
        if not end_tag and not self_closing and (leaf or key not in closing):
            pending = name
    result.write(text[start:])
    normalized = result.getvalue()
    if (
        not strict
        and normalized != text
        and (header == "200" or text.startswith("<?xml"))
    ):
        diagnostics.append(
            Diagnostic(action=Action.REPAIRED, code=ErrorCode.REPAIRED_END_TAG)
        )

    return normalized
