import re
from datetime import UTC, date, datetime, timedelta, timezone

from ..enums import ErrorCode
from ..exceptions import SerializationError

# UTC dates immediately after an inserted second (IERS Bulletin C 72).
_LEAP_BOUNDARIES = frozenset(
    [
        "19720701",
        "19730101",
        "19740101",
        "19750101",
        "19760101",
        "19770101",
        "19780101",
        "19790101",
        "19800101",
        "19810701",
        "19820701",
        "19830701",
        "19850701",
        "19880101",
        "19900101",
        "19910101",
        "19920701",
        "19930701",
        "19940701",
        "19960101",
        "19970701",
        "19990101",
        "20060101",
        "20090101",
        "20120701",
        "20150701",
        "20170101",
    ]
)
_STANDARD_DATE = re.compile(
    r"[0-9]{8}(?:[0-9]{6}(?:\.[0-9]{3}(?:\s*\[([+-]?[0-9]{1,2}(?:\.[0-9]{1,2})?)(?::[^\[\]]+)?\])?)?)?"
)
_ZONE = re.compile(r"\[([-+]?\d+(?:\.\d+)?)(?::[^\]]*)?\]$")
_DATE = re.compile(r"([0-9]{8})([0-9]{4}(?:[0-9]{2})?)?(?:\.([0-9]+))?")


def has_standard_date_shape(value: str) -> bool:
    match = _STANDARD_DATE.fullmatch(value)
    return match is not None and (not match[1] or abs(float(match[1])) <= 12)


def date_error(raw: str) -> ErrorCode:
    stamp, bracket, zone = raw.partition("[")
    if bracket or "]" in stamp:
        match = _ZONE.fullmatch(bracket + zone)
        if not match or abs(float(match[1])) > 12 or stamp.endswith((" ", "\t")):
            return ErrorCode.INVALID_TIMEZONE
    if re.fullmatch(r"[0-9]{12}|[0-9]{14}\.[0-9]*", stamp) and len(stamp) != 18:
        return ErrorCode.INVALID_DATE_PRECISION
    if bracket and len(stamp) == 14:
        return ErrorCode.INVALID_DATE_PRECISION
    return ErrorCode.INVALID_DATE


def parse_date(raw: str, custom_date_format: str | None = None) -> date | None:
    value = raw.strip()
    tz = None
    if value.endswith("]") and (zone := _ZONE.search(value)):
        hours = float(zone[1])
        if abs(hours) >= 24:
            raise ValueError("Invalid OFX timezone offset")
        tz = timezone(timedelta(hours=hours))
        value = value[: zone.start()].rstrip()
    match = _DATE.fullmatch(value)
    if match and match[3] and len(match[2] or "") != 6:
        raise ValueError("Fraction requires seconds")
    if match and not value.strip("0."):
        return None
    if custom_date_format and (not match or len(value) == 8):
        try:
            custom = datetime.strptime(value, custom_date_format)
            if tz is not None:
                return custom.replace(tzinfo=tz)
            if not re.search("%[HIMSpXfz]", custom_date_format):
                return custom.date()
            return custom
        except ValueError:
            if not match:
                raise
    if not match:
        raise ValueError("Invalid OFX date")
    day, clock, fraction = match.groups()
    if not clock and tz is None:
        return date(int(day[:4]), int(day[4:6]), int(day[6:]))
    clock = (clock or "").ljust(6, "0")
    second = int(clock[4:])
    result = datetime(
        int(day[:4]),
        int(day[4:6]),
        int(day[6:]),
        int(clock[:2]),
        int(clock[2:4]),
        59 if second == 60 else second,
        int(fraction[:6].ljust(6, "0")) if fraction else 0,
        tzinfo=tz,
    )
    if second == 60:
        result += timedelta(seconds=1)
        utc = result.astimezone(UTC) if tz else result
        if (
            utc.strftime("%Y%m%d") not in _LEAP_BOUNDARIES
            or utc.hour
            or utc.minute
            or utc.second
        ):
            raise ValueError("Invalid leap second")
    return result


def format_date(value: date, *, strict: bool, original: str | None = None) -> str:
    day = f"{value.year:04d}{value.month:02d}{value.day:02d}"
    if not isinstance(value, datetime):
        return day
    if strict and value.microsecond % 1000:
        raise SerializationError(
            "OFX requires millisecond precision", code=ErrorCode.INVALID_DATE_PRECISION
        )
    offset = value.utcoffset()
    if original:
        raw = original.strip()
        if not strict or (
            ("[" in raw or raw[12:14] == "60") and has_standard_date_shape(raw)
        ):
            try:
                parsed = parse_date(raw)
                if (
                    isinstance(parsed, datetime)
                    and parsed.utcoffset() == offset
                    and parsed == value
                ):
                    if strict and "[" in raw:
                        timestamp, _, zone = raw.partition("[")
                        return f"{timestamp.rstrip()}[{zone}"
                    return raw
            except ValueError, OverflowError:
                pass
    stamp = f"{day}{value.hour:02d}{value.minute:02d}{value.second:02d}"
    if (
        offset is None
        and not value.microsecond
        and original
        and original.strip() == stamp
    ):
        return stamp
    fraction = f"{value.microsecond:06d}"
    stamp += "." + (fraction if value.microsecond % 1000 else fraction[:3])
    if offset is not None:
        units, remainder = divmod(offset, timedelta(seconds=36))
        if remainder or (strict and abs(units) > 1200):
            raise SerializationError(
                "Unrepresentable OFX timezone offset", code=ErrorCode.INVALID_TIMEZONE
            )
        hours = f"{units / 100:.2f}".rstrip("0").rstrip(".")
        stamp += f"[{hours}]"
    return stamp
