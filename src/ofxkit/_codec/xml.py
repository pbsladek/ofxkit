import re
from html import escape
from html.entities import html5
from io import StringIO
from xml.etree import ElementTree as ET

from ..diagnostics import Diagnostic
from ..enums import Action, ErrorCode
from ..exceptions import ResourceLimitError

_ENTITY = re.compile(
    r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|&(?!#)([A-Za-z][A-Za-z0-9]{0,31};)?",
    re.DOTALL,
)


def repair_entities(body: str, limit: int) -> str:
    result = StringIO()
    start = 0
    for match in _ENTITY.finditer(body):
        if match[0][0] != "&":
            continue
        result.write(body[start : match.start()])
        name = match[1] or ""
        result.write(escape(html5.get(name, match[0]), quote=False))
        start = match.end()
        if result.tell() + len(body) - start > limit:
            raise ResourceLimitError(
                "OFX recovery size limit exceeded", resource="recovery_size"
            )
    result.write(body[start:])
    return result.getvalue()


def compatible_xml(body: str, diagnostics: list[Diagnostic], limit: int) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        if "&" not in body:
            raise
    root = ET.fromstring(repair_entities(body, limit))
    diagnostics.append(
        Diagnostic(action=Action.REPAIRED, code=ErrorCode.RECOVERED_MARKUP)
    )
    return root
