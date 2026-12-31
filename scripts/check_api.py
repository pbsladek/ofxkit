"""Exercise the installed package from a consumer's perspective."""

from decimal import Decimal
from io import BytesIO
from typing import assert_type

import ofxkit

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
assert_type(report.accounts, list[ofxkit.Account])
account = assert_type(report.first_account, ofxkit.Account | None)
assert account is not None
statement = assert_type(
    account.statement, ofxkit.Statement | ofxkit.InvestmentStatement | None
)
assert isinstance(statement, ofxkit.Statement)
assert_type(statement.balance, Decimal | None)
(entry,) = assert_type(statement.transactions, list[ofxkit.Transaction])
assert assert_type(entry.amount, Decimal) == Decimal("-1.23")
assert_type(
    ofxkit.InvestmentTransaction(transaction_type="buymf").total, Decimal | None
)
output = BytesIO()
ofxkit.dump(report, output)
assert output.getvalue().decode() == assert_type(ofxkit.dumps(report), str)
assert assert_type(ofxkit.load(output), ofxkit.Report).accounts == report.accounts

qfx_source = data.replace(b"</SONRS>", b"<INTU.BID>001</SONRS>")
qfx_report = ofxkit.loads(qfx_source, profile="qfx")
assert_type(qfx_report.diagnostics, list[ofxkit.Issue])
metadata = assert_type(qfx_report.qfx, ofxkit.QfxMetadata)
assert_type(metadata.extensions, tuple[ofxkit.QfxExtension, ...])
assert metadata.institution_id == "001"
assert (
    ofxkit.loads(ofxkit.dumps(qfx_report, profile="qfx"), profile="qfx") == qfx_report
)
