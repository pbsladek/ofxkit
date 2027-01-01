from enum import StrEnum
from typing import Self


class ErrorCategory(StrEnum):
    GENERAL = "general"
    HEADER = "header"
    MARKUP = "markup"
    STRUCTURE = "structure"
    FIELD = "field"
    ACCOUNT = "account"
    TRANSACTION = "transaction"
    INVESTMENT = "investment"
    IDENTIFIER = "identifier"
    QFX = "qfx"


class ErrorCode(StrEnum):
    """Stable causes shared by diagnostic warnings and exceptions."""

    _category: ErrorCategory
    _hint: str

    def __new__(
        cls, value: str, category: ErrorCategory = ErrorCategory.GENERAL, hint: str = ""
    ) -> Self:
        member = str.__new__(cls, value)
        member._value_ = value
        member._category = category
        member._hint = hint
        return member

    @property
    def category(self) -> ErrorCategory:
        return self._category

    @property
    def hint(self) -> str:
        return self._hint

    OFX_ERROR = (
        "OFX_ERROR",
        ErrorCategory.GENERAL,
        "Inspect the individual diagnostics before using this statement.",
    )
    PARSE_ERROR = (
        "PARSE_ERROR",
        ErrorCategory.GENERAL,
        "Check the document structure and the declared data version.",
    )
    VALIDATION_ERROR = (
        "VALIDATION_ERROR",
        ErrorCategory.GENERAL,
        "Check the indicated field against the declared data version.",
    )
    SERIALIZATION_ERROR = (
        "SERIALIZATION_ERROR",
        ErrorCategory.GENERAL,
        "Check the report and validate it before writing.",
    )
    INCOMPLETE_REPORT = (
        "INCOMPLETE_REPORT",
        ErrorCategory.GENERAL,
        "Review discarded entries before explicitly allowing data loss.",
    )
    RESOURCE_LIMIT = (
        "RESOURCE_LIMIT",
        ErrorCategory.GENERAL,
        "Check the input limits and request a smaller statement if needed.",
    )
    MISSING_HEADER = (
        "MISSING_HEADER",
        ErrorCategory.HEADER,
        "Include all required headers for the selected format.",
    )
    DUPLICATE_HEADER = (
        "DUPLICATE_HEADER",
        ErrorCategory.HEADER,
        "Keep one declaration per header.",
    )
    INVALID_HEADER = (
        "INVALID_HEADER",
        ErrorCategory.HEADER,
        "Check the header syntax and values for the declared version.",
    )
    NONSTANDARD_HEADER = (
        "NONSTANDARD_HEADER",
        ErrorCategory.HEADER,
        "Check the original header before exporting.",
    )
    UNSUPPORTED_VERSION = (
        "UNSUPPORTED_VERSION",
        ErrorCategory.HEADER,
        "Use a supported VERSION for the declared OFXHEADER.",
    )
    UNSUPPORTED_COMPRESSION = (
        "UNSUPPORTED_COMPRESSION",
        ErrorCategory.HEADER,
        "Request an uncompressed download with COMPRESSION set to NONE.",
    )
    UNSUPPORTED_SECURITY = (
        "UNSUPPORTED_SECURITY",
        ErrorCategory.HEADER,
        "Request an unencrypted download with SECURITY set to NONE.",
    )
    INVALID_ENCODING = (
        "INVALID_ENCODING",
        ErrorCategory.HEADER,
        "Check the original bytes against ENCODING, CHARSET or the XML declaration.",
    )
    ENCODING_MISMATCH = (
        "ENCODING_MISMATCH",
        ErrorCategory.HEADER,
        "Review decoded text before relying on the repaired encoding.",
    )
    MALFORMED_MARKUP = (
        "MALFORMED_MARKUP",
        ErrorCategory.MARKUP,
        "Check nesting and escape literal ampersands as &amp;.",
    )
    UNBALANCED_TAGS = (
        "UNBALANCED_TAGS",
        ErrorCategory.MARKUP,
        "Match each XML opening tag with its closing tag.",
    )
    INVALID_CHARACTER = (
        "INVALID_CHARACTER",
        ErrorCategory.MARKUP,
        "Check for control characters or an incorrect encoding.",
    )
    INVALID_ROOT = (
        "INVALID_ROOT",
        ErrorCategory.MARKUP,
        "Use a single OFX root element.",
    )
    FORBIDDEN_DECLARATION = (
        "FORBIDDEN_DECLARATION",
        ErrorCategory.MARKUP,
        "Use a statement without DTD or entity declarations.",
    )
    LEADING_WHITESPACE = (
        "LEADING_WHITESPACE",
        ErrorCategory.MARKUP,
        "Place the declaration at the beginning of the document.",
    )
    RECOVERED_MARKUP = (
        "RECOVERED_MARKUP",
        ErrorCategory.MARKUP,
        "Review the repaired document for unintended changes.",
    )
    REPAIRED_END_TAG = (
        "REPAIRED_END_TAG",
        ErrorCategory.MARKUP,
        "Check that XML elements have matching closing tags.",
    )
    INVALID_STRUCTURE = (
        "INVALID_STRUCTURE",
        ErrorCategory.STRUCTURE,
        "Check the parent element and child sequence for this version.",
    )
    MISSING_REQUIRED_FIELD = (
        "MISSING_REQUIRED_FIELD",
        ErrorCategory.STRUCTURE,
        "Supply the missing field in its required position.",
    )
    DUPLICATE_FIELD = (
        "DUPLICATE_FIELD",
        ErrorCategory.STRUCTURE,
        "Keep one occurrence of this field in the containing record.",
    )
    CONFLICTING_FIELDS = (
        "CONFLICTING_FIELDS",
        ErrorCategory.STRUCTURE,
        "Choose one of the mutually exclusive fields.",
    )
    INVALID_FIELD_ORDER = (
        "INVALID_FIELD_ORDER",
        ErrorCategory.STRUCTURE,
        "Use the child sequence defined for this version.",
    )
    UNEXPECTED_FIELD = (
        "UNEXPECTED_FIELD",
        ErrorCategory.STRUCTURE,
        "Check the parent element, version and selected file format.",
    )
    INVALID_FIELD = (
        "INVALID_FIELD",
        ErrorCategory.FIELD,
        "Check the field type and its allowed content.",
    )
    EMPTY_FIELD = (
        "EMPTY_FIELD",
        ErrorCategory.FIELD,
        "Supply a nonempty value or omit an optional field.",
    )
    FIELD_TOO_LONG = (
        "FIELD_TOO_LONG",
        ErrorCategory.FIELD,
        "Check the length limit for this version.",
    )
    INVALID_ENUM_VALUE = (
        "INVALID_ENUM_VALUE",
        ErrorCategory.FIELD,
        "Use an allowed value with the exact spelling and case.",
    )
    INVALID_DATE = (
        "INVALID_DATE",
        ErrorCategory.FIELD,
        "Check the calendar date and use YYYYMMDD or a full OFX timestamp.",
    )
    INVALID_TIMEZONE = (
        "INVALID_TIMEZONE",
        ErrorCategory.FIELD,
        "Check the bracketed UTC offset and its placement after milliseconds.",
    )
    INVALID_DATE_PRECISION = (
        "INVALID_DATE_PRECISION",
        ErrorCategory.FIELD,
        "Use seconds and exactly three digits for fractional seconds.",
    )
    ZERO_DATE = (
        "ZERO_DATE",
        ErrorCategory.FIELD,
        "Check whether the missing date is required before exporting.",
    )
    NONSTANDARD_DATE = (
        "NONSTANDARD_DATE",
        ErrorCategory.FIELD,
        "Verify the interpreted date and time zone.",
    )
    INVALID_DECIMAL = (
        "INVALID_DECIMAL",
        ErrorCategory.FIELD,
        "Use a finite decimal without grouping or currency symbols.",
    )
    INVALID_INTEGER = (
        "INVALID_INTEGER",
        ErrorCategory.FIELD,
        "Use the allowed number of ASCII digits.",
    )
    INVALID_CURRENCY_RATE = (
        "INVALID_CURRENCY_RATE",
        ErrorCategory.FIELD,
        "Check the decimal exchange rate in CURRATE.",
    )
    AMBIGUOUS_ACCOUNT = (
        "AMBIGUOUS_ACCOUNT",
        ErrorCategory.ACCOUNT,
        "Check that each statement has one matching source account.",
    )
    AMBIGUOUS_STATEMENT = (
        "AMBIGUOUS_STATEMENT",
        ErrorCategory.ACCOUNT,
        "Check response boundaries and repeated or misplaced statement lists.",
    )
    INVALID_ACCOUNT_TYPE = (
        "INVALID_ACCOUNT_TYPE",
        ErrorCategory.ACCOUNT,
        "Use an account type supported by this version.",
    )
    INVALID_TRANSACTION_AMOUNT = (
        "INVALID_TRANSACTION_AMOUNT",
        ErrorCategory.TRANSACTION,
        "Supply a decimal TRNAMT without grouping or currency symbols.",
    )
    MISSING_TRANSACTION_ID = (
        "MISSING_TRANSACTION_ID",
        ErrorCategory.TRANSACTION,
        "Supply a nonempty FITID unique within this account.",
    )
    DUPLICATE_FITID = (
        "DUPLICATE_FITID",
        ErrorCategory.TRANSACTION,
        "Check for repeated posted transactions in this account.",
    )
    INVALID_CORRECTION = (
        "INVALID_CORRECTION",
        ErrorCategory.TRANSACTION,
        "Supply CORRECTFITID with a CORRECTACTION of DELETE or REPLACE.",
    )
    INVALID_PENDING_TRANSACTION = (
        "INVALID_PENDING_TRANSACTION",
        ErrorCategory.TRANSACTION,
        "Check pending list placement, transaction type and expiration.",
    )
    INVALID_LOAN_PAYMENT = (
        "INVALID_LOAN_PAYMENT",
        ErrorCategory.TRANSACTION,
        "Check that the loan payment components add up to TRNAMT.",
    )
    INVALID_SECURITY_ID = (
        "INVALID_SECURITY_ID",
        ErrorCategory.INVESTMENT,
        "Check the security identifier and its type in SECID.",
    )
    INVALID_INVESTMENT_TRANSACTION = (
        "INVALID_INVESTMENT_TRANSACTION",
        ErrorCategory.INVESTMENT,
        "Check the investment transaction type and required fields.",
    )
    INVALID_POSITION = (
        "INVALID_POSITION",
        ErrorCategory.INVESTMENT,
        "Check the position type and required investment fields.",
    )
    INVALID_IDENTIFIER = (
        "INVALID_IDENTIFIER",
        ErrorCategory.IDENTIFIER,
        "Supply one nonempty scalar identifier.",
    )
    DUPLICATE_IDENTIFIER = (
        "DUPLICATE_IDENTIFIER",
        ErrorCategory.IDENTIFIER,
        "Keep a single identifier in its designated parent.",
    )
    MISSING_INSTITUTION_ID = (
        "MISSING_INSTITUTION_ID",
        ErrorCategory.QFX,
        "Include the institution-provided INTU.BID under SONRS for QFX export.",
    )
    MISPLACED_EXTENSION = (
        "MISPLACED_EXTENSION",
        ErrorCategory.QFX,
        "Move the Intuit field to its supported parent.",
    )
    INVALID_EXTENSION = (
        "INVALID_EXTENSION",
        ErrorCategory.QFX,
        "Use text or child elements without attributes or mixed content.",
    )
    FORBIDDEN_CREDENTIAL = (
        "FORBIDDEN_CREDENTIAL",
        ErrorCategory.QFX,
        "Request a statement without credentials in vendor metadata.",
    )
    UNKNOWN_VENDOR_EXTENSION = (
        "UNKNOWN_VENDOR_EXTENSION",
        ErrorCategory.QFX,
        "Review preserved vendor metadata before exporting.",
    )


