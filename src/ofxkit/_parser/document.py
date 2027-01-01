import re
from dataclasses import replace
from xml.etree.ElementTree import Element

from .._codec.reader import OfxPreprocessedFile, Source, parse_tree
from .._codec.tags import POSITIONS, TRADES
from .._context import Operation, ParseContext, ReadOptions
from .._preservation import remainder, retain, retain_listing, retain_report
from .._qfx import MISSING_INSTITUTION, check_compatible_extensions, identifier, isolate
from ..enums import AccountKind, ErrorCode
from ..exceptions import ParseError, StructureError
from ..models import (
    Account,
    BankAccount,
    CreditCardAccount,
    Institution,
    InvestmentAccount,
    Report,
    Response,
    SignOn,
    SourceInfo,
    Status,
    UnmatchedResponse,
)
from .banking import bank_type, parse_statement
from .investment import parse_investment, securities
from .recovery import diagnose
from .values import check_account_fields, check_singletons, first, text, value_of

_STATEMENTS = {
    "stmtrs": AccountKind.BANK,
    "ccstmtrs": AccountKind.CREDIT_CARD,
    "invstmtrs": AccountKind.INVESTMENT,
}
_RESPONSES = {
    "stmttrnrs": "stmtrs",
    "ccstmttrnrs": "ccstmtrs",
    "invstmttrnrs": "invstmtrs",
}
_LISTINGS = {
    "bankacctinfo": AccountKind.BANK,
    "ccacctinfo": AccountKind.CREDIT_CARD,
    "invacctinfo": AccountKind.INVESTMENT,
}
_SOURCES = {
    "bankacctfrom": AccountKind.BANK,
    "ccacctfrom": AccountKind.CREDIT_CARD,
    "invacctfrom": AccountKind.INVESTMENT,
}
_BANK_LISTS = frozenset(("banktranlist", "banktranlistp"))
_INVESTMENT_LISTS = frozenset(("invtranlist", "invposlist"))
_LISTS = _BANK_LISTS | _INVESTMENT_LISTS
_DATES = frozenset(("dtstart", "dtend", "dtasof"))
_BALANCES = frozenset(("ledgerbal", "availbal"))
_DIRECT_FIELDS = _BALANCES | {"curdef", "invbal"}
_STATEMENT_FIELDS = _LISTS | _DATES | _DIRECT_FIELDS
_INVESTMENT_ENTRIES = TRADES | {"invbanktran"}


def _check_statement(node: Element, kind: AccountKind) -> None:
    check_singletons(node, _STATEMENT_FIELDS)
    investment = kind == AccountKind.INVESTMENT
    allowed = _INVESTMENT_LISTS if investment else _BANK_LISTS
    ledger_name = "invtranlist" if investment else "banktranlist"
    ledger = next(node.iterfind(ledger_name), node)
    positions = next(node.iterfind("invposlist"), node)
    pending = node.find("banktranlistp")
    for parent in node.iter():
        if not len(parent):
            continue
        if parent.tag in allowed or parent.tag in _BALANCES:
            check_singletons(parent, _DATES)
        if parent.tag in _BALANCES:
            for field in parent.iter():
                if field.tag in ("balamt", "dtasof") and field not in parent:
                    raise StructureError(f"Misplaced {field.tag.upper()} in balance")
        for child in parent:
            tag = child.tag
            if tag in _LISTS:
                if parent is not node or tag not in allowed:
                    raise StructureError(f"Misplaced {tag.upper()}")
            elif tag in _DIRECT_FIELDS and parent is not node:
                raise StructureError(f"Misplaced {tag.upper()} in statement")
            elif tag in ("dtstart", "dtend") and parent is not ledger:
                if parent.tag not in ("periodtodate", "incepttodate", "yeartodate"):
                    raise StructureError(f"Misplaced {tag.upper()} in statement")
            elif tag == "stmttrnp":
                if parent is not pending:
                    raise StructureError(
                        "Misplaced pending entry outside BANKTRANLISTP",
                        code=ErrorCode.INVALID_PENDING_TRANSACTION,
                    )
            elif tag == "stmttrn":
                if parent is pending:
                    raise StructureError(
                        "Posted transaction in BANKTRANLISTP",
                        code=ErrorCode.INVALID_PENDING_TRANSACTION,
                    )
                if parent is not ledger and not (
                    investment and parent.tag == "invbanktran"
                ):
                    raise StructureError(
                        f"Misplaced transaction outside {ledger_name.upper()}",
                        code=ErrorCode.AMBIGUOUS_STATEMENT,
                    )
            elif tag in _INVESTMENT_ENTRIES and (
                not investment or parent is not ledger
            ):
                raise StructureError(
                    "Misplaced investment entry outside INVTRANLIST",
                    code=ErrorCode.INVALID_INVESTMENT_TRANSACTION,
                )
            elif tag in POSITIONS and (not investment or parent is not positions):
                raise StructureError(
                    "Misplaced position outside INVPOSLIST",
                    code=ErrorCode.INVALID_POSITION,
                )


