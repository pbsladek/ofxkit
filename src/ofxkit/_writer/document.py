from dataclasses import replace
from itertools import groupby
from xml.etree.ElementTree import Element

from .._context import WriteOptions
from .._output import checked_output, document_header
from .._qfx import check_institution
from ..enums import OfxVersion
from ..exceptions import SerializationError, ValidationError
from ..models import (
    Account,
    Report,
    Status,
    UnmatchedResponse,
)
from .banking import _MESSAGES, _SERVICES, BankingWriter
from .investment import securities
from .wire import child, render


class _Writer(BankingWriter):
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

    def listings(
        self, report: Report, accounts: dict[int, list[Account]]
    ) -> Element | None:
        source = child(report._source, "signupmsgsrsv1")
        if source is None:
            return None
        group = Element("SIGNUPMSGSRSV1")
        slot = 0
        for response in source:
            original = response.find("acctinfors")
            if original is None:
                group.append(response)
                continue
            records = self.node("ACCTINFORS", original, ("acctinfo",))
            for info in original.findall("acctinfo"):
                services = []
                descriptions = set()
                service_tags = []
                for item in info:
                    if not item.tag.endswith("acctinfo"):
                        continue
                    service_tags.append(item.tag)
                    if item.tag not in _SERVICES:
                        services.append(item)
                        continue
                    group_accounts = accounts.pop(slot, [])
                    slot += 1
                    for account in group_accounts:
                        if (
                            account.response._source is None
                            or account.response._source.tag != item.tag
                        ):
                            raise SerializationError("Mismatched listing service")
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
                    tuple(service_tags),
                    DESC=next(iter(descriptions), info.findtext("desc")),
                )
                record.extend(services)
                if services:
                    records.append(record)
            group.append(self.node("ACCTINFOTRNRS", response, ACCTINFORS=records))
        return group

    def document(self, report: Report) -> Element:
        accounts: dict[int, list[Account]] = {}
        records: list[Account | UnmatchedResponse] = []
        for account in report.accounts:
            listing = account.response._listing
            if listing is None:
                records.append(account)
            elif account.statement is not None:
                raise SerializationError("Account listing cannot contain a statement")
            else:
                group, slot = listing
                if group is not report._listing_group:
                    raise SerializationError("Missing account listing response")
                accounts.setdefault(slot, []).append(account)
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
                response = (
                    record.response
                    if not isinstance(record, UnmatchedResponse)
                    else record
                )
                try:
                    statement = (
                        None
                        if isinstance(record, UnmatchedResponse)
                        else self.statement(record)
                    )
                except SerializationError as error:
                    index = next(
                        i
                        for i, account in enumerate(report.accounts)
                        if account is record
                    )
                    error.diagnostics = tuple(
                        replace(d, account_index=index) for d in error.diagnostics
                    )
                    raise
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


def serialize(report: Report, tabs: int, *, config: WriteOptions) -> str:
    strict = config.strict
    header, xml = document_header(report.headers, strict)
    version = report.headers.get("VERSION") or "102"
    if not strict and version not in OfxVersion:
        version = "230" if xml else "102"
    root = _Writer(version, strict).document(report)
    if config.qfx and not strict:
        check_institution(root)
    body = render(root, tabs, xml, strict and xml)
    del root
    try:
        return checked_output(header + "\r\n" + body, config)
    except ValidationError as error:
        if error.diagnostics:
            # Export groups listings and sorts statements by kind. Expose the caller's indices.
            listings = sorted(
                (a.response._listing[1], i)
                for i, a in enumerate(report.accounts)
                if a.response._listing is not None
            )
            statements = sorted(
                (a.kind, i)
                for i, a in enumerate(report.accounts)
                if a.response._listing is None
            )
            indices = [i for _, i in listings] + [i for _, i in statements]
            error.diagnostics = tuple(
                replace(d, account_index=indices[d.account_index])
                if d.account_index is not None and d.account_index < len(indices)
                else d
                for d in error.diagnostics
            )
        raise
