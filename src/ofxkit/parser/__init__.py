import re
from dataclasses import replace
from xml.etree.ElementTree import Element

from ..exceptions import ParseError
from ..models import (
    Account,
    AccountType,
    Institution,
    Issue,
    Report,
    Response,
    Signon,
    Status,
    UnmatchedResponse,
)
from .bank import parse_statement
from .investment import POSITIONS, parse_investment, securities
from .qfx import identifier, isolate
from .reader import OfxPreprocessedFile, Source, parse_tree
from .values import Options, first, remainder, text, value_of

_STATEMENTS = {
    "stmtrs": AccountType.BANK,
    "ccstmtrs": AccountType.CREDIT_CARD,
    "invstmtrs": AccountType.INVESTMENT,
}
_RESPONSES = {
    "stmttrnrs": "stmtrs",
    "ccstmttrnrs": "ccstmtrs",
    "invstmttrnrs": "invstmtrs",
}
_LISTINGS = {
    "bankacctinfo": AccountType.BANK,
    "ccacctinfo": AccountType.CREDIT_CARD,
    "invacctinfo": AccountType.INVESTMENT,
}


def _status(node: Element) -> Status:
    try:
        code = int(text(node, "code") or "")
    except ValueError as error:
        raise ParseError("Invalid status code") from error
    return Status(
        _source=node if node.tag == "status" else None,
        code=code,
        severity=text(node, "severity"),
        message=text(node, "message") or text(node, "message2"),
    )


def _response(node: Element) -> Response:
    status = node.find("status")
    return Response(
        _source=remainder(node, *_STATEMENTS),
        transaction_id=text(node, "trnuid"),
        status=_status(status) if status is not None else None,
    )


def _signon(node: Element) -> Signon:
    status = node.find("status")
    return Signon(
        _source=remainder(
            node, "userkey", "tskeyexpire", "sesscookie", "accesskey", "userpass"
        ),
        status=_status(status if status is not None else node),
        server_time=text(node, "dtserver"),
        language=text(node, "language"),
        profile_updated=text(node, "dtprofup"),
        intuit_id=identifier(node, "intu.bid"),
        intuit_user_id=identifier(node, "intu.userid"),
    )


def _investment_field(
    source: Element, name: str, options: Options, warnings: list[str]
) -> str | None:
    if (field := source.find(name)) is not None:
        if value := value_of(field):
            return value
        options.warn(warnings, f"Empty {name}")
    return None


def _account(
    node: Element, options: Options, response: Response, description: str | None = None
) -> Account:
    listing = node.tag in _LISTINGS
    kind = _LISTINGS[node.tag] if listing else _STATEMENTS[node.tag]
    if kind == AccountType.INVESTMENT:
        source = node.find("invacctfrom")
        if source is None:
            source = node
        warnings: list[str] = []
        return Account(
            _source=node if listing else source if source is not node else None,
            kind=kind,
            response=response,
            description=description,
            account_id=_investment_field(source, "acctid", options, warnings),
            broker_id=_investment_field(source, "brokerid", options, warnings),
            statement=None if listing else parse_investment(node, options),
            warnings=warnings,
        )
    source = next(
        (child for child in node if child.tag in ("bankacctfrom", "ccacctfrom")),
        node,
    )

    def field(name: str) -> str | None:
        item = source.find(name)
        return (value_of(item) or None) if item is not None else None

    return Account(
        _source=node if listing else source if source is not node else None,
        kind=kind,
        response=response,
        description=description,
        account_id=field("acctid"),
        routing_number=field("bankid"),
        branch_id=field("branchid"),
        account_type=field("accttype") or field("accttype2"),
        account_key=field("acctkey"),
        statement=None if listing else parse_statement(node, options),
    )


def _collect_accounts(
    node: Element, report: Report, options: Options, response: Response
) -> None:
    for child in node:
        if child.tag in _RESPONSES:
            metadata = _response(child)
            name = _RESPONSES[child.tag]
            if first(child, name) is None:
                report.unmatched_responses.append(
                    UnmatchedResponse(
                        _source=metadata._source,
                        kind=_STATEMENTS[name],
                        transaction_id=metadata.transaction_id,
                        status=metadata.status,
                    )
                )
            _collect_accounts(child, report, options, metadata)
        elif child.tag in _STATEMENTS or child.tag == "acctinfo":
            if any(
                n is not child and (n.tag in _STATEMENTS or n.tag == "acctinfo")
                for n in child.iter()
            ):
                raise ParseError("Nested OFX statements")
            if child.tag == "acctinfo":
                description = text(child, "desc")
                report.accounts.extend(
                    _account(info, options, response, description)
                    for info in child
                    if info.tag in _LISTINGS
                )
            else:
                context = (
                    options
                    if options.strict
                    else replace(options, account_index=len(report.accounts))
                )
                report.accounts.append(_account(child, context, response))
        elif len(child):
            _collect_accounts(child, report, options, response)


def parse(data: Source, options: Options) -> Report:
    if options.strict and options.custom_date_format:
        raise ValueError("Custom dates require strict=False")
    source = OfxPreprocessedFile(
        data,
        strict=options.strict,
        qfx=options.profile == "qfx",
        diagnostics=options.diagnostics,
    )
    root = parse_tree(source)
    if root.tag != "ofx" or any(n is not root for n in root.iter("ofx")):
        raise ParseError("Expected a single OFX root element")
    extensions, detached = (
        isolate(root, options.diagnostics)
        if "<INTU." in source.text
        or (not options.strict and re.search(r"<[Ii][Nn][Tt][Uu]\.", source.text))
        else ((), [])
    )
    institution = None
    signons = root.iter("sonrs")
    signon = next(signons, None)
    if next(signons, None) is not None:
        raise ParseError("Ambiguous sign-on response")
    fi = signon.find("fi") if signon is not None else None
    if fi is None:
        fi = root.find("fi")
    if fi is not None:
        if (signon is not None and len(signon.findall("fi")) > 1) or len(
            fi.findall("fid")
        ) > 1:
            raise ParseError("Ambiguous financial institution identifier")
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
    report = Report(
        _source=metadata,
        _extensions=extensions,
        diagnostics=options.diagnostics,
        headers=source.headers,
        institution=institution,
        signon=_signon(signon) if signon is not None else None,
        securities=securities(root, options),
    )
    _collect_accounts(root, report, options, Response())
    for node, children in detached:
        node.extend(children)
    if not options.strict:
        _diagnose(report)
    return report


def _diagnose(report: Report) -> None:
    accounts: dict[tuple[str | None, ...], set[str]] = {}
    for i, account in enumerate(report.accounts):
        statement = account.statement
        if statement is None:
            continue
        key = (
            account.kind,
            account.routing_number,
            account.branch_id,
            account.broker_id,
            account.account_id,
            account.account_type,
        )
        seen = accounts.setdefault(key, set()) if account.account_id else set()
        rejected = {
            item.index
            for item in statement.discarded_entries
            if item.tag not in POSITIONS and item.tag != "stmttrnp"
        }
        index = 0
        for entry in statement.transactions:
            while index in rejected:
                index += 1
            if entry.id:
                if entry.id in seen:
                    report.diagnostics.append(
                        Issue(
                            code="DUPLICATE_FITID",
                            severity="error",
                            account_index=i,
                            index=index,
                        )
                    )
                seen.add(entry.id)
            index += 1
        if statement.warnings or account.warnings:
            report.diagnostics.append(Issue(code="INVALID_FIELD", account_index=i))
