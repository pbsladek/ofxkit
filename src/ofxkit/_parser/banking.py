from decimal import InvalidOperation
from xml.etree.ElementTree import Element

from .._codec.decimals import parse_decimal
from .._codes import missing_code
from .._context import ParseContext
from .._preservation import retain, statement_template
from ..enums import (
    AccountKind,
    BankAccountType,
    CorrectionAction,
    ErrorCode,
    TransactionType,
)
from ..exceptions import ParseError
from ..models import (
    BankAccountRef,
    BankStatement,
    BankTransaction,
    CreditCardAccountRef,
    Currency,
    PendingTransaction,
    TransferDestination,
)
from .values import (
    check_account_fields,
    date_field,
    entries,
    first,
    number,
    text,
)


def bank_type(value: str | None) -> BankAccountType | str | None:
    return (
        BankAccountType(value)
        if value is not None and value in BankAccountType
        else value
    )


def account_ref(source: Element | None, kind: AccountKind) -> TransferDestination:
    if kind == AccountKind.CREDIT_CARD:
        return retain(
            CreditCardAccountRef(
                account_id=text(source, "acctid"), account_key=text(source, "acctkey")
            ),
            source,
        )
    return retain(
        BankAccountRef(
            account_id=text(source, "acctid"),
            routing_number=text(source, "bankid"),
            branch_id=text(source, "branchid"),
            account_type=bank_type(
                text(source, "accttype") or text(source, "accttype2")
            ),
            account_key=text(source, "acctkey"),
        ),
        source,
    )


def _currency(node: Element, name: str) -> Currency | None:
    if (currency := first(node, name)) is not None:
        try:
            return Currency(
                symbol=text(currency, "cursym"), rate=number(currency, "currate")
            )
        except ParseError:
            raise ParseError(
                "Invalid currency rate",
                code=ErrorCode.INVALID_CURRENCY_RATE,
                path=(name.upper(), "CURRATE"),
            ) from None
    return None


def _kind(value: str) -> TransactionType | str:
    name = value.lower()
    return TransactionType(name) if name in TransactionType else name


_POSTED_FIELDS = frozenset(
    ("trnamt", "fitid", "dtposted", "trntype", "correctfitid", "correctaction")
)
_PENDING_FIELDS = frozenset(("trnamt", "dttran", "trntype", "name", "dtexpire"))
_OPTIONAL_FIELDS = frozenset(
    (
        "memo",
        "memo2",
        "refnum",
        "extdname",
        "dtuser",
        "dtavail",
        "srvrtid",
        "srvrtid2",
        "payeeid",
        "payeeid2",
        "checknum",
        "chknum",
        "sic",
    )
)
_CURRENCY_FIELDS = frozenset(("currate", "cursym"))
_PAYEE_FIELDS = frozenset(("name",))
_COMPATIBLE_POSTED = _POSTED_FIELDS | _OPTIONAL_FIELDS
_COMPATIBLE_PENDING = _PENDING_FIELDS | _OPTIONAL_FIELDS


def _check_metadata(node: Element, fields: dict[str, Element]) -> None:
    for name in ("memo", "srvrtid", "payeeid"):
        if name in fields and name + "2" in fields:
            raise ParseError(
                f"Ambiguous transaction {name}", code=ErrorCode.CONFLICTING_FIELDS
            )
    payees = [item for item in node if item.tag in ("name", "payee", "payee2")]
    if len(payees) > 1 or (payees and payees[0].tag == "name" and len(payees[0])):
        raise ParseError(
            "Ambiguous transaction payee", code=ErrorCode.CONFLICTING_FIELDS
        )
    if payees and payees[0].tag != "name":
        _transaction_fields(payees[0], _PAYEE_FIELDS)
    currencies = [
        item for item in node.iter() if item.tag in ("currency", "origcurrency")
    ]
    if len(currencies) > 1 or (currencies and currencies[0] not in node):
        raise ParseError(
            "Ambiguous transaction currency", code=ErrorCode.CONFLICTING_FIELDS
        )
    if currencies:
        _transaction_fields(currencies[0], _CURRENCY_FIELDS)


def _transaction_fields(node: Element, names: frozenset[str]) -> dict[str, Element]:
    fields: dict[str, Element] = {}
    for field in node.iter():
        if field.tag in names:
            if (
                field.tag in fields
                or field not in node
                or (len(field) and field.tag not in ("memo", "memo2"))
            ):
                raise ParseError(
                    f"Ambiguous transaction {field.tag}",
                    code=ErrorCode.DUPLICATE_FIELD
                    if field.tag in fields
                    else ErrorCode.INVALID_STRUCTURE,
                    path=(field.tag.upper(),),
                )
            fields[field.tag] = field
    return fields


