from bs4 import Tag

from ..models import (
    BrokerageBalance,
    Diagnostic,
    InvestmentStatement,
    InvestmentTransaction,
    Position,
    Security,
    SecurityId,
    Transaction,
)
from .bank import parse_transaction
from .values import Options, date_field, entries, number, text

_TRADES = [
    "buydebt",
    "buymf",
    "buyopt",
    "buyother",
    "buystock",
    "closureopt",
    "income",
    "invexpense",
    "jrnlfund",
    "jrnlsec",
    "margininterest",
    "reinvest",
    "retofcap",
    "selldebt",
    "sellmf",
    "sellopt",
    "sellother",
    "sellstock",
    "split",
    "transfer",
]
_POSITIONS = ["posmf", "posstock", "posopt", "posother", "posdebt"]


def _security_id(node: Tag) -> SecurityId | None:
    if value := text(node, "uniqueid"):
        return SecurityId(value=value, type=text(node, "uniqueidtype"))
    return None


def securities(root: Tag) -> list[Security]:
    result = []
    for node in root.find_all("secinfo"):
        if identifier := _security_id(node):
            result.append(
                Security(
                    id=identifier,
                    name=text(node, "secname"),
                    ticker=text(node, "ticker"),
                    memo=text(node, "memo"),
                )
            )
    return result


def _position(node: Tag, options: Options) -> Position:
    return Position(
        security_id=_security_id(node),
        units=number(node, "units"),
        unit_price=number(node, "unitprice"),
        market_value=number(node, "mktval"),
        price_date=date_field(node, "dtpriceasof", options),
    )


def _transaction(node: Tag, options: Options) -> InvestmentTransaction | Transaction:
    if node.name == "stmttrn":
        return parse_transaction(node, options)
    return InvestmentTransaction(
        transaction_type=node.name,
        id=text(node, "fitid"),
        memo=text(node, "memo"),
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
    )


def parse_investment(node: Tag, options: Options) -> InvestmentStatement:
    warnings: list[str] = []
    discarded: list[Diagnostic] = []
    recover = None if options.fail_fast else warnings
    balances = node.find("invbal")
    dates = node.find("invtranlist")
    return InvestmentStatement(
        currency=text(node, "curdef"),
        start_date=date_field(dates, "dtstart", options, warnings),
        end_date=date_field(dates, "dtend", options, warnings),
        transactions=entries(
            node.find_all([*_TRADES, "stmttrn"]), _transaction, options, discarded
        ),
        positions=entries(node.find_all(_POSITIONS), _position, options, discarded),
        available_cash=number(balances, "availcash", recover),
        margin_balance=number(balances, "marginbalance", recover),
        short_balance=number(balances, "shortbalance", recover),
        buy_power=number(balances, "buypower", recover),
        balances=[
            BrokerageBalance(
                name=text(item, "name"),
                description=text(item, "desc"),
                value=number(item, "value", recover),
            )
            for item in balances.find_all("bal")
        ]
        if balances
        else [],
        discarded_entries=discarded,
        warnings=warnings,
    )
