from .._codec.tags import POSITIONS
from ..diagnostics import Diagnostic
from ..enums import Action, ErrorCode, Severity
from ..models import AccountIdentity, Report


def diagnose(report: Report, diagnostics: list[Diagnostic]) -> None:
    accounts: dict[AccountIdentity, set[str]] = {}
    discarded: dict[int, set[int]] = {}
    for item in diagnostics:
        if (
            item.action == Action.DISCARDED
            and item.path[0].lower() not in POSITIONS
            and item.path[0] != "STMTTRNP"
            and item.entry_index is not None
            and item.account_index is not None
        ):
            discarded.setdefault(item.account_index, set()).add(item.entry_index)
    for i, account in enumerate(report.accounts):
        statement = account.statement
        if statement is None:
            continue
        key = account.identity
        seen = accounts.setdefault(key, set()) if account.account_id else set()
        rejected = discarded.get(i, set())
        index = 0
        for entry in statement.transactions:
            while index in rejected:
                index += 1
            if entry.fitid:
                if entry.fitid in seen:
                    diagnostics.append(
                        Diagnostic(
                            code=ErrorCode.DUPLICATE_FITID,
                            severity=Severity.ERROR,
                            tag="FITID",
                            path=("FITID",),
                            account_index=i,
                            entry_index=index,
                        )
                    )
                seen.add(entry.fitid)
            index += 1
