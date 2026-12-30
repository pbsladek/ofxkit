from dataclasses import dataclass, field

from .common import AccountRef, Institution, Response, Signon, UnmatchedResponse
from .investment import Security, SecurityId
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
    headers: dict[str, str | None] = field(default_factory=dict)
    accounts: list[Account] = field(default_factory=list)
    institution: Institution | None = None
    signon: Signon | None = None
    unmatched_responses: list[UnmatchedResponse] = field(default_factory=list)
    securities: list[Security] = field(default_factory=list)

    @property
    def first_account(self) -> Account | None:
        return self.accounts[0] if self.accounts else None

    def find_securities(self, identifier: SecurityId) -> list[Security]:
        """Return all matching entries in source order, including duplicate IDs."""
        return [security for security in self.securities if security.id == identifier]
