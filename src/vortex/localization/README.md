# VORTEX Localization (i18n) System

This module provides zero-restart, fully offline internationalization and locale-aware formatting for **VORTEX**.

## Structure

```text
src/vortex/localization/
├── __init__.py            # Public exports (tr, get_language_manager, fmt_*)
├── i18n.py                # tr() helper and localized number/date/size formatters
├── language_manager.py    # Singleton LanguageManager, discovery, Windows detection, validation
├── locales/
│   ├── en_US.json         # Reference English (United States) catalog
│   └── pt_BR.json         # Português (Brasil) catalog
└── README.md
```

## Usage

```python
from vortex.localization import tr, fmt_number, fmt_percent, fmt_date

title = tr("library.title")
msg = tr("library.count_plural", count=fmt_int(1234))
cpu_text = fmt_percent(75.5, decimals=1)  # "75,5%" in pt_BR / "75.5%" in en_US
date_text = fmt_date("2026-12-21")        # "21/12/2026" in pt_BR / "12/21/2026" in en_US
```

## Dynamic UI Switching (No Restart)

Every window, view, overlay, and tray icon implements `retranslate_ui()` and connects to `get_language_manager().language_changed`.
Changing the language in **Settings → General → Language** immediately updates all visible widgets, menus, tooltips, overlays, and the LAN Remote web page while preserving active navigation and state, and persists `language` to `config.json`.

## Adding a New Language (e.g., Spanish, French, German, Japanese, Chinese)

1. Copy `locales/en_US.json` to `locales/es_ES.json` (or `fr_FR.json`, `de_DE.json`, `ja_JP.json`, `zh_CN.json`).
2. Update the `_meta` block (`code`, `bcp47`, `name`, `native_name`, `flag`, `decimal_sep`, `thousands_sep`, `date_format`, `datetime_format`).
3. Translate all string values while preserving every `{placeholder}` name verbatim.
4. Run `pytest tests/test_i18n.py -v` — `LanguageManager.validate_locales()` automatically verifies key parity, non-empty values, and placeholder consistency.
5. No changes to application logic are required — the new locale appears automatically in **Settings → General → Language**!
