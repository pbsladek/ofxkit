from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from unittest import TestCase
from xml.etree.ElementTree import Element

from ofxkit import (
    AccountKind,
    BankAccount,
    BankStatement,
    BankTransaction,
    CreditCardAccount,
    InvestmentStatement,
    InvestmentTransaction,
    ParseError,
    load,
    loads,
)
from ofxkit._codec.dates import parse_date
from ofxkit._codec.reader import OfxFile, OfxPreprocessedFile, parse_tree
from ofxkit._context import ParseContext, ReadOptions
from ofxkit._parser.banking import parse_transaction
from ofxkit.enums import ParseMode

from .support import open_file


def require_tag(data: str, name: str) -> Element:
    tag = parse_tree(OfxPreprocessedFile(data))
    assert tag.tag == name
    return tag


class TestOfxFile(TestCase):
    OfxFileCls: type[OfxFile] = OfxFile

    def assertHeadersTypes(self, headers: dict[str, str | None]) -> None:
        """
        Assert that the headers keys and values have the correct types

        :param headers: headers dict from a OfxFile or OfxPreprocessedFile instance
        """
        for key, value in headers.items():
            self.assertTrue(type(key) is str)
            self.assertIsInstance(value, (str, type(None)))

    def testHeaders(self) -> None:
        expect = {
            "OFXHEADER": "100",
            "DATA": "OFXSGML",
            "VERSION": "102",
            "SECURITY": None,
            "ENCODING": "USASCII",
            "CHARSET": "1252",
            "COMPRESSION": None,
            "OLDFILEUID": None,
            "NEWFILEUID": None,
        }
        with open_file("bank_medium.ofx") as f:
            ofx = load(f)
        self.assertEqual(expect, ofx.headers)

    def testTextFileHandler(self) -> None:
        with (
            open_file("bank_medium.ofx") as fh,
            open_file("bank_medium.ofx", mode="r") as fh_str,
        ):
            ofx_file = self.OfxFileCls(fh)
            headers = ofx_file.headers
            data = ofx_file.text

            self.assertTrue(type(data) is str)
            self.assertHeadersTypes(headers)

            ofx_file = self.OfxFileCls(fh_str)
            headers = ofx_file.headers
            data = ofx_file.text

            self.assertTrue(type(data) is str)
            self.assertHeadersTypes(headers)

    def testTextStartsWithTag(self) -> None:
        with open_file("anzcc.ofx", mode="r") as f:
            ofx = load(f, mode="compatible")
        self.assertEqual(ofx.accounts[0].account_id, "1234123412341234")

    def testUTF8(self) -> None:
        fh = BytesIO(b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:UNICODE
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

""")
        ofx_file = self.OfxFileCls(fh)
        headers = ofx_file.headers
        data = ofx_file.text

        self.assertTrue(type(data) is str)
        self.assertHeadersTypes(headers)

    def testCP1252(self) -> None:
        fh = BytesIO(b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET: 1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE
""")
        ofx_file = self.OfxFileCls(fh)
        headers = ofx_file.headers
        result = ofx_file.text

        self.assertTrue(type(result) is str)
        self.assertHeadersTypes(headers)

    def testUTF8Japanese(self) -> None:
        fh = BytesIO(
            """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:UTF-8
CHARSET:CSUNICODE
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><NAME>東京銀行</NAME></OFX>""".encode()
        )
        ofx_file = self.OfxFileCls(fh)
        headers = ofx_file.headers
        result = ofx_file.text

        self.assertTrue(type(result) is str)
        self.assertHeadersTypes(headers)
        self.assertIn("<NAME>東京銀行</NAME>", result)

    def testBrokenLineEndings(self) -> None:
        fh = BytesIO(b"OFXHEADER:100\rDATA:OFXSGML\r")
        ofx_file = self.OfxFileCls(fh)
        self.assertEqual(len(ofx_file.headers.keys()), 2)


