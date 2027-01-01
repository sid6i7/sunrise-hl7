import re
from datetime import datetime


def read_date(value: str, date_format: str) -> datetime | None:
    """Read a date only if it matches the format exactly. Otherwise return None, never a guess."""
    try:
        parsed = datetime.strptime(value, date_format)
    except ValueError:
        return None
    # strptime alone reads "197841" as 1 April 1978. Writing the date back out exposes that.
    if without_zeros(parsed.strftime(date_format)) != without_zeros(value):
        return None
    # With a time zone such as +0530, use our local time. We store and show times without a zone.
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed


def without_zeros(date: str) -> str:
    """12/04/1978 and 12/4/1978 are the same date. 197841 stays different from 19780401."""
    return re.sub(r"(?<!\d)0+(?=\d)", "", date).lower()
