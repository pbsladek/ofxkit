import re
from io import StringIO

from .._validation.rules import is_leaf
from ..diagnostics import Diagnostic
from ..enums import Action
from ..exceptions import ResourceLimitError, StructureError

_TOKEN = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|<!|<\?|"
    r"<(/?)([\w.:-]++)([^<>]*+)>",
    re.DOTALL,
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
                raise StructureError("Misplaced XML declaration")
            if header == "100" and token[0].startswith("<?"):
                raise StructureError("Unexpected processing instruction in SGML")
            if header and token[0].startswith("<?OFX") and token[0][5:6].isspace():
                if declared or count:
                    raise StructureError("Duplicate or misplaced OFX declaration")
                declared = True
            if token[0] in ("<!", "<?"):
                raise StructureError("Unsupported or unterminated OFX declaration")
            continue
        name = token[2].upper()
        if header and token[2] != name and not token[2].endswith(":OFX"):
            raise StructureError("Expected uppercase OFX tags")
        if token[1]:
            closing.add(name)
            if stack is not None and (not stack or stack.pop() != name):
                stack = None
        else:
            count += 1
            if count > max_elements:
                raise ResourceLimitError("Too many OFX elements")
            if stack is not None:
                if len(stack) >= max_depth:
                    if header == "200":
                        raise ResourceLimitError("OFX nesting depth limit exceeded")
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
        raise StructureError("Unbalanced OFX XML tags")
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
            raise ResourceLimitError("OFX nesting depth limit exceeded")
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
        diagnostics.append(Diagnostic(action=Action.REPAIRED, code="REPAIRED_END_TAG"))

    return normalized
