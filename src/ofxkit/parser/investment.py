from xml.etree.ElementTree import Element

from ..exceptions import ParseError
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
from .values import (
    Options,
    date_field,
    entries,
    first,
    number,
    statement_template,
    text,
)

TRADES = {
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
}
POSITIONS = {"posmf", "posstock", "posopt", "posother", "posdebt"}
SECURITIES = {"stockinfo", "mfinfo", "optinfo", "debtinfo", "otherinfo"}


def _security_id(node: Element) -> SecurityId | None:
    if value := text(node, "uniqueid"):
        return SecurityId(value=value, type=text(node, "uniqueidtype"))
    return None


def _shares(node: Element) -> int | None:
    value = text(node, "shperctrct")
    if value is None:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 5:
        raise ParseError("Invalid SHPERCTRCT")
    return int(value)


def securities(root: Element, options: Options) -> list[Security]:
    result = []
    for parent in root.iter():
        if parent.tag not in SECURITIES and parent.tag not in ("seclist", "ofx"):
            continue
        for node in parent.findall("secinfo"):
            identifier = _security_id(node)
            if identifier is None:
                continue
            source = parent if parent.tag in SECURITIES else Element("otherinfo")
            if source is not parent:
                source.append(node)
            result.append(
                Security(
                    _source=source,
                    id=identifier,
                    security_type=source.tag,
                    option_type=text(source, "opttype"),
                    strike_price=number(source, "strikeprice"),
                    expiration_date=date_field(source, "dtexpire", options),
                    shares_per_contract=_shares(source),
                    debt_type=text(source, "debttype"),
                    par_value=number(source, "parvalue"),
                    name=text(node, "secname"),
                    ticker=text(node, "ticker"),
                    memo=text(node, "memo") or text(node, "memo2"),
                )
            )
    return result


def _position(node: Element, options: Options) -> Position:
    return Position(
        _source=node,
        security_type=node.tag,
        held_in_account=text(node, "heldinacct"),
        position_type=text(node, "postype"),
        security_id=_security_id(node),
        units=number(node, "units"),
        unit_price=number(node, "unitprice"),
        market_value=number(node, "mktval"),
        price_date=date_field(node, "dtpriceasof", options),
    )


def _transaction(
    node: Element, options: Options
) -> InvestmentTransaction | Transaction:
    if node.tag == "invbanktran":
        item = node.find("stmttrn")
        if item is None:
            raise ParseError("Missing cash transaction")
        cash = parse_transaction(item, options)
        cash.sub_account_fund = text(node, "subacctfund")
        cash._source = node
        return cash
    if node.tag == "stmttrn":
        return parse_transaction(node, options)
    return InvestmentTransaction(
        _source=node,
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
        transaction_type=node.tag,
        id=text(node, "fitid"),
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
    )


def parse_investment(node: Element, options: Options) -> InvestmentStatement:
    warnings: list[str] = []
    discarded: list[Diagnostic] = []
    recover = None if options.fail_fast else warnings
    balances = first(node, "invbal")
    dates = first(node, "invtranlist")
    ledger = dates if dates is not None else node
    return InvestmentStatement(
        _source=statement_template(node, "invbanktran", "stmttrn", *TRADES, *POSITIONS),
        as_of=date_field(
            node.find("dtasof"),
            "dtasof",
            options,
            warnings,
        ),
        currency=text(node, "curdef"),
        start_date=date_field(dates, "dtstart", options, warnings),
        end_date=date_field(dates, "dtend", options, warnings),
        transactions=entries(
            (
                entry
                for entry in ledger
                if entry.tag in TRADES or entry.tag in ("stmttrn", "invbanktran")
            ),
            _transaction,
            options,
            discarded,
        ),
        positions=entries(
            (entry for entry in node.iter() if entry.tag in POSITIONS),
            _position,
            options,
            discarded,
        ),
        available_cash=number(balances, "availcash", recover),
        margin_balance=number(balances, "marginbalance", recover),
        short_balance=number(balances, "shortbalance", recover),
        buy_power=number(balances, "buypower", recover),
        balances=[
            BrokerageBalance(
                _source=item,
                balance_type=text(item, "baltype"),
                name=text(item, "name"),
                description=text(item, "desc"),
                value=number(item, "value", recover),
            )
            for item in balances.iter("bal")
        ]
        if balances is not None
        else [],
        discarded_entries=discarded,
        warnings=warnings,
    )
