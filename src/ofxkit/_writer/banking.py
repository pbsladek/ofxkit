from datetime import date
from decimal import Decimal
from xml.etree.ElementTree import Element

from ..enums import AccountKind, ErrorCode
from ..exceptions import SerializationError
from ..models import (
    Account,
    BankAccount,
    BankAccountRef,
    BankStatement,
    BankTransaction,
    CreditCardAccount,
    CreditCardAccountRef,
    Currency,
    InvestmentAccount,
    InvestmentStatement,
    InvestmentTransaction,
    PendingTransaction,
    TransferDestination,
)
from .investment import investment, trade
from .wire import Builder, child, render_entries

_MESSAGES = {
    AccountKind.BANK: ("BANKMSGSRSV1", "STMTTRNRS", "STMTRS"),
    AccountKind.CREDIT_CARD: ("CREDITCARDMSGSRSV1", "CCSTMTTRNRS", "CCSTMTRS"),
    AccountKind.INVESTMENT: ("INVSTMTMSGSRSV1", "INVSTMTTRNRS", "INVSTMTRS"),
}
_SERVICES = ("bankacctinfo", "ccacctinfo", "invacctinfo")


class BankingWriter(Builder):
    def account(
        self, account: Account | TransferDestination, direction: str = "FROM"
    ) -> Element:
        if direction == "TO" and not isinstance(
            account, (BankAccountRef, CreditCardAccountRef)
        ):
            raise SerializationError(
                "Expected bank or credit card transfer destination"
            )
        source = account._source
        if (
            source is None
            and isinstance(account, (BankAccount, CreditCardAccount, InvestmentAccount))
            and account.statement is None
        ):
            source = account.response._source
        if source is not None and source.tag in _SERVICES:
            source = child(source, source.tag.removesuffix("info") + "from")
        if isinstance(account, InvestmentAccount):
            return self.node(
                "INVACCTFROM",
                source,
                BROKERID=account.broker_id,
                ACCTID=account.account_id,
            )
        if isinstance(account, (CreditCardAccount, CreditCardAccountRef)):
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

    def transaction(self, trn: BankTransaction) -> Element:
        if not trn.fitid.strip():
            raise SerializationError(
                "Missing transaction ID",
                code=ErrorCode.MISSING_TRANSACTION_ID,
                path=("STMTTRN", "FITID"),
            )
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
            TRNTYPE=trn.type.upper() if trn.type else None,
            DTPOSTED=trn.posted_date or "00000000",
            DTUSER=trn.user_date,
            DTAVAIL=trn.available_date,
            TRNAMT=trn.amount,
            FITID=trn.fitid,
            CORRECTFITID=trn.correction_fitid,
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
            TRNTYPE=trn.type.upper(),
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
        statement: BankStatement,
        name: str,
        amount: Decimal | None,
        date: date | None,
    ) -> Element | None:
        return (
            self.node(
                name, child(statement._source, name.lower()), BALAMT=amount, DTASOF=date
            )
            if amount is not None or date is not None
            else None
        )

    def _investment_entry(
        self, entry: BankTransaction | InvestmentTransaction
    ) -> Element:
        if isinstance(entry, BankTransaction):
            source = entry._source
            return self.node(
                "INVBANKTRAN",
                source if source is not None and source.tag == "invbanktran" else None,
                STMTTRN=self.transaction(entry),
                SUBACCTFUND=entry.sub_account_fund,
            )
        return trade(self, entry)

    def statement(self, account: Account) -> Element:
        statement = account.statement
        name = _MESSAGES[account.kind][2]
        if account.kind == AccountKind.INVESTMENT and isinstance(
            statement, InvestmentStatement
        ):
            entries = list(
                render_entries(statement.transactions, self._investment_entry)
            )
            return investment(self, statement, self.account(account), entries)
        if not isinstance(statement, BankStatement) or isinstance(
            account, InvestmentAccount
        ):
            raise TypeError("Expected a statement matching the account type")
        source = (
            self.account(account)
            if any(
                (
                    account.account_id,
                    account.routing_number
                    if isinstance(account, BankAccount)
                    else None,
                    account.account_type if isinstance(account, BankAccount) else None,
                    account.branch_id if isinstance(account, BankAccount) else None,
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
            transactions.extend(
                render_entries(statement.transactions, self.transaction)
            )
        pending = None
        if statement.pending_as_of or statement.pending_transactions:
            pending = self.node(
                "BANKTRANLISTP",
                child(statement._source, "banktranlistp"),
                DTASOF=statement.pending_as_of,
            )
            pending.extend(render_entries(statement.pending_transactions, self.pending))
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
