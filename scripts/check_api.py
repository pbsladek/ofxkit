"""Exercise the installed package from a consumer's perspective."""

from collections.abc import Iterator
from copy import replace
from decimal import Decimal
from io import BytesIO, StringIO
from typing import TYPE_CHECKING, assert_type

import ofxkit
from ofxkit.diagnostics import Diagnostic
from ofxkit.models import Account, QfxExtension, QfxMetadata

data = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:UTF-8
CHARSET:NONE
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS>
<DTSERVER>20260102<LANGUAGE>ENG</SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS><CURDEF>USD<BANKACCTFROM><BANKID>123<ACCTID>1<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20260101<DTEND>20260102
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260101<TRNAMT>-1.23<FITID>01</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>10<DTASOF>20260102</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
report = assert_type(ofxkit.loads(data), ofxkit.Report)
assert_type(report.accounts, list[Account])
account = assert_type(report.first_account, Account | None)
assert account is not None
statement = assert_type(
    account.statement, ofxkit.BankStatement | ofxkit.InvestmentStatement | None
)
assert isinstance(statement, ofxkit.BankStatement)
assert_type(statement.balance, Decimal | None)
(entry,) = assert_type(statement.transactions, list[ofxkit.BankTransaction])
assert assert_type(entry.amount, Decimal) == Decimal("-1.23")
assert_type(ofxkit.InvestmentTransaction(type="buymf").total, Decimal | None)
output = BytesIO()
ofxkit.dump(report, output)
assert output.getvalue().decode() == assert_type(ofxkit.dumps(report), str)
assert assert_type(ofxkit.load(output), ofxkit.Report).accounts == report.accounts

qfx_source = data.replace(b"</SONRS>", b"<INTU.BID>001</SONRS>")
qfx_report = ofxkit.loads(qfx_source, format="qfx")
assert_type(qfx_report.diagnostics, tuple[Diagnostic, ...])
metadata = assert_type(qfx_report.qfx, QfxMetadata)
assert_type(metadata.extensions, tuple[QfxExtension, ...])
assert metadata.institution_id == "001"
assert ofxkit.loads(ofxkit.dumps(qfx_report, format="qfx"), format="qfx") == qfx_report

assert_type(
    report.iter_transactions(), Iterator[tuple[Account, ofxkit.BankTransaction]]
)
assert_type(ofxkit.dump_bytes(report), bytes)
assert assert_type(ofxkit.validate(data), ofxkit.ValidationResult).valid
assert isinstance(account, ofxkit.BankAccount)
assert_type(account.statement, ofxkit.BankStatement | None)
document = ofxkit.Editor.loads(qfx_source, format=ofxkit.FileFormat.QFX)
assert document.validate().valid
assert isinstance(
    ofxkit.loads(document.dumps(), format="qfx").accounts[0], ofxkit.BankAccount
)

assert_type(report.source, ofxkit.SourceInfo)
assert_type(report.headers, ofxkit.Headers)
assert_type(account.identity, ofxkit.AccountIdentity)
assert_type(report.bank_accounts, list[ofxkit.BankAccount])
assert_type(statement.find_transactions(fitid="01"), list[ofxkit.BankTransaction])
assert_type(ofxkit.validate_data(data), ofxkit.ValidationResult).raise_for_errors()
assert_type(document.dump_bytes(), bytes)
assert_type(replace(entry, amount=Decimal("1.25")), ofxkit.BankTransaction)
assert ofxkit.validate(replace(qfx_report)).valid

if TYPE_CHECKING:
    # Strict mypy reports an unused ignore if any invalid call becomes accepted.
    replace(entry, ammount=Decimal(1))  # type: ignore[call-arg]
    replace(entry, amount=1.25)  # type: ignore[arg-type]
    replace(ofxkit.InvestmentAccount(), statement=ofxkit.BankStatement())  # type: ignore[arg-type]
    report.diagnostics = ()  # type: ignore[misc]
    report.source = ofxkit.SourceInfo()  # type: ignore[misc]
    ofxkit.dump(report, StringIO())  # type: ignore[arg-type]
    ofxkit.dumps(report, mode="recover")  # type: ignore[arg-type]
    entry.account_to = ofxkit.InvestmentAccount()  # type: ignore[assignment]

failure = ofxkit.validate_data(data.replace(b"-1.23", b"invalid"))
(issue,) = failure.errors
assert (
    assert_type(issue.code, ofxkit.ErrorCode)
    is ofxkit.ErrorCode.INVALID_TRANSACTION_AMOUNT
)
assert (
    assert_type(issue.category, ofxkit.ErrorCategory)
    is ofxkit.ErrorCategory.TRANSACTION
)
assert assert_type(issue.format, ofxkit.FileFormat | None) is ofxkit.FileFormat.OFX
assert assert_type(issue.version, ofxkit.OfxVersion | None) is ofxkit.OfxVersion.V102
assert assert_type(issue.hint, str)
try:
    failure.raise_for_errors()
except ofxkit.OfxError as error:
    assert assert_type(error.code, ofxkit.ErrorCode) is issue.code
    assert assert_type(error.diagnostics, tuple[Diagnostic, ...]) == (issue,)
else:
    raise AssertionError("The invalid amount passed validation")