def _status(node: Element) -> Status:
    try:
        code = int(text(node, "code") or "")
    except ValueError:
        raise ParseError(
            "Invalid status code. Expected an integer",
            code=ErrorCode.INVALID_INTEGER,
            path=("STATUS", "CODE"),
        ) from None
    return retain(
        Status(
            code=code,
            severity=text(node, "severity"),
            message=text(node, "message") or text(node, "message2"),
        ),
        node if node.tag == "status" else None,
    )


def _response(node: Element) -> Response:
    status = node.find("status")
    return retain(
        Response(
            transaction_id=text(node, "trnuid"),
            status=_status(status) if status is not None else None,
        ),
        remainder(node, *_STATEMENTS),
    )


def _signon(node: Element) -> SignOn:
    status = node.find("status")
    return retain(
        SignOn(
            status=_status(status if status is not None else node),
            server_time=text(node, "dtserver"),
            language=text(node, "language"),
            profile_updated=text(node, "dtprofup"),
            intuit_id=identifier(node, "intu.bid"),
            intuit_user_id=identifier(node, "intu.userid"),
        ),
        remainder(
            node, "userkey", "tskeyexpire", "sesscookie", "accesskey", "userpass"
        ),
    )


def _investment_field(source: Element, name: str, options: ParseContext) -> str | None:
    if (field := source.find(name)) is not None:
        if value := value_of(field):
            return value
        options.warn(f"Empty {name}", name, ErrorCode.EMPTY_FIELD)
    return None


def _account(
    node: Element,
    options: ParseContext,
    response: Response,
    description: str | None = None,
) -> Account:
    listing = node.tag in _LISTINGS
    kind = _LISTINGS[node.tag] if listing else _STATEMENTS[node.tag]
    sources = [child for child in node if child.tag in _SOURCES]
    source = sources[0] if sources else node
    if not options.strict:
        if not listing:
            _check_statement(node, kind)
        if sources and (
            len(sources) > 1
            or _SOURCES[source.tag] != kind
            or node.find("acctid") is not None
        ):
            raise StructureError(
                "Ambiguous source account", code=ErrorCode.AMBIGUOUS_ACCOUNT
            )
        check_account_fields(source)
    original = node if listing else source if sources else None
    if kind == AccountKind.INVESTMENT:
        return retain(
            InvestmentAccount(
                response=response,
                description=description,
                account_id=_investment_field(source, "acctid", options),
                broker_id=_investment_field(source, "brokerid", options),
                statement=None if listing else parse_investment(node, options),
            ),
            original,
        )

    def field(name: str) -> str | None:
        item = source.find(name)
        return (value_of(item) or None) if item is not None else None

    statement = None if listing else parse_statement(node, options)
    if kind == AccountKind.CREDIT_CARD:
        return retain(
            CreditCardAccount(
                response=response,
                description=description,
                account_id=field("acctid"),
                account_key=field("acctkey"),
                statement=statement,
            ),
            original,
        )
    return retain(
        BankAccount(
            response=response,
            description=description,
            account_id=field("acctid"),
            account_key=field("acctkey"),
            routing_number=field("bankid"),
            branch_id=field("branchid"),
            account_type=bank_type(field("accttype") or field("accttype2")),
            statement=statement,
        ),
        original,
    )


def _append_account(
    report: Report,
    node: Element,
    options: ParseContext,
    response: Response,
    description: str | None = None,
) -> None:
    options.account_index = len(report.accounts)
    try:
        account = _account(node, options, response, description)
    except ParseError as error:
        error.diagnostics = tuple(
            replace(
                issue,
                account_index=options.account_index,
                path=(node.tag.upper(), *issue.path),
                tag=issue.tag or node.tag.upper(),
            )
            if issue.account_index is None
            else issue
            for issue in error.diagnostics
        )
        raise
    report.accounts.append(account)


