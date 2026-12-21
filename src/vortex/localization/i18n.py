"""Translation helper tr() and locale-aware number/date/size formatting utilities."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from .language_manager import get_language_manager


def tr(key: str, **kwargs) -> str:
    """Translate a dotted localization key with optional {param} interpolation."""
    return get_language_manager().translate(key, **kwargs)


def fmt_number(value: float, decimals: int = 1, code: Optional[str] = None) -> str:
    meta = get_language_manager().get_meta(code)
    raw = f"{float(value):,.{max(0, int(decimals))}f}"
    # Swap separators safely via sentinel
    return raw.replace(",", "\x00").replace(".", meta.decimal_sep).replace("\x00", meta.thousands_sep)


def fmt_int(value: int, code: Optional[str] = None) -> str:
    meta = get_language_manager().get_meta(code)
    return f"{int(value):,}".replace(",", meta.thousands_sep)


def fmt_percent(value: float, decimals: int = 0, code: Optional[str] = None) -> str:
    return f"{fmt_number(value, decimals=decimals, code=code)}%"


def _parse_iso(ts: str) -> Optional[datetime]:
    s = (ts or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def fmt_date(iso_str: str, code: Optional[str] = None) -> str:
    dt = _parse_iso(iso_str)
    if dt is None:
        return iso_str or "—"
    meta = get_language_manager().get_meta(code)
    return dt.strftime(meta.date_format)


def fmt_datetime(iso_str: str, code: Optional[str] = None) -> str:
    dt = _parse_iso(iso_str)
    if dt is None:
        return iso_str or "—"
    meta = get_language_manager().get_meta(code)
    return dt.strftime(meta.datetime_format)


def fmt_bytes(size_bytes: int, code: Optional[str] = None) -> str:
    sz = float(max(0, size_bytes))
    if sz < 1024:
        return f"{fmt_int(int(sz), code=code)} B"
    if sz < 1024 * 1024:
        return f"{fmt_number(sz / 1024.0, decimals=1, code=code)} KB"
    if sz < 1024 ** 3:
        return f"{fmt_number(sz / (1024.0 ** 2), decimals=1, code=code)} MB"
    return f"{fmt_number(sz / (1024.0 ** 3), decimals=2, code=code)} GB"


def fmt_playtime(seconds: int) -> str:
    if seconds < 60:
        return tr("common.playtime_less_than_min")
    mins = seconds // 60
    if mins < 60:
        return tr("common.playtime_mins", mins=mins)
    hrs = mins // 60
    rem = mins % 60
    if rem:
        return tr("common.playtime_hrs_mins", hrs=hrs, mins=rem)
    return tr("common.playtime_hrs", hrs=hrs)
