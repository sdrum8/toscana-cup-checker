"""Orario italiano (CET/CEST) senza dipendenze esterne."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _last_sunday(year: int, month: int) -> datetime:
    last = datetime(year, month + 1, 1) - timedelta(days=1) if month < 12 else datetime(year, 12, 31)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def rome_local(dt: datetime) -> datetime:
    """Converte un datetime con fuso in ora italiana (CET/CEST).

    Un datetime senza fuso viene gia' considerato ora locale italiana.
    """
    if dt.tzinfo is None:
        return dt
    utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    start = _last_sunday(utc.year, 3).replace(hour=1)
    end = _last_sunday(utc.year, 10).replace(hour=1)
    offset = timedelta(hours=2) if start <= utc < end else timedelta(hours=1)
    return utc + offset


def rome_now() -> datetime:
    """Data/ora corrente in Italia, come datetime senza fuso."""
    return rome_local(datetime.now(timezone.utc))
