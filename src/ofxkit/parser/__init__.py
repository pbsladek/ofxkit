from typing import BinaryIO, TextIO

from bs4 import Tag

from ..exceptions import ParseError
from ..models import (
    Account,
    AccountType,
    Institution,
    Report,
    Response,
    Signon,
    Status,
    UnmatchedResponse,
)
from .bank import parse_statement
from .investment import parse_investment, securities
from .reader import OfxPreprocessedFile, soup_maker
from .values import Options, text, value_of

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


def _status(node: Tag) -> Status:
    try:
        code = int(text(node, "code") or "")
    except ValueError as error:
        raise ParseError("Invalid status code") from error
    return Status(
        code=code, severity=text(node, "severity"), message=text(node, "message")
    )


def _response(node: Tag | None) -> Response:
    status = node.find("status", recursive=False) if node else None
    return Response(
        transaction_id=text(node, "trnuid"), status=_status(status) if status else None
    )


def _signon(node: Tag) -> Signon:
    return Signon(
        status=_status(node.find("status") or node),
        server_time=text(node, "dtserver"),
        language=text(node, "language"),
        profile_updated=text(node, "dtprofup"),
        intuit_id=text(node, "intu.bid"),
    )


def _investment_field(
    source: Tag, name: str, options: Options, warnings: list[str]
) -> str | None:
    if field := source.find(name, recursive=False):
        if value := value_of(field):
            return value
        options.warn(warnings, f"Empty {name}")
    return None


def _account(node: Tag, options: Options) -> Account | None:
    listing = node.name == "acctinfo"
    if listing:
        info = node.find(list(_LISTINGS))
        if not info:
            return None
        kind = _LISTINGS[info.name]
    else:
        kind = _STATEMENTS[node.name]
    response = _response(node.find_parent(list(_RESPONSES)))
    description = text(node, "desc") if listing else None
    if kind == AccountType.INVESTMENT:
        source = node.find("invacctfrom") or node
        warnings: list[str] = []
        return Account(
            kind=kind,
            response=response,
            description=description,
            account_id=_investment_field(source, "acctid", options, warnings),
            broker_id=_investment_field(source, "brokerid", options, warnings),
            statement=None if listing else parse_investment(node, options),
            warnings=warnings,
        )
    source = node.find(["bankacctfrom", "ccacctfrom"]) or node

    def field(name: str) -> str | None:
        item = source.find(name, recursive=False)
        return (value_of(item) or None) if item else None

    return Account(
        kind=kind,
        response=response,
        description=description,
        account_id=field("acctid"),
        routing_number=field("bankid"),
        branch_id=field("branchid"),
        account_type=field("accttype"),
        statement=None if listing else parse_statement(node, options),
    )


def parse(stream: BinaryIO | TextIO, options: Options) -> Report:
    source = OfxPreprocessedFile(stream)
    root = soup_maker(source.fh).find("ofx")
    if root is None:
        raise ParseError("Missing OFX root element")
    institution = None
    if fi := root.find("fi"):
        institution = Institution(organization=text(fi, "org"), id=text(fi, "fid"))
    signon = root.find("sonrs")
    report = Report(
        headers=source.headers,
        institution=institution,
        signon=_signon(signon) if signon else None,
        securities=securities(root),
    )
    for node in root.find_all([*_STATEMENTS, *_RESPONSES, "acctinfo"]):
        if node.name in _RESPONSES:
            name = _RESPONSES[node.name]
            if not node.find(name):
                response = _response(node)
                report.unmatched_responses.append(
                    UnmatchedResponse(
                        kind=_STATEMENTS[name],
                        transaction_id=response.transaction_id,
                        status=response.status,
                    )
                )
        elif account := _account(node, options):
            report.accounts.append(account)
    return report
