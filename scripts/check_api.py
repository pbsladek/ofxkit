"""Exercise the installed package from a consumer's perspective."""

from decimal import Decimal
from io import BytesIO
from typing import assert_type

import ofxkit

data = b"<OFX><STMTRS><BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260101<TRNAMT>-1.23<FITID>01</STMTTRN></BANKTRANLIST></STMTRS></OFX>"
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
