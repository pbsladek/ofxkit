from dataclasses import dataclass

from ..diagnostics import Diagnostic
from ..enums import Action, FileFormat, OfxVersion


class Headers(dict[str, str | None]):
    """Editable document headers, including unrecognized legacy fields."""

    @classmethod
    def for_version(cls, version: OfxVersion) -> Headers:
        if version.is_xml:
            return cls(
                OFXHEADER="200",
                VERSION=version.value,
                SECURITY=None,
                OLDFILEUID=None,
                NEWFILEUID=None,
            )
        return cls(
            OFXHEADER="100",
            DATA="OFXSGML",
            VERSION=version.value,
            SECURITY=None,
            ENCODING="UTF-8",
            CHARSET=None,
            COMPRESSION=None,
            OLDFILEUID=None,
            NEWFILEUID=None,
        )

    @property
    def version(self) -> OfxVersion | None:
        value = self.get("VERSION")
        if value is None or value not in OfxVersion:
            return None
        return OfxVersion(value)

    @property
    def encoding(self) -> str | None:
        return "UTF-8" if self.is_xml else self.get("ENCODING")

    @property
    def charset(self) -> str | None:
        return self.get("CHARSET")

    @property
    def is_xml(self) -> bool:
        version = self.version
        return version.is_xml if version else self.get("OFXHEADER") == "200"

    @property
    def is_sgml(self) -> bool:
        return not self.is_xml


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceInfo:
    """Import history independent of subsequent edits."""

    format: FileFormat = FileFormat.OFX
    version: OfxVersion | None = None
    encoding: str | None = None
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def discarded_count(self) -> int:
        return sum(d.action == Action.DISCARDED for d in self.diagnostics)

    @property
    def is_complete(self) -> bool:
        return self.discarded_count == 0
