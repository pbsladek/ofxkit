from dataclasses import dataclass, field
from xml.etree.ElementTree import Element

from .common import AccountRef, Institution, Response, Signon, UnmatchedResponse
from .investment import Security, SecurityId
from .profile import Issue, QfxExtension, QfxMetadata
from .statement import InvestmentStatement, Statement


@dataclass(slots=True, kw_only=True, repr=False)
class Account(AccountRef):
    statement: Statement | InvestmentStatement | None = None
    response: Response = field(default_factory=Response)
    broker_id: str | None = None
    description: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True, kw_only=True, repr=False)
class Report:
    _source: Element | None = field(default=None, compare=False, repr=False)
    headers: dict[str, str | None] = field(default_factory=dict)
    accounts: list[Account] = field(default_factory=list)
    institution: Institution | None = None
    signon: Signon | None = None
    unmatched_responses: list[UnmatchedResponse] = field(default_factory=list)
    securities: list[Security] = field(default_factory=list)
    diagnostics: list[Issue] = field(default_factory=list, compare=False)
    _extensions: tuple[QfxExtension, ...] = field(default=(), compare=False, repr=False)

    @property
    def qfx(self) -> QfxMetadata:
        """Current sign-on identifiers and a snapshot of imported extensions."""
        return QfxMetadata(
            institution_id=self.signon.intuit_id if self.signon else None,
            user_id=self.signon.intuit_user_id if self.signon else None,
            extensions=self._extensions,
        )

    @property
    def first_account(self) -> Account | None:
        return self.accounts[0] if self.accounts else None

    def find_securities(self, identifier: SecurityId) -> list[Security]:
        """Return all matching entries in source order, including duplicate IDs."""
        return [security for security in self.securities if security.id == identifier]
