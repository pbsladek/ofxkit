from datetime import datetime
from decimal import Decimal
from html import escape
from itertools import groupby

from .models import (
    Account,
    AccountRef,
    AccountType,
    Institution,
    Report,
    Signon,
    Statement,
    Status,
    Transaction,
    UnmatchedResponse,
)


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def line(self, data: str, tabs: int = 0) -> None:
        self.lines.append("\t" * tabs + data)

    def _field(self, name: str, value: str | int | Decimal | None, tabs: int) -> None:
        if value is not None and value != "":
            self.line(f"<{name}>{escape(str(value), quote=False)}", tabs)

    def headers(self, report: Report) -> None:
        headers = report.headers or {
            "OFXHEADER": "100",
            "DATA": "OFXSGML",
            "VERSION": "102",
            "SECURITY": None,
            "ENCODING": "UTF-8",
            "CHARSET": None,
            "COMPRESSION": None,
            "OLDFILEUID": None,
            "NEWFILEUID": None,
        }
        for key, value in headers.items():
            self.line(f"{key}:{'NONE' if value is None else value}")
        self.line("")

    def status(self, status: Status, tabs: int) -> None:
        self.line("<STATUS>", tabs)
        self._field("CODE", status.code, tabs + 1)
        self._field("SEVERITY", status.severity, tabs + 1)
        self._field("MESSAGE", status.message, tabs + 1)
        self.line("</STATUS>", tabs)

    def institution(self, institution: Institution, tabs: int) -> None:
        self.line("<FI>", tabs)
        self._field("ORG", institution.organization, tabs + 1)
        self._field("FID", institution.id, tabs + 1)
        self.line("</FI>", tabs)

    def signon(
        self, signon: Signon, institution: Institution | None, tabs: int
    ) -> None:
        self.line("<SIGNONMSGSRSV1>", tabs)
        self.line("<SONRS>", tabs + 1)
        level = tabs + 2
        self.status(signon.status, level)
        self._field("DTSERVER", signon.server_time, level)
        self._field("LANGUAGE", signon.language, level)
        self._field("DTPROFUP", signon.profile_updated, level)
        if institution:
            self.institution(institution, level)
        self._field("INTU.BID", signon.intuit_id, level)
        self.line("</SONRS>", tabs + 1)
        self.line("</SIGNONMSGSRSV1>", tabs)

    def _date(self, name: str, date: datetime | None, tabs: int) -> None:
        if date:
            value = date.strftime("%Y%m%d%H%M%S.%f")
            self._field(name, value if date.microsecond % 1000 else value[:-3], tabs)

    def _account(self, account: AccountRef, direction: str, tabs: int) -> None:
        card = account.kind == AccountType.CREDIT_CARD
        name = ("CCACCT" if card else "BANKACCT") + direction
        self.line(f"<{name}>", tabs)
        if not card:
            self._field("BANKID", account.routing_number, tabs + 1)
            self._field("BRANCHID", account.branch_id, tabs + 1)
        self._field("ACCTID", account.account_id, tabs + 1)
        if not card:
            self._field("ACCTTYPE", account.account_type, tabs + 1)
        self.line(f"</{name}>", tabs)

    def _transaction(self, trn: Transaction, tabs: int = 5) -> None:
        self.line("<STMTTRN>", tabs)
        level = tabs + 1
        self._field(
            "TRNTYPE",
            trn.transaction_type.upper() if trn.transaction_type else None,
            level,
        )
        if trn.posted_date is None:
            self._field("DTPOSTED", "00000000", level)
        else:
            self._date("DTPOSTED", trn.posted_date, level)
        self._date("DTUSER", trn.user_date, level)
        self._date("DTAVAIL", trn.available_date, level)
        self._field("TRNAMT", trn.amount, level)
        self._field("FITID", trn.id, level)
        self._field("CHECKNUM", trn.check_number, level)
        self._field("REFNUM", trn.reference_number, level)
        self._field("SIC", trn.sic, level)
        self._field("NAME", trn.payee, level)
        if trn.account_to:
            self._account(trn.account_to, "TO", level)
        self._field("MEMO", trn.memo, level)
        for name, currency in (
            ("CURRENCY", trn.currency),
            ("ORIGCURRENCY", trn.original_currency),
        ):
            if currency:
                self.line(f"<{name}>", level)
                self._field("CURRATE", currency.rate, level + 1)
                self._field("CURSYM", currency.symbol, level + 1)
                self.line(f"</{name}>", level)
        self.line("</STMTTRN>", tabs)

    def _balance(
        self, name: str, amount: Decimal | None, date: datetime | None, tabs: int
    ) -> None:
        if amount is not None:
            self.line(f"<{name}>", tabs)
            self._field("BALAMT", amount, tabs + 1)
            self._date("DTASOF", date, tabs + 1)
            self.line(f"</{name}>", tabs)

    def _statement(self, account: Account, tabs: int) -> None:
        name = "CCSTMTRS" if account.kind == AccountType.CREDIT_CARD else "STMTRS"
        self.line(f"<{name}>", tabs)
        level = tabs + 1
        statement = account.statement
        if not isinstance(statement, Statement):
            raise TypeError("Expected a bank or credit card statement")
        self._field("CURDEF", statement.currency, level)
        if (
            account.routing_number
            or account.account_id
            or account.account_type
            or account.branch_id
        ):
            self._account(account, "FROM", level)
        self.line("<BANKTRANLIST>", level)
        self._date("DTSTART", statement.start_date, level + 1)
        self._date("DTEND", statement.end_date, level + 1)
        for trn in statement.transactions:
            self._transaction(trn, tabs=level + 1)
        self.line("</BANKTRANLIST>", level)
        self._balance("LEDGERBAL", statement.balance, statement.balance_date, level)
        self._balance(
            "AVAILBAL",
            statement.available_balance,
            statement.available_balance_date,
            level,
        )
        self.line(f"</{name}>", tabs)

    def messages(self, report: Report, tabs: int) -> None:
        records: list[Account | UnmatchedResponse] = [
            *report.accounts,
            *report.unmatched_responses,
        ]
        for kind, records_for_kind in groupby(records, key=lambda item: item.kind):
            if kind == AccountType.INVESTMENT:
                raise ValueError("Writing investment statements is unsupported")
            card = kind == AccountType.CREDIT_CARD
            group = "CREDITCARDMSGSRSV1" if card else "BANKMSGSRSV1"
            tag = "CCSTMTTRNRS" if card else "STMTTRNRS"
            self.line(f"<{group}>", tabs)
            for record in records_for_kind:
                response = record.response if isinstance(record, Account) else record
                self.line(f"<{tag}>", tabs + 1)
                self._field("TRNUID", response.transaction_id, tabs + 2)
                if response.status:
                    self.status(response.status, tabs + 2)
                if isinstance(record, Account):
                    self._statement(record, tabs + 2)
                self.line(f"</{tag}>", tabs + 1)
            self.line(f"</{group}>", tabs)


def serialize(report: Report, tabs: int) -> str:
    writer = _Writer()
    writer.headers(report)
    writer.line("<OFX>", tabs)
    if report.signon:
        writer.signon(report.signon, report.institution, tabs + 1)
    elif report.institution:
        writer.institution(report.institution, tabs + 1)
    writer.messages(report, tabs + 1)
    writer.line("</OFX>", tabs)
    return "\r\n".join(writer.lines)