def parse_transaction(node: Element, options: ParseContext) -> BankTransaction:
    fields = _transaction_fields(
        node, _POSTED_FIELDS if options.strict else _COMPATIBLE_POSTED
    )
    if not options.strict:
        _check_metadata(node, fields)
    amount = fields.get("trnamt")
    if amount is None:
        raise ParseError(
            "Missing Transaction Amount",
            code=ErrorCode.INVALID_TRANSACTION_AMOUNT,
            path=("TRNAMT",),
        )
    try:
        value = parse_decimal(amount)
    except InvalidOperation:
        raise ParseError(
            "Invalid Transaction Amount",
            code=ErrorCode.INVALID_TRANSACTION_AMOUNT,
            path=("TRNAMT",),
        ) from None
    if not text(node, "dtposted"):
        raise ParseError(
            "Missing Transaction Date",
            code=ErrorCode.EMPTY_FIELD
            if "dtposted" in fields
            else ErrorCode.MISSING_REQUIRED_FIELD,
            path=("DTPOSTED",),
        )
    posted = date_field(node, "dtposted", options)
    identifier = text(node, "fitid")
    if not identifier:
        raise ParseError(
            "Missing FIT id", code=ErrorCode.MISSING_TRANSACTION_ID, path=("FITID",)
        )
    destination = None
    targets = (t for t in node.iter() if t.tag in ("bankacctto", "ccacctto"))
    target = next(targets, None)
    if target is not None:
        if target not in node or next(targets, None) is not None:
            raise ParseError(
                "Ambiguous transfer destination", code=ErrorCode.CONFLICTING_FIELDS
            )
        check_account_fields(target)
        destination = account_ref(
            target,
            AccountKind.BANK if target.tag == "bankacctto" else AccountKind.CREDIT_CARD,
        )
    kind = text(node, "trntype")
    payee = (
        node.findtext("name")
        or node.findtext("payee/name")
        or node.findtext("payee2/name")
    )
    correction = text(node, "correctfitid")
    action = text(node, "correctaction")
    if (correction is None) != (action is None) or action not in (
        None,
        "DELETE",
        "REPLACE",
    ):
        raise ParseError(
            "Invalid transaction correction",
            code=ErrorCode.INVALID_CORRECTION,
            path=("CORRECTFITID" if correction is None else "CORRECTACTION",),
        )
    return retain(
        BankTransaction(
            fitid=identifier,
            posted_date=posted,
            amount=value,
            type=_kind(kind) if kind else None,
            user_date=date_field(node, "dtuser", options),
            available_date=date_field(node, "dtavail", options),
            payee=payee.strip() or None if payee else None,
            memo=text(node, "memo") or text(node, "memo2"),
            correction_fitid=correction,
            correct_action=CorrectionAction(action) if action else None,
            server_id=text(node, "srvrtid") or text(node, "srvrtid2"),
            payee_id=text(node, "payeeid") or text(node, "payeeid2"),
            extended_name=text(node, "extdname"),
            check_number=text(node, "checknum") or text(node, "chknum"),
            reference_number=text(node, "refnum"),
            account_to=destination,
            currency=_currency(node, "currency"),
            original_currency=_currency(node, "origcurrency"),
            sic=text(node, "sic"),
        ),
        node,
    )


def _pending(node: Element, options: ParseContext) -> PendingTransaction:
    if not options.strict:
        fields = _transaction_fields(node, _COMPATIBLE_PENDING)
        _check_metadata(node, fields)
    kind = text(node, "trntype")
    payee = text(node, "name")
    date = date_field(node, "dttran", options)
    amount = number(node, "trnamt")
    if not kind or not payee or date is None or amount is None:
        tag = next(
            key
            for key, value in (
                ("TRNTYPE", kind),
                ("NAME", payee),
                ("DTTRAN", date),
                ("TRNAMT", amount),
            )
            if value is None
        )
        code = missing_code(tag)
        if node.find(tag.lower()) is not None:
            code = ErrorCode.INVALID_DATE if tag == "DTTRAN" else ErrorCode.EMPTY_FIELD
        raise ParseError("Incomplete pending transaction", code=code, path=(tag,))
    return retain(
        PendingTransaction(
            type=_kind(kind),
            transaction_date=date,
            amount=amount,
            payee=payee,
            expiration_date=date_field(node, "dtexpire", options),
            reference_number=text(node, "refnum"),
            extended_name=text(node, "extdname"),
            memo=text(node, "memo"),
            currency=_currency(node, "currency"),
            original_currency=_currency(node, "origcurrency"),
        ),
        node,
    )


def parse_statement(node: Element, options: ParseContext) -> BankStatement:

    currency = text(node, "curdef")
    if not currency and first(node, "curdef") is not None:
        options.warn("Empty currency definition", "curdef", ErrorCode.EMPTY_FIELD)
    pending = node.find("banktranlistp")
    pending_entries = pending.findall("stmttrnp") if pending is not None else []
    posted = next(node.iterfind("banktranlist"), node)
    ledger = node.find("ledgerbal")
    available = node.find("availbal")

    return retain(
        BankStatement(
            currency=currency,
            start_date=date_field(
                posted.find("dtstart"), "dtstart", options, optional=True
            ),
            end_date=date_field(posted.find("dtend"), "dtend", options, optional=True),
            pending_as_of=date_field(pending, "dtasof", options, optional=True),
            pending_transactions=entries(pending_entries, _pending, options),
            balance=number(ledger, "balamt", options),
            balance_date=date_field(ledger, "dtasof", options, optional=True),
            available_balance=number(available, "balamt", options),
            available_balance_date=date_field(
                available, "dtasof", options, optional=True
            ),
            transactions=entries(
                posted.iterfind("stmttrn"), parse_transaction, options
            ),
        ),
        statement_template(node, "stmttrn", "stmttrnp"),
    )
