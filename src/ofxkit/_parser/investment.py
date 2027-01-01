from collections.abc import Iterator
from xml.etree.ElementTree import Element

from .._codec.tags import POSITIONS, SECURITIES, TRADES
from .._context import ParseContext
from .._preservation import retain, statement_template
from ..enums import ErrorCode, InvestmentType, PositionType, SecurityType
from ..exceptions import ParseError
from ..models import (
    BankTransaction,
    BrokerageBalance,
    InvestmentStatement,
    InvestmentTransaction,
    Position,
    Security,
    SecurityId,
)
from .banking import parse_transaction
from .values import (
    check_singletons,
    date_field,
    entries,
    number,
    text,
)

_ENTRIES = TRADES | {"stmttrn", "invbanktran"}
_ID_FIELDS = frozenset(("secid", "uniqueid", "uniqueidtype"))
_SECURITY_FIELDS = _ID_FIELDS | {"secname", "ticker"}
_CASH_FIELDS = frozenset(("stmttrn", "subacctfund"))
_TRADE_FIELDS = _ID_FIELDS | {
    "invtran",
    "fitid",
    "reversalfitid",
    "dttrade",
    "dtsettle",
}


def _security_id(node: Element) -> SecurityId | None:
    if value := text(node, "uniqueid"):
        return SecurityId(value=value, type=text(node, "uniqueidtype"))
    return None


def _shares(node: Element) -> int | None:
    value = text(node, "shperctrct")
    if value is None:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 5:
        raise ParseError(
            "Invalid SHPERCTRCT", code=ErrorCode.INVALID_INTEGER, path=("SHPERCTRCT",)
        )
    return int(value)


def _security_sources(root: Element) -> Iterator[Element]:
    unwrapped: set[Element] = set()
    for node in root.iter():
        if node.tag in ("seclist", "ofx"):
            unwrapped.update(node.findall("secinfo"))
        elif node.tag in SECURITIES or node in unwrapped:
            yield node


def _security(source: Element, options: ParseContext) -> Security:
    if source.tag == "secinfo":
        node = source
        source = Element("otherinfo")
        source.append(node)
    else:
        records = source.findall("secinfo")
        if len(records) != 1:
            raise ParseError(
                "Expected one SECINFO per security",
                code=ErrorCode.DUPLICATE_FIELD
                if records
                else ErrorCode.MISSING_REQUIRED_FIELD,
                path=("SECINFO",),
            )
        node = records[0]
    if not options.strict:
        check_singletons(node, _SECURITY_FIELDS, descendants=True)
    identifier = _security_id(node)
    if identifier is None:
        raise ParseError(
            "Missing security UNIQUEID",
            code=ErrorCode.INVALID_SECURITY_ID,
            path=("SECINFO", "SECID", "UNIQUEID"),
        )
    return retain(
        Security(
            id=identifier,
            security_type=SecurityType(source.tag),
            option_type=text(source, "opttype"),
            strike_price=number(source, "strikeprice"),
            expiration_date=date_field(source, "dtexpire", options),
            shares_per_contract=_shares(source),
            debt_type=text(source, "debttype"),
            par_value=number(source, "parvalue"),
            name=text(node, "secname"),
            ticker=text(node, "ticker"),
            memo=text(node, "memo") or text(node, "memo2"),
        ),
        source,
    )


def securities(root: Element, options: ParseContext) -> list[Security]:
    return entries(_security_sources(root), _security, options)


def _position(node: Element, options: ParseContext) -> Position:
    if not options.strict:
        check_singletons(node, _ID_FIELDS, descendants=True)
    return retain(
        Position(
            security_type=PositionType(node.tag),
            held_in_account=text(node, "heldinacct"),
            position_type=text(node, "postype"),
            security_id=_security_id(node),
            units=number(node, "units"),
            unit_price=number(node, "unitprice"),
            market_value=number(node, "mktval"),
            price_date=date_field(node, "dtpriceasof", options),
        ),
        node,
    )


def _transaction(
    node: Element, options: ParseContext
) -> InvestmentTransaction | BankTransaction:
    if node.tag == "invbanktran":
        if not options.strict:
            check_singletons(node, _CASH_FIELDS, descendants=True)
        item = node.find("stmttrn")
        if item is None:
            raise ParseError(
                "Missing cash transaction",
                code=ErrorCode.INVALID_INVESTMENT_TRANSACTION,
            )
        cash = parse_transaction(item, options)
        cash.sub_account_fund = text(node, "subacctfund")
        return retain(cash, node)
    if node.tag == "stmttrn":
        return parse_transaction(node, options)
    if not options.strict:
        check_singletons(node, _TRADE_FIELDS, descendants=True)
    return retain(
        InvestmentTransaction(
            server_id=text(node, "srvrtid") or text(node, "srvrtid2"),
            buy_type=text(node, "buytype"),
            sell_type=text(node, "selltype"),
            sell_reason=text(node, "sellreason"),
            option_buy_type=text(node, "optbuytype"),
            option_sell_type=text(node, "optselltype"),
            option_action=text(node, "optaction"),
            shares_per_contract=_shares(node),
            sub_account_security=text(node, "subacctsec"),
            sub_account_fund=text(node, "subacctfund"),
            sub_account_from=text(node, "subacctfrom"),
            sub_account_to=text(node, "subacctto"),
            position_type=text(node, "postype"),
            old_units=number(node, "oldunits"),
            new_units=number(node, "newunits"),
            numerator=number(node, "numerator"),
            denominator=number(node, "denominator"),
            type=InvestmentType(node.tag),
            fitid=text(node, "fitid"),
            reversal_fitid=text(node, "reversalfitid"),
            memo=text(node, "memo") or text(node, "memo2"),
            security_id=_security_id(node),
            income_type=text(node, "incometype"),
            source_401k=text(node, "inv401ksource"),
            transfer_action=text(node, "tferaction"),
            trade_date=date_field(node, "dttrade", options),
            settlement_date=date_field(node, "dtsettle", options),
            units=number(node, "units"),
            unit_price=number(node, "unitprice"),
            commission=number(node, "commission"),
            fees=number(node, "fees"),
            total=number(node, "total"),
        ),
        node,
    )


def parse_investment(node: Element, options: ParseContext) -> InvestmentStatement:

    balances = node.find("invbal")
    dates = node.find("invtranlist")
    ledger = dates if dates is not None else node
    return retain(
        InvestmentStatement(
            as_of=date_field(
                node.find("dtasof"),
                "dtasof",
                options,
                optional=True,
            ),
            currency=text(node, "curdef"),
            start_date=date_field(
                ledger.find("dtstart"), "dtstart", options, optional=True
            ),
            end_date=date_field(ledger.find("dtend"), "dtend", options, optional=True),
            transactions=entries(
                (entry for entry in ledger if entry.tag in _ENTRIES),
                _transaction,
                options,
            ),
            positions=entries(
                (entry for entry in node.iter() if entry.tag in POSITIONS),
                _position,
                options,
            ),
            available_cash=number(balances, "availcash", options),
            margin_balance=number(balances, "marginbalance", options),
            short_balance=number(balances, "shortbalance", options),
            buy_power=number(balances, "buypower", options),
            balances=[
                retain(
                    BrokerageBalance(
                        balance_type=text(item, "baltype"),
                        name=text(item, "name"),
                        description=text(item, "desc"),
                        value=number(item, "value", options),
                    ),
                    item,
                )
                for item in balances.iter("bal")
            ]
            if balances is not None
            else [],
        ),
        statement_template(node, "invbanktran", "stmttrn", *TRADES, *POSITIONS),
    )