def missing_code(tag: str) -> ErrorCode:
    return {
        "FITID": ErrorCode.MISSING_TRANSACTION_ID,
        "TRNAMT": ErrorCode.INVALID_TRANSACTION_AMOUNT,
        "CORRECTFITID": ErrorCode.INVALID_CORRECTION,
        "CORRECTACTION": ErrorCode.INVALID_CORRECTION,
        "UNIQUEID": ErrorCode.INVALID_SECURITY_ID,
        "SECID": ErrorCode.INVALID_SECURITY_ID,
        "UNIQUEIDTYPE": ErrorCode.INVALID_SECURITY_ID,
    }.get(tag, ErrorCode.MISSING_REQUIRED_FIELD)


def duplicate_code(tag: str) -> ErrorCode:
    if tag in {"FID", "INTU.BID", "INTU.USERID"}:
        return ErrorCode.DUPLICATE_IDENTIFIER
    if tag in {"FI", "BANKACCTFROM", "CCACCTFROM", "INVACCTFROM"}:
        return ErrorCode.AMBIGUOUS_ACCOUNT
    if tag in {"SONRS", "BANKTRANLIST", "BANKTRANLISTP", "INVTRANLIST", "INVPOSLIST"}:
        return ErrorCode.AMBIGUOUS_STATEMENT
    return ErrorCode.DUPLICATE_FIELD


def decimal_code(name: str) -> ErrorCode:
    if name == "TRNAMT":
        return ErrorCode.INVALID_TRANSACTION_AMOUNT
    if name == "CURRATE":
        return ErrorCode.INVALID_CURRENCY_RATE
    return ErrorCode.INVALID_DECIMAL
