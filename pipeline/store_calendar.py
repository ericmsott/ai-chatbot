from datetime import date, datetime
from zoneinfo import ZoneInfo


STORE_TIMEZONE = ZoneInfo("America/Campo_Grande")


def store_today() -> date:
    return datetime.now(STORE_TIMEZONE).date()
