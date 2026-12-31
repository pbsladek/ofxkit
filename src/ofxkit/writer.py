from datetime import datetime
from decimal import Decimal
from itertools import groupby
from xml.etree.ElementTree import Element

from ._investment_writer import investment, securities, trade
from ._output import checked_output, document_header
from ._wire import Builder, child, render
from .models import (
    Account,
    AccountRef,
    AccountType,
    Currency,
    InvestmentStatement,
    PendingTransaction,
    Profile,
    Report,
    Statement,
    Status,
    Transaction,
    UnmatchedResponse,
)

_MESSAGES = {
    AccountType.BANK: ("BANKMSGSRSV1", "STMTTRNRS", "STMTRS"),
    AccountType.CREDIT_CARD: ("CREDITCARDMSGSRSV1", "CCSTMTTRNRS", "CCSTMTRS"),
    AccountType.INVESTMENT: ("INVSTMTMSGSRSV1", "INVSTMTTRNRS", "INVSTMTRS"),
}
_SERVICES = ("bankacctinfo", "ccacctinfo", "invacctinfo")


class _Writer(Builder):
    def status(self, status: Status | None) -> Element | None:
        if status is None:
            return None
        return self.node(
            "STATUS",
            status._source,
            CODE=status.code,
            SEVERITY=status.severity,
            MESSAGE=status.message,
        )

    def signon(self, report: Report) -> Element | None:
        fi = report.institution
        institution = (
            self.node(
                "FI",
                child(report.signon._source, "fi") if report.signon else None,
                ORG=fi.organization,
                FID=fi.id,
            )
            if fi
            else None
        )
        signon = report.signon
        if signon is None:
            return institution
        data = self.node(
            "SONRS",
            signon._source,
            STATUS=self.status(signon.status),
            DTSERVER=signon.server_time,
            LANGUAGE=signon.language,
            DTPROFUP=signon.profile_updated,
            FI=institution,
            **{"INTU.BID": signon.intuit_id, "INTU.USERID": signon.intuit_user_id},
        )
        return self.node("SIGNONMSGSRSV1", SONRS=data)

    def account(self, account: AccountRef, direction: str = "FROM") -> Element:
        source = account._source
        if source is not None and source.tag in _SERVICES:
            source = child(source, source.tag.removesuffix("info") + "from")
        if isinstance(account, Account) and account.kind == AccountType.INVESTMENT:
            return self.node(
                "INVACCTFROM",
                source,
                BROKERID=account.broker_id,
                ACCTID=account.account_id,
            )
        if account.kind == AccountType.CREDIT_CARD:
            return self.node(
                "CCACCT" + direction,
                source,
                ACCTID=account.account_id,
                ACCTKEY=account.account_key,
            )
        return self.node(
            "BANKACCT" + direction,
            source,
            BANKID=account.routing_number,
            BRANCHID=account.branch_id,
            ACCTID=account.account_id,
            ACCTTYPE=account.account_type,
            ACCTKEY=account.account_key,
        )

    def currency(self, name: str, currency: Currency | None) -> Element | None:
        if currency is None:
            return None
        return self.node(name, CURRATE=currency.rate, CURSYM=currency.symbol)

    def transaction(self, trn: Transaction) -> Element:
        if not trn.id.strip():
            raise ValueError("Missing transaction ID")
        source = trn._source
        if source is not None and source.tag == "invbanktran":
            source = child(source, "stmttrn")
        payee = (
            next((item for item in source if item.tag in ("payee", "payee2")), None)
            if source is not None
            else None
        )
        recipient = (
            self.node(payee.tag.upper(), payee, NAME=trn.payee)
            if payee is not None and trn.payee
            else None
        )
        return self.node(
            "STMTTRN",
            source,
            ("payee2",),
            TRNTYPE=trn.transaction_type.upper() if trn.transaction_type else None,
            DTPOSTED=trn.posted_date or "00000000",
            DTUSER=trn.user_date,
            DTAVAIL=trn.available_date,
            TRNAMT=trn.amount,
            FITID=trn.id,
            CORRECTFITID=trn.correct_fitid,
            CORRECTACTION=trn.correct_action,
            SRVRTID=trn.server_id,
            CHECKNUM=trn.check_number,
            REFNUM=trn.reference_number,
            SIC=trn.sic,
            PAYEEID=trn.payee_id,
            NAME=trn.payee if payee is None else None,
            PAYEE=recipient,
            EXTDNAME=trn.extended_name,
            BANKACCTTO=self.account(trn.account_to, "TO") if trn.account_to else None,
            CCACCTTO=None,
            MEMO=trn.memo,
            CURRENCY=self.currency("CURRENCY", trn.currency),
            ORIGCURRENCY=self.currency("ORIGCURRENCY", trn.original_currency),
        )

    def pending(self, trn: PendingTransaction) -> Element:
        return self.node(
            "STMTTRNP",
            trn._source,
            TRNTYPE=trn.transaction_type.upper(),
            DTTRAN=trn.transaction_date,
            DTEXPIRE=trn.expiration_date,
            TRNAMT=trn.amount,
            REFNUM=trn.reference_number,
            NAME=trn.payee,
            EXTDNAME=trn.extended_name,
            MEMO=trn.memo,
            CURRENCY=self.currency("CURRENCY", trn.currency),
            ORIGCURRENCY=self.currency("ORIGCURRENCY", trn.original_currency),
        )

    def balance(
        self,
        statement: Statement,
        name: str,
        amount: Decimal | None,
        date: datetime | None,
    ) -> Element | None:
        return (
            self.node(
                name, child(statement._source, name.lower()), BALAMT=amount, DTASOF=date
            )
            if amount is not None
            else None
        )

    def statement(self, account: Account) -> Element:
        statement = account.statement
        name = _MESSAGES[account.kind][2]
        if account.kind == AccountType.INVESTMENT and isinstance(
            statement, InvestmentStatement
        ):
            entries = []
            for entry in statement.transactions:
                if isinstance(entry, Transaction):
                    wrapper = (
                        entry._source
                        if entry._source is not None
                        and entry._source.tag == "invbanktran"
                        else None
                    )
                    entries.append(
                        self.node(
                            "INVBANKTRAN",
                            wrapper,
                            STMTTRN=self.transaction(entry),
                            SUBACCTFUND=entry.sub_account_fund,
                        )
                    )
                else:
                    entries.append(trade(self, entry))
            return investment(self, statement, self.account(account), entries)
        if (
            not isinstance(statement, Statement)
            or account.kind == AccountType.INVESTMENT
        ):
            raise TypeError("Expected a statement matching the account type")
        source = (
            self.account(account)
            if any(
                (
                    account.account_id,
                    account.routing_number,
                    account.account_type,
                    account.branch_id,
                    account.account_key,
                )
            )
            else None
        )
        transactions = None
        if statement.transactions or statement.start_date or statement.end_date:
            transactions = self.node(
                "BANKTRANLIST",
                child(statement._source, "banktranlist"),
                DTSTART=statement.start_date,
                DTEND=statement.end_date,
            )
            transactions.extend(self.transaction(t) for t in statement.transactions)
        pending = None
        if statement.pending_as_of or statement.pending_transactions:
            pending = self.node(
                "BANKTRANLISTP",
                child(statement._source, "banktranlistp"),
                DTASOF=statement.pending_as_of,
            )
            pending.extend(self.pending(t) for t in statement.pending_transactions)
        return self.node(
            name,
            statement._source,
            CURDEF=statement.currency,
            BANKACCTFROM=source,
            CCACCTFROM=None,
            BANKTRANLIST=transactions,
            BANKTRANLISTP=pending,
            LEDGERBAL=self.balance(
                statement, "LEDGERBAL", statement.balance, statement.balance_date
            ),
            AVAILBAL=self.balance(
                statement,
                "AVAILBAL",
                statement.available_balance,
                statement.available_balance_date,
            ),
        )

    def listings(
        self, report: Report, accounts: dict[Element, Account]
    ) -> Element | None:
        source = child(report._source, "signupmsgsrsv1")
        if source is None:
            return None
        group = Element("SIGNUPMSGSRSV1")
        for response in source:
            original = response.find("acctinfors")
            if original is None:
                group.append(response)
                continue
            records = self.node("ACCTINFORS", original, ("acctinfo",))
            for info in original.findall("acctinfo"):
                services = []
                descriptions = set()
                for item in info:
                    if item.tag in _SERVICES and (account := accounts.pop(item, None)):
                        descriptions.add(account.description)
                        reference = self.account(account)
                        services.append(
                            self.node(
                                item.tag.upper(), item, **{reference.tag: reference}
                            )
                        )
                if len(descriptions) > 1:
                    raise ValueError(
                        "Inconsistent descriptions for shared account listing"
                    )
                record = self.node(
                    "ACCTINFO",
                    info,
                    _SERVICES,
                    DESC=next(iter(descriptions), info.findtext("desc")),
                )
                record.extend(services)
                if any(item.tag.lower().endswith("acctinfo") for item in record):
                    records.append(record)
            group.append(self.node("ACCTINFOTRNRS", response, ACCTINFORS=records))
        return group

    def document(self, report: Report) -> Element:
        accounts = {
            a._source: a
            for a in report.accounts
            if a._source is not None and a._source.tag in _SERVICES
        }
        records: list[Account | UnmatchedResponse] = [
            a for a in report.accounts if a._source not in accounts
        ]
        signup = self.listings(report, accounts)
        if accounts:
            raise TypeError("Missing account listing response")
        records.extend(report.unmatched_responses)
        if self.strict:
            records.sort(key=lambda record: record.kind)
        root = self.node(
            "OFX",
            report._source,
            SIGNONMSGSRSV1=self.signon(report),
            SIGNUPMSGSRSV1=signup,
            SECLISTMSGSRSV1=None,
        )
        for kind, items in groupby(records, key=lambda item: item.kind):
            group, tag, name = _MESSAGES[kind]
            messages = Element(group)
            for record in items:
                response = record.response if isinstance(record, Account) else record
                statement = (
                    self.statement(record) if isinstance(record, Account) else None
                )
                messages.append(
                    self.node(
                        tag,
                        response._source,
                        TRNUID=response.transaction_id,
                        STATUS=self.status(response.status),
                        **{name: statement},
                    )
                )
            root.append(messages)
        if (security_list := securities(self, report)) is not None:
            root.append(security_list)
        return root


def serialize(report: Report, tabs: int, *, profile: Profile) -> str:
    strict = profile != "compatibility"
    header, xml = document_header(report.headers, strict)
    version = report.headers.get("VERSION") or "102"
    if not strict and version not in ("102", "103", "160", "203", "211", "220", "230"):
        version = "230" if xml else "102"
    root = _Writer(version, strict).document(report)
    body = render(root, tabs, xml, strict and xml)
    del root
    return checked_output(header + "\r\n" + body, profile)
