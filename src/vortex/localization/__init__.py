"""VORTEX internationalization & localization (i18n) package."""

from .i18n import (
    fmt_bytes,
    fmt_date,
    fmt_datetime,
    fmt_int,
    fmt_number,
    fmt_percent,
    fmt_playtime,
    tr,
)
from .language_manager import (
    DEFAULT_LANGUAGE,
    LanguageInfo,
    LanguageManager,
    detect_system_language,
    get_language_manager,
)

__all__ = [
    "DEFAULT_LANGUAGE",
    "LanguageInfo",
    "LanguageManager",
    "detect_system_language",
    "fmt_bytes",
    "fmt_date",
    "fmt_datetime",
    "fmt_int",
    "fmt_number",
    "fmt_percent",
    "fmt_playtime",
    "get_language_manager",
    "tr",
]
