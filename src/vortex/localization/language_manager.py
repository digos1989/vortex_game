"""Central LanguageManager: locale discovery, Windows auto-detection, live switching & validation."""
from __future__ import annotations

import ctypes
import json
import locale
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QObject, Signal

from ..core.config import get_resource_path
from ..core.logger import get_logger

logger = get_logger("localization")

DEFAULT_LANGUAGE = "en_US"
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


@dataclass(frozen=True)
class LanguageInfo:
    code: str
    bcp47: str
    name: str
    native_name: str
    flag: str
    decimal_sep: str = "."
    thousands_sep: str = ","
    date_format: str = "%m/%d/%Y"
    datetime_format: str = "%m/%d/%Y %H:%M"

    @property
    def display_label(self) -> str:
        return f"{self.flag}  {self.native_name}" if self.flag else self.native_name


def _get_locales_dir() -> Path:
    bundled = get_resource_path("localization", "locales")
    if bundled.exists() and any(bundled.glob("*.json")):
        return bundled
    return Path(__file__).resolve().parent / "locales"


def detect_system_language(
    lcid_override: Optional[int] = None,
    locale_override: Optional[str] = None,
) -> str:
    """Detect Windows UI language on first run.

    - Portuguese (Brazil) -> 'pt_BR'
    - English (any region) -> 'en_US'
    - Any other unsupported language -> 'en_US' fallback
    """
    if locale_override:
        loc_norm = locale_override.strip().lower().replace("-", "_")
        if loc_norm.startswith("pt_br") or loc_norm == "pt":
            return "pt_BR"
        if loc_norm.startswith("en"):
            return "en_US"
        return DEFAULT_LANGUAGE

    if lcid_override is not None:
        lcid = int(lcid_override)
        primary = lcid & 0x3FF
        if lcid == 0x0416 or primary == 0x16:
            return "pt_BR" if lcid == 0x0416 else DEFAULT_LANGUAGE
        if primary == 0x09:
            return "en_US"
        return DEFAULT_LANGUAGE

    if sys.platform == "win32":
        try:
            lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            primary = lcid & 0x3FF
            if lcid == 0x0416:
                return "pt_BR"
            if primary == 0x09:
                return "en_US"
            return DEFAULT_LANGUAGE
        except Exception:
            pass

    try:
        sys_loc = (locale.getlocale()[0] or "").lower().replace("-", "_")
        if sys_loc.startswith("pt_br"):
            return "pt_BR"
        if sys_loc.startswith("en"):
            return "en_US"
    except Exception:
        pass
    return DEFAULT_LANGUAGE


def _flatten_keys(data: dict, prefix: str = "") -> Dict[str, str]:
    flat: Dict[str, str] = {}
    for k, v in data.items():
        if k == "_meta" and not prefix:
            continue
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_keys(v, full))
        elif isinstance(v, str):
            flat[full] = v
    return flat