def _collect_accounts(
    node: Element, report: Report, options: ParseContext, response: Response
) -> None:
    for child in node:
        if child.tag in _RESPONSES:
            metadata = _response(child)
            name = _RESPONSES[child.tag]
            if first(child, name) is None:
                report.unmatched_responses.append(
                    retain(
                        UnmatchedResponse(
                            kind=_STATEMENTS[name],
                            transaction_id=metadata.transaction_id,
                            status=metadata.status,
                        ),
                        metadata._source,
                    )
                )
            _collect_accounts(child, report, options, metadata)
        elif child.tag in _STATEMENTS or child.tag == "acctinfo":
            if any(
                n is not child and (n.tag in _STATEMENTS or n.tag == "acctinfo")
                for n in child.iter()
            ):
                raise ParseError(
                    "Nested OFX statements", code=ErrorCode.AMBIGUOUS_STATEMENT
                )
            if child.tag == "acctinfo":
                description = text(child, "desc")
                for info in child:
                    if info.tag in _LISTINGS:
                        listing = retain_listing(
                            Response(),
                            info,
                            options.listing_group,
                            options.listing_count,
                        )
                        options.listing_count += 1
                        _append_account(report, info, options, listing, description)
            else:
                _append_account(report, child, options, response)
        elif len(child):
            _collect_accounts(child, report, options, response)


def parse(data: Source, config: ReadOptions) -> Report:
    options = ParseContext(config)
    with config.operation("parse", options.diagnostics) as operation:
        return _parse(data, options, operation)


def _parse(data: Source, options: ParseContext, operation: Operation) -> Report:
    config = options.config
    source = OfxPreprocessedFile(
        data,
        strict=options.strict,
        qfx=config.qfx,
        diagnostics=options.diagnostics,
        operation=operation,
    )
    root = parse_tree(source)
    if root.tag != "ofx" or any(n is not root for n in root.iter("ofx")):
        raise ParseError(
            "Expected a single OFX root element", code=ErrorCode.INVALID_ROOT
        )
    if "<INTU." in source.text or (
        not options.strict and re.search(r"<[Ii][Nn][Tt][Uu]\.", source.text)
    ):
        if config.qfx and not options.strict:
            check_compatible_extensions(root, options.diagnostics)
        extensions, detached = isolate(root, options.diagnostics)
    else:
        extensions, detached = (), []
    institution = None
    signons = root.iter("sonrs")
    signon = next(signons, None)
    if next(signons, None) is not None:
        raise ParseError(
            "Ambiguous sign-on response", code=ErrorCode.AMBIGUOUS_STATEMENT
        )
    fi = signon.find("fi") if signon is not None else None
    if fi is None:
        fi = root.find("fi")
    if fi is not None:
        if signon is not None and len(signon.findall("fi")) > 1:
            raise ParseError(
                "Ambiguous financial institution", code=ErrorCode.AMBIGUOUS_ACCOUNT
            )
        if config.qfx or len(fi.findall("fid")) > 1:
            identifier(fi, "fid")
        institution = Institution(
            organization=(fi.findtext("org") or "").strip() or None,
            id=(fi.findtext("fid") or "").strip() or None,
        )
    metadata = remainder(
        root,
        "signonmsgsrsv1",
        "sonrs",
        "signonmsgsrqv1",
        "sonrq",
        "fi",
        "bankmsgsrsv1",
        "creditcardmsgsrsv1",
        "invstmtmsgsrsv1",
        "seclistmsgsrsv1",
        "signupmsgsrsv1",
        "seclist",
        "secinfo",
        "acctinfors",
        *_STATEMENTS,
        *_RESPONSES,
    )
    metadata.extend(n for n in root if n.tag in ("seclistmsgsrsv1", "signupmsgsrsv1"))
    report = retain(
        Report(
            headers=source.headers,
            institution=institution,
            signon=_signon(signon) if signon is not None else None,
            securities=securities(root, options),
        ),
        metadata,
    )
    retain_report(report, options.listing_group, extensions)
    _collect_accounts(root, report, options, Response())
    for account in report.accounts:
        account.institution = institution
    for node, children in detached:
        node.extend(children)
    if not options.strict:
        if config.qfx and not report.qfx.institution_id:
            options.diagnostics.append(MISSING_INSTITUTION)
        diagnose(report, options.diagnostics)
    object.__setattr__(
        report,
        "source",
        SourceInfo(
            format=config.format,
            version=source.headers.version,
            encoding=source.encoding,
            diagnostics=operation.bind(options.diagnostics),
        ),
    )
    return report
