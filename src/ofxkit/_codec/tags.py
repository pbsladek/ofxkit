from ..enums import InvestmentType, PositionType, SecurityType

TRADES = frozenset(t.value for t in InvestmentType)
POSITIONS = frozenset(t.value for t in PositionType)
SECURITIES = frozenset(t.value for t in SecurityType)