class _SafeFormatDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class LanguageManager(QObject):
    """Singleton localization manager with live Qt signal notification."""

    language_changed = Signal(str)

    def __init__(self, locales_dir: Optional[Path] = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.locales_dir = locales_dir or _get_locales_dir()
        self._cache: Dict[str, Dict[str, str]] = {}
        self._meta_cache: Dict[str, LanguageInfo] = {}
        self._missing_logged: Set[str] = set()
        self._current_code: str = DEFAULT_LANGUAGE
        self._discover_metadata()
        self._ensure_loaded(DEFAULT_LANGUAGE)

    def _discover_metadata(self) -> None:
        self._meta_cache.clear()
        if not self.locales_dir.exists():
            return
        for path in sorted(self.locales_dir.glob("*.json")):
            code = path.stem
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                meta = raw.get("_meta", {}) if isinstance(raw, dict) else {}
                info = LanguageInfo(
                    code=str(meta.get("code", code)),
                    bcp47=str(meta.get("bcp47", code.replace("_", "-"))),
                    name=str(meta.get("name", code)),
                    native_name=str(meta.get("native_name", code)),
                    flag=str(meta.get("flag", "")),
                    decimal_sep=str(meta.get("decimal_sep", ".")),
                    thousands_sep=str(meta.get("thousands_sep", ",")),
                    date_format=str(meta.get("date_format", "%m/%d/%Y")),
                    datetime_format=str(meta.get("datetime_format", "%m/%d/%Y %H:%M")),
                )
                self._meta_cache[info.code] = info
            except Exception as exc:
                logger.warning("Failed reading locale metadata from %s: %s", path.name, exc)

    def _ensure_loaded(self, code: str) -> Dict[str, str]:
        if code in self._cache:
            return self._cache[code]
        path = self.locales_dir / f"{code}.json"
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            flat = _flatten_keys(raw if isinstance(raw, dict) else {})
            self._cache[code] = flat
            return flat
        except Exception as exc:
            logger.error("Failed loading locale '%s': %s", code, exc)
            self._cache[code] = {}
            return {}

    @property
    def current_language(self) -> str:
        return self._current_code

    def available_languages(self) -> List[LanguageInfo]:
        langs = list(self._meta_cache.values())
        # Keep pt_BR and en_US ordered cleanly first, then any future locales alphabetically
        order = {"pt_BR": 0, "en_US": 1}
        langs.sort(key=lambda l: (order.get(l.code, 10), l.native_name.lower()))
        return langs

    def get_meta(self, code: Optional[str] = None) -> LanguageInfo:
        c = code or self._current_code
        if c in self._meta_cache:
            return self._meta_cache[c]
        if DEFAULT_LANGUAGE in self._meta_cache:
            return self._meta_cache[DEFAULT_LANGUAGE]
        return LanguageInfo(code=DEFAULT_LANGUAGE, bcp47="en-US", name="English", native_name="English (United States)", flag="🇺🇸")

    def set_language(self, code: str, emit_if_same: bool = False) -> bool:
        norm = (code or "").strip().replace("-", "_")
        if norm not in self._meta_cache:
            if not (self.locales_dir / f"{norm}.json").exists():
                logger.warning("Unsupported locale '%s', falling back to '%s'", code, DEFAULT_LANGUAGE)
                norm = DEFAULT_LANGUAGE
            else:
                self._discover_metadata()

        changed = norm != self._current_code
        self._ensure_loaded(norm)
        self._current_code = norm
        if changed or emit_if_same:
            logger.info("Active language set to '%s'", norm)
            self.language_changed.emit(norm)
        return changed or emit_if_same

    def translate(self, key: str, **kwargs) -> str:
        active = self._ensure_loaded(self._current_code)
        text = active.get(key)
        if text is None:
            fallback = self._ensure_loaded(DEFAULT_LANGUAGE)
            text = fallback.get(key)
            if text is None:
                miss_id = f"{self._current_code}:{key}"
                if miss_id not in self._missing_logged:
                    self._missing_logged.add(miss_id)
                    logger.warning("Missing translation key: '%s' (%s)", key, self._current_code)
                text = key
        if kwargs:
            try:
                return text.format_map(_SafeFormatDict(**kwargs))
            except Exception:
                return text
        return text

    def validate_locales(self) -> dict:
        """Validate key parity, non-empty values, and placeholder parity against en_US."""
        self._discover_metadata()
        ref = self._ensure_loaded(DEFAULT_LANGUAGE)
        ref_keys = set(ref.keys())
        report: dict = {"reference": DEFAULT_LANGUAGE, "reference_count": len(ref_keys), "locales": {}}

        for code in sorted(self._meta_cache.keys()):
            if code == DEFAULT_LANGUAGE:
                continue
            cur = self._ensure_loaded(code)
            cur_keys = set(cur.keys())
            missing = sorted(ref_keys - cur_keys)
            extra = sorted(cur_keys - ref_keys)
            empty = sorted(k for k, v in cur.items() if not v.strip())
            placeholder_mismatches: List[str] = []
            for k in sorted(ref_keys & cur_keys):
                rp = set(_PLACEHOLDER_RE.findall(ref[k]))
                cp = set(_PLACEHOLDER_RE.findall(cur[k]))
                if rp != cp:
                    placeholder_mismatches.append(f"{k}: expected {sorted(rp)}, got {sorted(cp)}")
            report["locales"][code] = {
                "count": len(cur_keys),
                "missing_keys": missing,
                "extra_keys": extra,
                "empty_values": empty,
                "placeholder_mismatches": placeholder_mismatches,
                "valid": not (missing or extra or empty or placeholder_mismatches),
            }
        report["all_valid"] = all(info["valid"] for info in report["locales"].values())
        return report


_singleton: Optional[LanguageManager] = None


def get_language_manager() -> LanguageManager:
    global _singleton
    if _singleton is None:
        _singleton = LanguageManager()
    return _singleton
