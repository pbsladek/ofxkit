import hashlib
import re
import tomllib
from io import StringIO
from pathlib import Path
from typing import BinaryIO, Literal, TextIO, overload
from xml.etree import ElementTree as ET

from ofxkit._codec.reader import OfxPreprocessedFile
from ofxkit._validation.rules import SGML_KEYS, XML_KEYS

FIXTURES = Path(__file__).parent / "fixtures"
MAX_BYTES = 64 * 1024
MAX_DEPTH = 32


@overload
def open_file(filename: str, mode: Literal["rb"] = "rb") -> BinaryIO: ...
@overload
def open_file(filename: str, mode: Literal["r"]) -> TextIO: ...


def open_file(filename: str, mode: Literal["rb", "r"] = "rb") -> BinaryIO | TextIO:
    path = FIXTURES / filename
    return path.open("rb") if mode == "rb" else path.open("r", encoding="utf-8")


def _check_characters(text: str) -> None:
    if any(not c.isprintable() and c not in "\r\n\t" for c in text):
        raise ValueError("binary or control data")


def _check_content(text: str) -> None:
    if re.search(r"(?i)https?://|@|data:|javascript:", text):
        raise ValueError("external content")


def validate_sample(data: bytes) -> None:
    if len(data) > MAX_BYTES:
        raise ValueError("oversized fixture")
    text = data.decode("utf-8")
    _check_characters(text)
    if re.search(r"<!(?!\[CDATA\[)|<\?(?!(?:xml|OFX)\s)", text):
        raise ValueError("unexpected markup declaration")
    prefix, _, body = text.partition("<")
    for raw in prefix.splitlines():
        line = raw.strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if (
            key not in SGML_KEYS
            or not sep
            or not re.fullmatch(r"[A-Za-z0-9 .-]*", value)
        ):
            raise ValueError("unexpected header")
        if (key == "ENCODING" and value not in ("USASCII", "UTF-8")) or (
            key == "CHARSET" and value not in ("1252", "NONE")
        ):
            raise ValueError("unexpected legacy encoding")
    if not body:
        raise ValueError("missing body")
    _check_content(body)
    source = OfxPreprocessedFile(text)
    if not prefix.strip():
        if set(source.headers).difference(XML_KEYS):
            raise ValueError("unexpected header")
        if source.encoding not in ("utf-8", "ascii"):
            raise ValueError("unexpected XML encoding")
    normalized = source.text
    depth = 0
    root: ET.Element | None = None
    parser = ET.iterparse(
        StringIO(normalized[normalized.index("<") :]), events=("start", "end")
    )
    for event, tag in parser:
        if event == "start":
            depth += 1
            if depth > MAX_DEPTH:
                raise ValueError("excessive nesting")
            if depth == 1:
                if tag.tag != "OFX":
                    raise ValueError("missing OFX root")
                root = tag
            if depth > 1 and tag.tag == "OFX":
                raise ValueError("nested OFX root")
            if tag.attrib or tag.tag not in ALLOWED_TAGS:
                raise ValueError("unapproved tag or attribute")
        else:
            if tag.tag in {"INTU.USERID", "SESSCOOKIE", "CLTCOOKIE"} and (
                len(tag) or (tag.text or "").strip() != "placeholder"
            ):
                raise ValueError("unredacted identity or cookie")
            depth -= 1
    if root is None:
        raise ValueError("missing OFX root")
    for value in root.itertext():
        _check_characters(value)
        _check_content(value)


def check_fixtures(root: Path = FIXTURES) -> None:
    inventory = tomllib.loads(root.with_suffix(".toml").read_text(encoding="utf-8"))
    if root.is_symlink():
        raise ValueError("fixture directory cannot be a symlink")
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError(f"symlink in fixtures: {name}")
        if path.is_dir():
            continue
        if (
            not path.is_file()
            or name not in inventory
            or path.suffix not in {".ofx", ".qfx"}
        ):
            raise ValueError(f"unreviewed fixture: {name}")
        record = inventory.pop(name)
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError(f"fixture changed since review: {name}")
        if not record.get("source") or not record.get("purpose"):
            raise ValueError(f"missing provenance: {name}")
        validate_sample(data)
    if inventory:
        raise ValueError(f"missing fixtures: {sorted(inventory)}")


REVIEWED_TAG_NAMES = """
ACCTBAL ACCTID ACCTINFO ACCTINFORS ACCTINFOTRNRS ACCTTYPE AFTERTAX AVAILBAL AVAILCASH
BAL BALAMT BALLIST BALTYPE BANKACCTFROM BANKACCTINFO BANKACCTTO BANKID BANKMSGSRSV1
BANKTRANLIST BRANCHID BROKERID BUYMF BUYPOWER BUYSTOCK BUYTYPE CASHBAL CATEGORY
CCACCTFROM CCACCTINFO CCSTMTRS CCSTMTTRNRS CHECKNUM CLTCOOKIE CODE COMMISSION
CREDITCARDMSGSRSV1 CURDEF CURRATE CURRENCY CURRENTVESTPCT CURSYM DEBTINFO DEBTTYPE
DESC DTACCTUP DTASOF DTEND DTPOSTED DTPRICEASOF DTPROFUP DTSERVER DTSETTLE DTSTART
DTTRADE DTUSER DTYIELDASOF EMPLOYERNAME ERROR.CODE FEES FI FID FIID FITID HELDINACCT
INCOME INCOMETYPE INTU.BID INTU.USERID INV401K INV401KBAL INV401KSOURCE INVACCTFROM
INVBAL INVBANKTRAN INVBUY INVPOS INVPOSLIST INVSELL INVSTMTMSGSRSV1 INVSTMTRS
INVSTMTTRNRS INVTRAN INVTRANLIST LANGUAGE LEDGERBAL MARGINBALANCE MATCH MEMO MESSAGE
MFINFO MFTYPE MKTVAL NAME OFX ORG ORIGIN.ID OTHERINFO OTHERNONVEST OTHERVEST PARVALUE
POSDEBT POSMF POSOTHER POSSTOCK POSTYPE PRETAX PROFITSHARING REFNUM REINVCG REINVDIV
ROLLOVER SECID SECINFO SECLIST SECLISTMSGSRSV1 SECNAME SELLMF SELLSTOCK SELLTYPE
SESSCOOKIE SEVERITY SHORTBALANCE SIGNONMSGSRSV1 SIGNUPMSGSRSV1 SONRS START.TIME STATUS
STMTRS STMTTRN STMTTRNRS STOCKINFO STOCKTYPE SUBACCTFUND SUBACCTSEC SUPTXDL SVCSTATUS
TFERACTION TICKER TOTAL TRANSACTIONSPLIT TRANSFER TRNAMT TRNTYPE TRNUID UNIQUEID
UNIQUEIDTYPE UNITPRICE UNITS VALUE VALUEDATE XFERDEST XFERSRC
"""
ALLOWED_TAGS = frozenset(REVIEWED_TAG_NAMES.split())


def bank(extra: str = "", amount: str = "1.25", date: str = "20240401") -> str:
    return (
        "<OFX><STMTRS><BANKTRANLIST><STMTTRN><TRNTYPE>CHECK</TRNTYPE>"
        f"<DTPOSTED>{date}</DTPOSTED><TRNAMT>{amount}</TRNAMT>"
        f"<FITID>01</FITID>{extra}</STMTTRN></BANKTRANLIST></STMTRS></OFX>"
    )
