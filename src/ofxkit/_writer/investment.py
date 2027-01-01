from xml.etree.ElementTree import Element

from .._codec.tags import POSITIONS, SECURITIES, TRADES
from .._validation.rules import field_order
from ..enums import ErrorCode
from ..exceptions import SerializationError
from ..models import (
    InvestmentStatement,
    InvestmentTransaction,
    Position,
    Report,
    Security,
    SecurityId,
)
from .wire import Builder, Value, child, render_entries

_FLAT_ID = ("uniqueid", "uniqueidtype")
_FLAT_TRADE = _FLAT_ID + (
    "fitid",
    "srvrtid",
    "srvrtid2",
    "dttrade",
    "dtsettle",
    "memo",
    "memo2",
    "reversalfitid",
)


def _id(b: Builder, identifier: SecurityId | None) -> Element | None:
    if identifier is None:
        return None
    return b.node("SECID", UNIQUEID=identifier.value, UNIQUEIDTYPE=identifier.type)


def trade(b: Builder, entry: InvestmentTransaction) -> Element:
    kind = entry.type.lower()
    if kind not in TRADES:
        raise SerializationError(
            "Unknown investment transaction type",
            code=ErrorCode.INVALID_INVESTMENT_TRANSACTION,
        )
    source = entry._source
    wrapper = (
        "INVBUY"
        if kind.startswith("buy")
        else "INVSELL"
        if kind.startswith("sell")
        else None
    )
    body = child(source, wrapper.lower()) if wrapper else source
    legacy_reversal = b.version == "160" and wrapper is not None
    original = child(body, "invtran")
    if wrapper and original is None:
        original = child(source, "invtran")
    header = b.node(
        "INVTRAN",
        original,
        FITID=entry.fitid,
        SRVRTID=entry.server_id,
        DTTRADE=entry.trade_date,
        DTSETTLE=entry.settlement_date,
        REVERSALFITID=None if legacy_reversal else entry.reversal_fitid,
        MEMO=entry.memo,
    )
    fields: dict[str, Value] = {
        "INVTRAN": header,
        "SECID": _id(b, entry.security_id),
        "UNITS": entry.units,
        "UNITPRICE": entry.unit_price,
        "COMMISSION": entry.commission,
        "FEES": entry.fees,
        "TOTAL": entry.total,
        "SUBACCTSEC": entry.sub_account_security,
        "SUBACCTFUND": entry.sub_account_fund,
        "INV401KSOURCE": entry.source_401k,
        "INCOMETYPE": entry.income_type,
        "TFERACTION": entry.transfer_action,
        "POSTYPE": entry.position_type,
        "BUYTYPE": entry.buy_type,
        "SELLTYPE": entry.sell_type,
        "SELLREASON": entry.sell_reason,
        "OPTBUYTYPE": entry.option_buy_type,
        "OPTSELLTYPE": entry.option_sell_type,
        "OPTACTION": entry.option_action,
        "SHPERCTRCT": entry.shares_per_contract,
        "SUBACCTFROM": entry.sub_account_from,
        "SUBACCTTO": entry.sub_account_to,
        "OLDUNITS": entry.old_units,
        "NEWUNITS": entry.new_units,
        "NUMERATOR": entry.numerator,
        "DENOMINATOR": entry.denominator,
    }
    omit: tuple[str, ...] = _FLAT_TRADE
    if wrapper:
        if legacy_reversal:
            fields["REVERSALFITID"] = entry.reversal_fitid
        inner = {
            key: fields.pop(key)
            for key in field_order(wrapper, b.version)
            if key in fields
        }
        fields[wrapper] = b.node(wrapper, body, _FLAT_TRADE, **inner)
        omit += tuple(key.lower() for key in inner)
    return b.node(kind.upper(), source, omit, **fields)


def _position(b: Builder, position: Position) -> Element:
    kind = position.security_type.lower()
    if kind not in POSITIONS:
        raise SerializationError(
            "Unknown investment position type", code=ErrorCode.INVALID_POSITION
        )
    source = position._source
    details = b.node(
        "INVPOS",
        child(source, "invpos"),
        _FLAT_ID,
        SECID=_id(b, position.security_id),
        HELDINACCT=position.held_in_account,
        POSTYPE=position.position_type,
        UNITS=position.units,
        UNITPRICE=position.unit_price,
        MKTVAL=position.market_value,
        DTPRICEASOF=position.price_date,
    )
    return b.node(
        kind.upper(),
        source,
        (
            *_FLAT_ID,
            "secid",
            "heldinacct",
            "postype",
            "units",
            "unitprice",
            "mktval",
            "dtpriceasof",
        ),
        INVPOS=details,
    )


def _balances(b: Builder, statement: InvestmentStatement) -> Element | None:
    source = child(statement._source, "invbal")
    items = child(source, "ballist")
    balances = None
    if statement.balances or items is not None:
        balances = b.node("BALLIST", items, ("bal",))
        balances.extend(
            b.node(
                "BAL",
                item._source,
                NAME=item.name,
                DESC=item.description,
                BALTYPE=item.balance_type,
                VALUE=item.value,
            )
            for item in statement.balances
        )
    result = b.node(
        "INVBAL",
        source,
        AVAILCASH=statement.available_cash,
        MARGINBALANCE=statement.margin_balance,
        SHORTBALANCE=statement.short_balance,
        BUYPOWER=statement.buy_power,
        BALLIST=balances,
    )
    return result if len(result) else None


def investment(
    b: Builder, statement: InvestmentStatement, account: Element, entries: list[Element]
) -> Element:
    source = statement._source
    transactions = None
    if entries or statement.start_date or statement.end_date:
        transactions = b.node(
            "INVTRANLIST",
            child(source, "invtranlist"),
            DTSTART=statement.start_date,
            DTEND=statement.end_date,
        )
        transactions.extend(entries)
    positions = None
    original = child(source, "invposlist")
    if statement.positions or original is not None:
        positions = b.node("INVPOSLIST", original)
        positions.extend(
            render_entries(statement.positions, lambda item: _position(b, item))
        )
    return b.node(
        "INVSTMTRS",
        source,
        DTASOF=statement.as_of,
        CURDEF=statement.currency,
        INVACCTFROM=account,
        INVTRANLIST=transactions,
        INVPOSLIST=positions,
        INVBAL=_balances(b, statement),
    )


def _security(b: Builder, item: Security) -> Element:
    kind = item.security_type.lower()
    if kind not in SECURITIES:
        raise SerializationError(
            "Unknown security type", code=ErrorCode.INVALID_ENUM_VALUE
        )
    info = b.node(
        "SECINFO",
        child(item._source, "secinfo"),
        _FLAT_ID,
        SECID=_id(b, item.id),
        SECNAME=item.name,
        TICKER=item.ticker,
        MEMO=item.memo,
    )
    return b.node(
        kind.upper(),
        item._source,
        SECINFO=info,
        OPTTYPE=item.option_type,
        STRIKEPRICE=item.strike_price,
        DTEXPIRE=item.expiration_date,
        SHPERCTRCT=item.shares_per_contract,
        DEBTTYPE=item.debt_type,
        PARVALUE=item.par_value,
    )


def securities(b: Builder, report: Report) -> Element | None:
    source = child(report._source, "seclistmsgsrsv1")
    original = child(source, "seclist")
    if source is None and not report.securities:
        return None
    items = None
    if report.securities or original is not None:
        items = b.node("SECLIST", original, (*SECURITIES, "secinfo"))
        items.extend(render_entries(report.securities, lambda item: _security(b, item)))
    return b.node("SECLISTMSGSRSV1", source, SECLIST=items)
