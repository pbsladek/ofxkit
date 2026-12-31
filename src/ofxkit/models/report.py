from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Final

from .._preservation import ReportState
from ..diagnostics import Diagnostic
from ..enums import AccountKind, Severity
from .account import Account, BankAccount, CreditCardAccount, InvestmentAccount
from .banking import BankTransaction, PendingTransaction
from .common import Institution, SignOn, UnmatchedResponse
from .headers import Headers, SourceInfo
from .investment import InvestmentTransaction, Position, Security, SecurityId
from .qfx import QfxExtension, QfxMetadata


@dataclass(slots=True, kw_only=True, repr=False)
class Report(ReportState[QfxExtension]):
    headers: Headers = field(default_factory=Headers)
    accounts: list[Account] = field(default_factory=list)
    institution: Institution | None = None
    signon: SignOn | None = None
    unmatched_responses: list[UnmatchedResponse] = field(default_factory=list)
    securities: list[Security] = field(default_factory=list)
    source: Final[SourceInfo] = field(default_factory=SourceInfo, compare=False)

    def __setattr__(self, name: str, value: object) -> None:
        if name == "source" and hasattr(self, "source"):
            raise AttributeError("Import history is read-only")
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if name == "source":
            raise AttributeError("Import history is read-only")
        object.__delattr__(self, name)

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        return self.source.diagnostics

    @property
    def bank_accounts(self) -> list[BankAccount]:
        return [a for a in self.accounts if isinstance(a, BankAccount)]

    @property
    def credit_card_accounts(self) -> list[CreditCardAccount]:
        return [a for a in self.accounts if isinstance(a, CreditCardAccount)]

    @property
    def investment_accounts(self) -> list[InvestmentAccount]:
        return [a for a in self.accounts if isinstance(a, InvestmentAccount)]

    def find_accounts(
        self, *, account_id: str | None = None, kind: AccountKind | None = None
    ) -> list[Account]:
        return [
            a
            for a in self.accounts
            if (account_id is None or a.account_id == account_id)
            and (kind is None or a.kind == kind)
        ]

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
        """Return all exact matches in source order."""
        return [security for security in self.securities if security.id == identifier]

    @property
    def has_errors(self) -> bool:
        return any(d.severity == Severity.ERROR for d in self.diagnostics)

    @property
    def has_warnings(self) -> bool:
        return any(d.severity == Severity.WARNING for d in self.diagnostics)

    @property
    def discarded_count(self) -> int:
        return self.source.discarded_count

    @property
    def is_complete(self) -> bool:
        """Whether import retained every entry, independent of validation errors."""
        return self.discarded_count == 0

    def iter_transactions(self) -> Iterator[tuple[Account, BankTransaction]]:
        """Yield posted bank and card transactions, including brokerage cash."""
        for account in self.accounts:
            if account.statement is not None:
                for entry in account.statement.transactions:
                    if isinstance(entry, BankTransaction):
                        yield account, entry

    def iter_pending_transactions(
        self,
    ) -> Iterator[tuple[BankAccount | CreditCardAccount, PendingTransaction]]:
        for account in self.accounts:
            if (
                isinstance(account, (BankAccount, CreditCardAccount))
                and account.statement
            ):
                for entry in account.statement.pending_transactions:
                    yield account, entry

    def iter_investment_transactions(
        self,
    ) -> Iterator[tuple[InvestmentAccount, InvestmentTransaction]]:
        for account in self.accounts:
            if isinstance(account, InvestmentAccount) and account.statement:
                for trade in account.statement.transactions:
                    if isinstance(trade, InvestmentTransaction):
                        yield account, trade

    def iter_positions(self) -> Iterator[tuple[InvestmentAccount, Position]]:
        for account in self.accounts:
            if isinstance(account, InvestmentAccount) and account.statement:
                for position in account.statement.positions:
                    yield account, position
