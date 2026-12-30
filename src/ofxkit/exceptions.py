class ParseError(ValueError):
    """An OFX document or field could not be parsed."""


class InvalidStructureError(ParseError):
    """The editor could not build an OFX tag tree."""