class TestOfxPreprocessedFile(TestOfxFile):
    OfxFileCls = OfxPreprocessedFile

    def testPreprocess(self) -> None:
        fh = BytesIO(b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><DTASOF><![CDATA[></tricky]]><LEAVE ALONE><VAL.UE>a<VAL_UE>b<TE_ST></TE_ST><TE.ST></TE.ST><INVBAL><BALLIST><BAL><NAME>Net<DTASOF>2222</BAL><BAL><NAME>Gross<DTASOF>3333</BAL></BALLIST></INVBAL></OFX>
""")
        expect = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><DTASOF><![CDATA[></tricky]]><LEAVE ALONE></DTASOF><VAL.UE>a</VAL.UE><VAL_UE>b</VAL_UE><TE_ST></TE_ST><TE.ST></TE.ST><INVBAL><BALLIST><BAL><NAME>Net</NAME><DTASOF>2222</DTASOF></BAL><BAL><NAME>Gross</NAME><DTASOF>3333</DTASOF></BAL></BALLIST></INVBAL></OFX>
"""
        ofx_file = OfxPreprocessedFile(fh)
        data = ofx_file.text
        self.assertEqual(data, expect)


class TestParse(TestCase):
    def testEmptyFile(self) -> None:
        fh = BytesIO(b"")
        self.assertRaises(ParseError, load, fh)

    def test_load_restores_the_callers_stream(self) -> None:
        with open_file("bank_medium.ofx") as stream:
            stream.seek(5)
            report = load(stream)
            self.assertFalse(stream.closed)
            self.assertEqual(stream.tell(), 5)
            self.assertEqual(report.diagnostics, ())
            self.assertEqual(report.headers["VERSION"], "102")

    def testThatParseFailsIfNothingToParse(self) -> None:
        self.assertRaises(TypeError, load, None)

    def test_missing_path(self) -> None:
        self.assertRaises(FileNotFoundError, load, "/foo/bar")

    def testThatParseReturnsAResultWithABankAccount(self) -> None:
        with open_file("bank_medium.ofx") as f:
            ofx = load(f)
        (account,) = ofx.accounts
        self.assertIsInstance(account, BankAccount)
        self.assertEqual(ofx.bank_accounts, [account])
        self.assertEqual([owner for owner, _ in ofx.iter_transactions()], [account] * 3)

    def testEverything(self) -> None:
        with open_file("bank_medium.ofx") as f:
            ofx = load(f)
        statement = ofx.accounts[0].statement
        assert isinstance(statement, BankStatement)
        self.assertEqual("12300 000012345678", ofx.accounts[0].account_id)
        assert isinstance(ofx.accounts[0], BankAccount)
        self.assertEqual("160000100", ofx.accounts[0].routing_number)
        self.assertEqual("00", ofx.accounts[0].branch_id)
        self.assertEqual("CHECKING", ofx.accounts[0].account_type)
        self.assertEqual(Decimal("382.34"), statement.balance)
        self.assertEqual(datetime(2009, 5, 23, 12, 20, 17), statement.balance_date)
        self.assertEqual(Decimal("682.34"), statement.available_balance)
        self.assertEqual(
            datetime(2009, 5, 23, 12, 20, 17),
            statement.available_balance_date,
        )
        self.assertEqual(date(2009, 4, 1), statement.start_date)
        self.assertEqual(datetime(2009, 5, 23, 12, 20, 17), statement.end_date)

        self.assertEqual(3, len(statement.transactions))

        transaction = statement.transactions[0]
        self.assertEqual("MCDONALD'S #112", transaction.payee)
        self.assertEqual("pos", transaction.type)
        self.assertEqual(Decimal("-6.60"), transaction.amount)

    def testMultipleAccounts(self) -> None:
        with open_file("multiple_accounts2.ofx") as f:
            ofx = load(f)
        self.assertEqual(2, len(ofx.accounts))
        self.assertEqual("9100", ofx.accounts[0].account_id)
        self.assertEqual("9200", ofx.accounts[1].account_id)
        assert isinstance(ofx.accounts[1], BankAccount)
        assert isinstance(ofx.accounts[0], BankAccount)
        self.assertEqual("123", ofx.accounts[0].routing_number)
        self.assertEqual("123", ofx.accounts[1].routing_number)
        self.assertEqual("CHECKING", ofx.accounts[0].account_type)
        self.assertEqual("SAVINGS", ofx.accounts[1].account_type)


class TestStringToDate(TestCase):
    """Test the string to date parser"""

    def test_bad_format(self) -> None:
        """A poorly formatted string should throw a ValueError"""

        bad_string = "abcdLOL!"
        self.assertRaises(ValueError, parse_date, bad_string)

        bad_but_close_string = "881103"
        self.assertRaises(ValueError, parse_date, bad_but_close_string)

        no_month_string = "19881301"
        self.assertRaises(ValueError, parse_date, no_month_string)

    def test_returns_none(self) -> None:
        self.assertIsNone(parse_date("00000000"))

    def test_parses_correct_time(self) -> None:
        """Test whether it can parse correct time for some valid time fields"""
        self.assertEqual(parse_date("19881201"), date(1988, 12, 1))
        self.assertEqual(parse_date("19881201230100"), datetime(1988, 12, 1, 23, 1))
        self.assertEqual(parse_date("20120229230100"), datetime(2012, 2, 29, 23, 1))

    def test_parses_time_offset(self) -> None:
        """Test that we handle GMT offset"""
        self.assertEqual(
            parse_date("20001201120000 [0:GMT]"),
            datetime(2000, 12, 1, 12, 0, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("19991201120000 [1:ITT]"),
            datetime(1999, 12, 1, 11, 0, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("19881201230100 [-5:EST]"),
            datetime(1988, 12, 2, 4, 1, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("20120229230100 [-6:CAT]"),
            datetime(2012, 3, 1, 5, 1, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("20120412120000 [-5.5:XXX]"),
            datetime(2012, 4, 12, 17, 30, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("20120412120000 [-5:XXX]"),
            datetime(2012, 4, 12, 17, tzinfo=UTC),
        )
        self.assertEqual(
            parse_date("20120922230000 [+9:JST]"),
            datetime(2012, 9, 22, 14, 0, tzinfo=UTC),
        )


class TestParseStmtrs(TestCase):
    input = """
<STMTRS><CURDEF>CAD<BANKACCTFROM><BANKID>160000100<ACCTID>12300 000012345678<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20090401<DTEND>20090523122017
<STMTTRN><TRNTYPE>POS<DTPOSTED>20090401122017.000[-5:EST]<TRNAMT>-6.60<FITID>0000123456782009040100001<NAME>MCDONALD'S #112<MEMO>POS MERCHANDISE;MCDONALD'S #112</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>382.34<DTASOF>20090523122017</LEDGERBAL><AVAILBAL><BALAMT>682.34<DTASOF>20090523122017</AVAILBAL></STMTRS>
    """

    def testThatParseStmtrsReturnsAnAccount(self) -> None:
        account = loads("<OFX>" + self.input + "</OFX>", mode="compatible").accounts[0]
        self.assertEqual("12300 000012345678", account.account_id)
        assert isinstance(account, BankAccount)
        self.assertEqual("160000100", account.routing_number)
        self.assertEqual("CHECKING", account.account_type)

    def testThatReturnedAccountAlsoHasAStatement(self) -> None:
        account = loads("<OFX>" + self.input + "</OFX>", mode="compatible").accounts[0]
        self.assertIsInstance(account.statement, BankStatement)


class TestAccount(TestCase):
    def testThatANewAccountIsValid(self) -> None:
        account = BankAccount()
        self.assertEqual(None, account.account_id)
        self.assertEqual(None, account.routing_number)
        self.assertEqual(None, account.account_type)
        self.assertEqual(None, account.statement)


class TestParseStatement(TestCase):
    def testThatParseStatementReturnsAStatement(self) -> None:
        input = """
<STMTTRNRS>
 <TRNUID>20090523122017
 <STATUS>
  <CODE>0
  <SEVERITY>INFO
  <MESSAGE>OK
 </STATUS>
 <STMTRS>
  <CURDEF>CAD
  <BANKACCTFROM>
   <BANKID>160000100
   <ACCTID>12300 000012345678
   <ACCTTYPE>CHECKING
  </BANKACCTFROM>
  <BANKTRANLIST>
   <DTSTART>20090401
   <DTEND>20090523122017
   <STMTTRN>
    <TRNTYPE>POS
    <DTPOSTED>20090401122017.000[-5:EST]
    <TRNAMT>-6.60
    <FITID>0000123456782009040100001
    <NAME>MCDONALD'S #112
    <MEMO>POS MERCHANDISE;MCDONALD'S #112
   </STMTTRN>
  </BANKTRANLIST>
  <LEDGERBAL>
   <BALAMT>382.34
   <DTASOF>20090523122017
  </LEDGERBAL>
  <AVAILBAL>
   <BALAMT>682.34
   <DTASOF>20090523122017
  </AVAILBAL>
 </STMTRS>
</STMTTRNRS>
        """
        report = loads("<OFX>" + input + "</OFX>", mode="compatible")
        (account,) = report.accounts
        statement = account.statement
        assert isinstance(statement, BankStatement)
        self.assertEqual(account.response.transaction_id, "20090523122017")
        self.assertEqual(date(2009, 4, 1), statement.start_date)
        self.assertEqual(datetime(2009, 5, 23, 12, 20, 17), statement.end_date)
        self.assertEqual(1, len(statement.transactions))
        self.assertEqual(Decimal("382.34"), statement.balance)
        self.assertEqual(datetime(2009, 5, 23, 12, 20, 17), statement.balance_date)
        self.assertEqual(Decimal("682.34"), statement.available_balance)
        self.assertEqual(
            datetime(2009, 5, 23, 12, 20, 17), statement.available_balance_date
        )

    def testThatParseStatementWithBlankDatesReturnsAStatement(self) -> None:
        input = """
<STMTTRNRS>
 <TRNUID>20090523122017
 <STATUS>
  <CODE>0
  <SEVERITY>INFO
  <MESSAGE>OK
 </STATUS>
 <STMTRS>
  <CURDEF>CAD
  <BANKACCTFROM>
   <BANKID>160000100
   <ACCTID>12300 000012345678
   <ACCTTYPE>CHECKING
  </BANKACCTFROM>
  <BANKTRANLIST>
   <DTSTART>00000000
   <DTEND>00000000
   <STMTTRN>
    <TRNTYPE>POS
    <DTPOSTED>20090401122017.000[-5:EST]
    <TRNAMT>-6.60
    <FITID>0000123456782009040100001
    <NAME>MCDONALD'S #112
    <MEMO>POS MERCHANDISE;MCDONALD'S #112
   </STMTTRN>
  </BANKTRANLIST>
  <LEDGERBAL>
   <BALAMT>382.34
   <DTASOF>20090523122017
  </LEDGERBAL>
  <AVAILBAL>
   <BALAMT>682.34
   <DTASOF>20090523122017
  </AVAILBAL>
 </STMTRS>
</STMTTRNRS>
        """
        report = loads("<OFX>" + input + "</OFX>", mode="compatible")
        (account,) = report.accounts
        statement = account.statement
        assert isinstance(statement, BankStatement)
        self.assertEqual(account.response.transaction_id, "20090523122017")
        self.assertEqual(None, statement.start_date)
        self.assertEqual(None, statement.end_date)
        self.assertEqual(1, len(statement.transactions))
        self.assertEqual(Decimal("382.34"), statement.balance)
        self.assertEqual(datetime(2009, 5, 23, 12, 20, 17), statement.balance_date)
        self.assertEqual(Decimal("682.34"), statement.available_balance)
        self.assertEqual(
            datetime(2009, 5, 23, 12, 20, 17), statement.available_balance_date
        )


class TestStatement(TestCase):
    def testThatANewStatementIsValid(self) -> None:
        statement = BankStatement()
        self.assertIsNone(statement.start_date)
        self.assertIsNone(statement.end_date)
        self.assertEqual(0, len(statement.transactions))


class TestParseTransaction(TestCase):
    def testThatParseTransactionReturnsATransaction(self) -> None:
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTUSER>20090131
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>-6.60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual("pos", transaction.type)
        self.assertEqual(
            datetime(2009, 4, 1, 12, 20, 17, tzinfo=timezone(timedelta(hours=-5))),
            transaction.posted_date,
        )
        self.assertEqual(date(2009, 1, 31), transaction.user_date)
        self.assertEqual(Decimal("-6.60"), transaction.amount)
        self.assertEqual("0000123456782009040100001", transaction.fitid)
        self.assertEqual("MCDONALD'S #112", transaction.payee)
        self.assertEqual("POS MERCHANDISE;MCDONALD'S #112", transaction.memo)

    def testThatParseTransactionWithFieldCheckNum(self) -> None:
        input = """
<STMTTRN>
 <TRNTYPE>DEP
 <DTPOSTED>20130306
 <TRNAMT>1000.00
 <FITID>2013030601009100
 <CHECKNUM>700
 <MEMO>DEPOSITO ONLINE
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual("700", transaction.check_number)

    def testThatParseTransactionWithCommaAsDecimalPoint(self) -> None:
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>-1006,60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual(Decimal("-1006.60"), transaction.amount)

    def testThatParseTransactionWithCommaAsDecimalPointAndDotAsSeparator(self) -> None:
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>-1.006,60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual(Decimal("-1006.60"), transaction.amount)

    def testThatParseTransactionWithDotAsDecimalPointAndCommaAsSeparator(self) -> None:
        "The exact opposite of the previous test.  Why are numbers so hard?"
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>-1,006.60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual(Decimal("-1006.60"), transaction.amount)

    def testThatParseTransactionWithLeadingPlusSign(self) -> None:
        "Parse numbers with a leading '+' sign."
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>+1,006.60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual(Decimal("1006.60"), transaction.amount)

    def testThatParseTransactionWithSpaces(self) -> None:
        "Parse numbers with a space separating the thousands."
        input = """
<STMTTRN>
 <TRNTYPE>POS
 <DTPOSTED>20090401122017.000[-5:EST]
 <TRNAMT>+1 006,60
 <FITID>0000123456782009040100001
 <NAME>MCDONALD'S #112
 <MEMO>POS MERCHANDISE;MCDONALD'S #112
</STMTTRN>
"""
        transaction = parse_transaction(
            require_tag(input, "stmttrn"),
            ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
        )
        self.assertEqual(Decimal("1006.60"), transaction.amount)

    def test_null_transaction_is_not_zero(self) -> None:
        input_template = """
<STMTTRN>
 <TRNTYPE>DEP
 <DTPOSTED>20130306
 <TRNAMT>{amount}
 <FITID>2013030601009100
 <CHECKNUM>700
 <MEMO>DEPOSITO ONLINE
</STMTTRN>
"""
        for amount in ("null", "-null"):
            input = input_template.format(amount=amount)

            with self.assertRaises(ParseError):
                parse_transaction(
                    require_tag(input, "stmttrn"),
                    ParseContext(ReadOptions(mode=ParseMode.COMPATIBLE)),
                )


class TestTransaction(TestCase):
    def test_required_transaction_fields(self) -> None:
        self.assertRaises(TypeError, BankTransaction)
        t = BankTransaction(
            fitid="01", type="debit", posted_date=None, amount=Decimal(0)
        )
        self.assertIsNone(t.payee)
        self.assertIsNone(t.memo)
        self.assertIsNone(t.check_number)
        self.assertEqual(t.amount, Decimal(0))


class TestInvestmentAccount(TestCase):
    sample = """
<?xml version="1.0" encoding="UTF-8" ?>
<?OFX OFXHEADER="200" VERSION="200" SECURITY="NONE"
  OLDFILEUID="NONE" NEWFILEUID="NONE" ?>
<OFX>
 <INVSTMTMSGSRSV1>
  <INVSTMTTRNRS>
   <TRNUID>38737714201101012011062420110624</TRNUID>
   <STATUS>
    <CODE>0</CODE>
    <SEVERITY>INFO</SEVERITY>
   </STATUS>
   <INVSTMTRS>
   </INVSTMTRS>
  </INVSTMTTRNRS>
 </INVSTMTMSGSRSV1>
</OFX>
"""

    def testThatParseCanCreateAnInvestmentAccount(self) -> None:
        report = load(BytesIO(self.sample.encode()), mode="compatible")
        self.assertIsInstance(report.accounts[0].statement, InvestmentStatement)


class TestVanguardInvestmentStatement(TestCase):
    def testForUnclosedTags(self) -> None:
        with open_file("vanguard.ofx") as f:
            ofx = load(f, mode="compatible")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertTrue(ofx.first_account is ofx.accounts[0])
        self.assertEqual(len(statement.transactions), 1)
        trade = statement.transactions[0]
        assert isinstance(trade, InvestmentTransaction)
        self.assertEqual(trade.fitid, "01234567890.0123.07152011.0")
        self.assertEqual(trade.trade_date, datetime(2011, 7, 15, 21, tzinfo=UTC))
        self.assertEqual(trade.settlement_date, datetime(2011, 7, 15, 21, tzinfo=UTC))
        self.assertEqual(len(statement.positions), 2)
        self.assertEqual(statement.positions[0].units, Decimal("102.0"))

    def testSecurityListSuccess(self) -> None:
        with open_file("vanguard.ofx") as f:
            ofx = load(f, mode="compatible")
        self.assertEqual(len(ofx.securities), 2)


class TestVanguard401kStatement(TestCase):
    def testReadTransfer(self) -> None:
        with open_file("vanguard401k.ofx") as f:
            ofx = load(f, mode="compatible")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertTrue(ofx.first_account is ofx.accounts[0])
        self.assertEqual(len(statement.transactions), 5)
        transfer = statement.transactions[-1]
        assert isinstance(transfer, InvestmentTransaction)
        self.assertEqual(transfer.fitid, "1234567890123456795AAA")
        self.assertEqual("transfer", transfer.type)
        self.assertEqual(transfer.source_401k, "MATCH")


class TestTiaaCrefStatement(TestCase):
    def testReadAccount(self) -> None:
        with open_file("tiaacref.ofx") as f:
            ofx = load(f)
        self.assertTrue(ofx.first_account is ofx.accounts[0])
        self.assertEqual(ofx.accounts[0].account_id, "111A1111 22B222 33C333")
        self.assertTrue(isinstance(ofx.accounts[0].kind, AccountKind))
        self.assertEqual(ofx.accounts[0].kind, AccountKind.INVESTMENT)

    def testReadTransfer(self) -> None:
        with open_file("tiaacref.ofx") as f:
            ofx = load(f, mode="compatible")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertTrue(ofx.first_account is ofx.accounts[0])
        self.assertEqual(len(statement.transactions), 1)
        self.assertEqual(
            statement.transactions[-1].fitid,
            "TIAA#20170307160000.000[-4:EDT]160000.000[-4:EDT]",
        )
        self.assertEqual("transfer", statement.transactions[-1].type)

    def testReadPositions(self) -> None:
        with open_file("tiaacref.ofx") as f:
            ofx = load(f)
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertTrue(ofx.first_account is ofx.accounts[0])
        expected_positions = [
            {
                "security": "222222126",
                "units": Decimal("13.0763"),
                "unit_price": Decimal("1.0000"),
                "market_value": Decimal("13.0763"),
            },
            {
                "security": "222222217",
                "units": Decimal("1.0000"),
                "unit_price": Decimal("25.5785"),
                "market_value": Decimal("25.5785"),
            },
            {
                "security": "222222233",
                "units": Decimal("8.7605"),
                "unit_price": Decimal("12.4823"),
                "market_value": Decimal("109.3512"),
            },
            {
                "security": "222222258",
                "units": Decimal("339.2012"),
                "unit_price": Decimal("12.3456"),
                "market_value": Decimal("4187.6423"),
            },
            {
                "security": "111111111",
                "units": Decimal("543.71"),
                "unit_price": Decimal(1),
                "market_value": Decimal("543.71"),
            },
            {
                "security": "333333200",
                "units": Decimal("2.00"),
                "unit_price": Decimal("10.00"),
                "market_value": Decimal("20.00"),
            },
        ]
        self.assertEqual(len(statement.positions), len(expected_positions))
        for pos, expected_pos in zip(
            statement.positions, expected_positions, strict=True
        ):
            assert pos.security_id is not None
            self.assertEqual(pos.security_id.value, expected_pos["security"])
            self.assertEqual(pos.units, expected_pos["units"])
            self.assertEqual(pos.unit_price, expected_pos["unit_price"])
            self.assertEqual(pos.market_value, expected_pos["market_value"])


class TestFidelityInvestmentStatement(TestCase):
    def testForUnclosedTags(self) -> None:
        with open_file("fidelity.ofx") as f:
            ofx = load(f, mode="compatible")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertEqual(len(statement.positions), 6)
        self.assertEqual(statement.positions[0].units, Decimal("128.0"))
        self.assertEqual(statement.positions[0].market_value, Decimal("5231.36"))

    def testSecurityListSuccess(self) -> None:
        with open_file("fidelity.ofx") as f:
            ofx = load(f, mode="compatible")
        self.assertEqual(len(ofx.securities), 7)

    def testBalanceList(self) -> None:
        with open_file("fidelity.ofx") as f:
            ofx = load(f)
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        self.assertEqual(len(statement.balances), 18)
        self.assertEqual(statement.balances[0].name, "Networth")
        self.assertEqual(
            statement.balances[0].description,
            "The net market value of all long and short positions in the account",
        )
        self.assertEqual(statement.balances[0].value, Decimal("32993.79"))
        self.assertEqual(statement.available_cash, Decimal("18073.98"))
        self.assertEqual(statement.margin_balance, Decimal(0))
        self.assertEqual(statement.short_balance, Decimal(0))
        self.assertEqual(statement.buy_power, Decimal(0))


class TestFidelitySavingsStatement(TestCase):
    def testSTMTTRNInInvestmentBank(self) -> None:
        with open_file("fidelity-savings.ofx") as f:
            ofx = load(f, mode="compatible")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)

        self.assertEqual(len(statement.transactions), 4)

        tx = statement.transactions[0]
        assert isinstance(tx, BankTransaction)
        self.assertEqual("check", tx.type)
        self.assertEqual(
            datetime(2012, 7, 20, 0, 0, 0, tzinfo=timezone(timedelta(hours=-4))),
            tx.posted_date,
        )
        self.assertEqual(Decimal("-1500.00"), tx.amount)
        self.assertEqual("X0000000000000000000001", tx.fitid)
        self.assertEqual("Check Paid #0000001001", tx.payee)
        self.assertEqual("Check Paid #0000001001", tx.memo)

        tx = statement.transactions[1]
        assert isinstance(tx, BankTransaction)
        self.assertEqual("dep", tx.type)
        self.assertEqual(
            datetime(2012, 7, 27, 0, 0, 0, tzinfo=timezone(timedelta(hours=-4))),
            tx.posted_date,
        )
        self.assertEqual(Decimal("115.8331"), tx.amount)
        self.assertEqual("X0000000000000000000002", tx.fitid)
        self.assertEqual("TRANSFERRED FROM     VS X10-08144", tx.payee)
        self.assertEqual("TRANSFERRED FROM     VS X10-08144-1", tx.memo)


class Test401InvestmentStatement(TestCase):
    def testTransferAggregate(self) -> None:
        with open_file("investment_401k.ofx") as f:
            ofx = load(f)
        statement = ofx.accounts[0].statement
        assert isinstance(statement, InvestmentStatement)
        expected_txns = [
            {
                "id": "1",
                "type": "buymf",
                "units": Decimal("8.846699"),
                "unit_price": Decimal("22.2908"),
                "total": Decimal("-197.2"),
                "security": "FOO",
                "tferaction": None,
            },
            {
                "id": "2",
                "type": "transfer",
                "units": Decimal("6.800992"),
                "unit_price": Decimal("29.214856"),
                "total": None,
                "security": "BAR",
                "tferaction": "IN",
            },
            {
                "id": "3",
                "type": "transfer",
                "units": Decimal("-9.060702"),
                "unit_price": Decimal("21.928764"),
                "total": None,
                "security": "BAZ",
                "tferaction": "OUT",
            },
        ]
        for txn, expected_txn in zip(
            statement.transactions, expected_txns, strict=True
        ):
            assert isinstance(txn, InvestmentTransaction)
            self.assertEqual(txn.fitid, expected_txn["id"])
            self.assertEqual(txn.type, expected_txn["type"])
            self.assertEqual(txn.units, expected_txn["units"])
            self.assertEqual(txn.unit_price, expected_txn["unit_price"])
            self.assertEqual(txn.total, expected_txn["total"])
            assert txn.security_id is not None
            self.assertEqual(txn.security_id.value, expected_txn["security"])
            self.assertEqual(txn.transfer_action, expected_txn["tferaction"])

        expected_positions = [
            {
                "security": "FOO",
                "units": Decimal("17.604312"),
                "unit_price": Decimal("22.517211"),
                "market_value": Decimal("396.4"),
            },
            {
                "security": "BAR",
                "units": Decimal("13.550983"),
                "unit_price": Decimal("29.214855"),
                "market_value": Decimal("395.89"),
            },
            {
                "security": "BAZ",
                "units": Decimal("0.0"),
                "unit_price": Decimal("0.0"),
                "market_value": Decimal("0.0"),
            },
        ]
        for pos, expected_pos in zip(
            statement.positions, expected_positions, strict=True
        ):
            assert pos.security_id is not None
            self.assertEqual(pos.security_id.value, expected_pos["security"])
            self.assertEqual(pos.units, expected_pos["units"])
            self.assertEqual(pos.unit_price, expected_pos["unit_price"])
            self.assertEqual(pos.market_value, expected_pos["market_value"])


class TestEmptyTagsOFXv102(TestCase):
    """Test an OFX v1.02 file with the following empty fields:
    * STMTRS.BANKACCTFROM.BRANCHID (optional according to spec)
    * STMTRS.BANKACCTFROM.ACCTTYPE (mandatory)
    * STMTRS.CURDEF (mandatory)
    * STMTRS.BANKTRANLIST.STMTTRN.FITID
    * STMTRS.BANKTRANLIST.STMTTRN.NAME
    * STMTRS.BANKTRANLIST.STMTTRN.REFNUM (optional)
    * STMTRS.BANKTRANLIST.STMTTRN.CHECKNUM (optional)
    This file is from Newcastle Permanent in Australia
    """

    def testEmptyAccountTags(self) -> None:
        with open_file("ofx-v102-empty-tags.ofx") as f:
            ofx = load(f, mode="recover")

            account = ofx.accounts[0]

            # Verify empty tags have empty values
            assert isinstance(account, BankAccount)
            self.assertEqual(account.branch_id, None)
            self.assertEqual(account.account_type, None)
            assert isinstance(account.statement, BankStatement)
            self.assertIsNone(account.statement.currency)

            # Verify non-empty tags are processed
            self.assertEqual(account.account_id, "12345678")
            # Bank-generated OFX uses org name in bankid field
            self.assertEqual(account.routing_number, "NPBS")

    def test_missing_transaction_identifier(self) -> None:
        with open_file("ofx-v102-empty-tags.ofx") as f:
            ofx = load(f, mode="recover")

        assert isinstance(ofx.accounts[0].statement, BankStatement)
        self.assertEqual(
            [
                (d.tag, d.code)
                for d in ofx.diagnostics
                if d.action == "repaired" and d.tag
            ],
            [("CURDEF", "EMPTY_FIELD"), ("BALAMT", "INVALID_DECIMAL")],
        )
        (issue,) = [d for d in ofx.diagnostics if d.action == "discarded"]
        self.assertEqual(
            (issue.path, issue.entry_index, issue.message),
            (("STMTTRN", "FITID"), 0, "Missing FIT id"),
        )
        self.assertEqual(ofx.accounts[0].statement.transactions, [])


class TestSuncorpBankStatement(TestCase):
    def testCDATATransactions(self) -> None:
        with open_file("suncorp.ofx") as f:
            ofx = load(f, mode="compatible")
        accounts = ofx.accounts
        self.assertEqual(len(accounts), 1)
        account = accounts[0]
        assert isinstance(account.statement, BankStatement)
        transactions = account.statement.transactions
        self.assertEqual(len(transactions), 1)
        transaction = transactions[0]
        self.assertEqual(transaction.payee, "EFTPOS WDL HANDYWAY ALDI STORE")
        self.assertEqual(
            transaction.memo, "EFTPOS WDL HANDYWAY ALDI STORE   GEELONG WEST VICAU"
        )
        self.assertEqual(transaction.amount, Decimal("-16.85"))


class TestTDAmeritrade(TestCase):
    def testPositions(self) -> None:
        with open_file("td_ameritrade.ofx") as f:
            ofx = load(f)
        account = ofx.accounts[0]
        statement = account.statement
        assert isinstance(statement, InvestmentStatement)
        positions = statement.positions
        self.assertEqual(len(positions), 2)

        expected_positions = [
            {
                "security": "023135106",
                "units": Decimal(1),
                "unit_price": Decimal(1000),
                "market_value": Decimal(1000),
            },
            {
                "security": "912810RW0",
                "units": Decimal(1000),
                "unit_price": Decimal(100),
                "market_value": Decimal(1000),
            },
        ]
        for pos, expected_pos in zip(positions, expected_positions, strict=True):
            assert pos.security_id is not None
            self.assertEqual(pos.security_id.value, expected_pos["security"])
            self.assertEqual(pos.units, expected_pos["units"])
            self.assertEqual(pos.unit_price, expected_pos["unit_price"])
            self.assertEqual(pos.market_value, expected_pos["market_value"])

        expected_securities = [
            {
                "uniqueid": "023135106",
                "ticker": "AMZN",
                "name": "Amazon.com, Inc. - Common Stock",
            },
            {
                "uniqueid": "912810RW0",
                "ticker": "912810RW0",
                "name": "US Treasury 2047",
            },
        ]
        for sec, expected_sec in zip(ofx.securities, expected_securities, strict=True):
            self.assertEqual(sec.id.value, expected_sec["uniqueid"])
            self.assertEqual(sec.ticker, expected_sec["ticker"])
            self.assertEqual(sec.name, expected_sec["name"])


class TestAccountInfoAggregation(TestCase):
    def testForFourAccounts(self) -> None:
        with open_file("account_listing_aggregation.ofx") as f:
            ofx = load(f)
        self.assertEqual(len(ofx.accounts), 4)
        assert ofx.institution is not None
        self.assertEqual(ofx.institution.organization, "USAA")
        assert all(account.statement is None for account in ofx.accounts)

        # first account
        account = ofx.accounts[0]
        assert isinstance(account, BankAccount)
        self.assertEqual(account.account_type, "SAVINGS")
        self.assertEqual(account.description, "USAA SAVINGS")
        self.assertEqual(account.account_id, "0000000001")
        self.assertEqual(account.routing_number, "314074269")

        # second
        account = ofx.accounts[1]
        assert isinstance(account, BankAccount)
        self.assertEqual(account.account_type, "CHECKING")
        self.assertEqual(account.description, "FOUR STAR CHECKING")
        self.assertEqual(account.account_id, "0000000002")
        self.assertEqual(account.routing_number, "314074269")

        # third
        account = ofx.accounts[2]
        assert isinstance(account, BankAccount)
        self.assertEqual(account.account_type, "CREDITLINE")
        self.assertEqual(account.description, "LINE OF CREDIT")
        self.assertEqual(account.account_id, "00000000000003")
        self.assertEqual(account.routing_number, "314074269")

        # fourth
        account = ofx.accounts[3]
        assert isinstance(account, CreditCardAccount)
        assert not hasattr(account, "account_type")
        self.assertEqual(account.description, "MY CREDIT CARD")
        self.assertEqual(account.account_id, "4111111111111111")


class TestGracefulFailures(TestCase):
    """Check recovered entries and diagnostics."""

    def testDateFieldMissing(self) -> None:
        """The test file contains three transactions in a single
        statement.

        They fail due to:
        1) No date
        2) Empty date
        3) Invalid date
        """
        with open_file("fail_nice/date_missing.ofx") as f:
            ofx = load(f, mode="recover")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, BankStatement)
        self.assertEqual(len(statement.transactions), 0)
        self.assertEqual(ofx.discarded_count, 3)
        self.assertEqual(
            sum(d.action == "repaired" and d.tag is not None for d in ofx.diagnostics),
            0,
        )

        # Test that it raises an error otherwise.
        with open_file("fail_nice/date_missing.ofx") as f:
            self.assertRaisesRegex(
                ParseError, "Missing Transaction Date", load, f, mode="compatible"
            )

    def testDecimalConversionError(self) -> None:
        """The test file contains a transaction that has a poorly formatted
        decimal number ($20). Test that we catch this.
        """
        with open_file("fail_nice/decimal_error.ofx") as f:
            ofx = load(f, mode="recover")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, BankStatement)
        self.assertEqual(len(statement.transactions), 0)
        self.assertEqual(ofx.discarded_count, 1)

        # Test that it raises an error otherwise.
        with open_file("fail_nice/decimal_error.ofx") as f:
            self.assertRaisesRegex(
                ParseError, "Invalid Transaction Amount", load, f, mode="compatible"
            )

    def testEmptyBalance(self) -> None:
        """The test file contains empty or blank strings in the balance
        fields. Fail nicely on those.
        """
        with open_file("fail_nice/empty_balance.ofx") as f:
            ofx = load(f, mode="recover")
        statement = ofx.accounts[0].statement
        assert isinstance(statement, BankStatement)
        self.assertEqual(len(statement.transactions), 1)
        self.assertEqual(ofx.discarded_count, 0)
        self.assertIsNone(statement.balance)
        self.assertIsNone(statement.available_balance)

        # Test that it raises an error otherwise.
        with open_file("fail_nice/empty_balance.ofx") as f:
            self.assertRaisesRegex(
                ParseError, "Invalid balamt amount", load, f, mode="compatible"
            )

    def testErrorInTransactionList(self) -> None:
        """There is an error in the transaction list."""
        with open_file("error_message.ofx") as f:
            ofx = load(f)
        (response,) = ofx.unmatched_responses
        assert response.status is not None
        self.assertEqual(response.status.code, 2000)
        self.assertEqual(response.status.severity, "ERROR")
        self.assertEqual(response.status.message, "General Server Error")


class TestParseSonrs(TestCase):
    def testSuccess(self) -> None:
        with open_file("signon_success.ofx") as f:
            ofx = load(f)
        assert ofx.signon is not None
        self.assertTrue(ofx.signon.status.success)
        self.assertEqual(ofx.signon.status.code, 0)
        self.assertEqual(ofx.signon.status.severity, "INFO")
        self.assertEqual(ofx.signon.status.message, "Login successful")

        with open_file("signon_success_no_message.ofx") as f:
            ofx = load(f)
        assert ofx.signon is not None
        self.assertTrue(ofx.signon.status.success)
        self.assertEqual(ofx.signon.status.code, 0)
        self.assertEqual(ofx.signon.status.severity, "INFO")
        self.assertEqual(ofx.signon.status.message, None)

    def testFailure(self) -> None:
        with open_file("signon_fail.ofx") as f:
            ofx = load(f)
        assert ofx.signon is not None
        self.assertFalse(ofx.signon.status.success)
        self.assertEqual(ofx.signon.status.code, 15500)
        self.assertEqual(ofx.signon.status.severity, "ERROR")
        self.assertEqual(
            ofx.signon.status.message,
            "Your request could not be processed because you supplied an invalid identification code or your password was incorrect",
        )


if __name__ == "__main__":
    import unittest

    unittest.main()
