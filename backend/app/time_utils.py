from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    STORE_TIMEZONE = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Fallback for environments without tzdata; India Standard Time has no DST (UTC+05:30).
    STORE_TIMEZONE = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")


def store_today() -> date:
    return datetime.now(STORE_TIMEZONE).date()


def utc_now() -> datetime:
    """Naive UTC timestamp matching database CURRENT_TIMESTAMP defaults."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
