from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


STORE_TIMEZONE = ZoneInfo("America/Campo_Grande")


def store_today() -> date:
    return datetime.now(STORE_TIMEZONE).date()


def black_friday(year: int) -> date:
    november_first = date(year, 11, 1)
    days_to_first_thursday = (3 - november_first.weekday()) % 7
    return november_first + timedelta(days=days_to_first_thursday + 22)
