"""Offline-first updatable Mod Suggestions catalog service."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from ..core.config import get_data_dir, get_resource_path
from ..core.database import new_id
from ..core.logger import get_logger
from ..core.models import TrainerMod

logger = get_logger("services.mod_catalog")


@dataclass(frozen=True)
class ModSuggestion:
    id: str
    game: str
    category: str
    playstyle: str
    mod_type: str
    value_type: str
    target_value: str
    min_value: float
    max_value: float
    step: float
    hotkey: str
    name_en: str
    name_pt: str
    desc_en: str
    desc_pt: str

    def display_name(self, lang: str) -> str:
        return self.name_pt if lang.startswith("pt") else self.name_en

    def display_desc(self, lang: str) -> str:
        return self.desc_pt if lang.startswith("pt") else self.desc_en


def _parse_items(raw: dict) -> List[ModSuggestion]:
    items: List[ModSuggestion] = []
    for entry in raw.get("suggestions", []):
        try:
            items.append(
                ModSuggestion(
                    id=str(entry.get("id", new_id())),
                    game=str(entry.get("game", "Universal")),
                    category=str(entry.get("category", "Player")),
                    playstyle=str(entry.get("playstyle", "assist")),
                    mod_type=str(entry.get("mod_type", "toggle_freeze")),
                    value_type=str(entry.get("value_type", "float")),
                    target_value=str(entry.get("target_value", "100")),
                    min_value=float(entry.get("min_value", 0.0)),
                    max_value=float(entry.get("max_value", 1000.0)),
                    step=float(entry.get("step", 1.0)),
                    hotkey=str(entry.get("hotkey", "")),
                    name_en=str(entry.get("name_en", entry.get("name", "Mod"))),
                    name_pt=str(entry.get("name_pt", entry.get("name_en", entry.get("name", "Mod")))),
                    desc_en=str(entry.get("desc_en", entry.get("description", ""))),
                    desc_pt=str(entry.get("desc_pt", entry.get("desc_en", entry.get("description", "")))),
                )
            )
        except Exception:
            continue
    return items


class ModCatalogService:
    """Loads bundled offline mod suggestions plus optional user-imported catalog updates."""

    def __init__(self, user_catalog_path: Path | None = None) -> None:
        self.user_catalog_path = user_catalog_path or (get_data_dir() / "cache" / "mod_suggestions_user.json")
        self._items: List[ModSuggestion] = []
        self.reload()

    def _bundled_path(self) -> Path:
        bundled = get_resource_path("data", "mod_suggestions.json")
        if bundled.exists():
            return bundled
        return Path(__file__).resolve().parents[1] / "data" / "mod_suggestions.json"

    def reload(self) -> None:
        merged: dict[str, ModSuggestion] = {}
        for path in (self._bundled_path(), self.user_catalog_path):
            if not path.exists():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                for item in _parse_items(raw):
                    merged[item.id] = item
            except Exception as exc:
                logger.warning("Failed loading mod catalog %s: %s", path.name, exc)
        self._items = list(merged.values())

    def get_suggestions(
        self,
        game_title: str = "",
        playstyle: str = "all",
        query: str = "",
        lang: str = "en_US",
    ) -> List[ModSuggestion]:
        gt = (game_title or "").strip().lower()
        ps = (playstyle or "all").strip().lower()
        q = (query or "").strip().lower()

        matched: List[ModSuggestion] = []
        for s in self._items:
            sg = s.game.strip().lower()
            is_universal = sg == "universal"
            is_game_match = bool(gt) and (sg == gt or gt in sg or sg in gt)
            if not is_universal and not is_game_match:
                continue
            if ps != "all" and s.playstyle.lower() != ps:
                continue
            if q:
                hay = f"{s.display_name(lang)} {s.display_desc(lang)} {s.category} {s.game}".lower()
                if q not in hay:
                    continue
            matched.append(s)

        # Put game-specific suggestions first, then universal
        matched.sort(key=lambda s: (s.game.lower() == "universal", s.category, s.display_name(lang).lower()))
        return matched

    def import_catalog_file(self, src_path: Path) -> Tuple[bool, str, int]:
        try:
            raw = json.loads(src_path.read_text(encoding="utf-8"))
            items = _parse_items(raw)
            if not items:
                return False, "No valid suggestions found in catalog file.", 0
            existing: dict[str, dict] = {}
            if self.user_catalog_path.exists():
                try:
                    prev = json.loads(self.user_catalog_path.read_text(encoding="utf-8"))
                    for e in prev.get("suggestions", []):
                        if isinstance(e, dict) and e.get("id"):
                            existing[str(e["id"])] = e
                except Exception:
                    pass
            for e in raw.get("suggestions", []):
                if isinstance(e, dict) and e.get("id"):
                    existing[str(e["id"])] = e
            self.user_catalog_path.parent.mkdir(parents=True, exist_ok=True)
            self.user_catalog_path.write_text(
                json.dumps(
                    {"format": "vortex-catalog-v1", "suggestions": list(existing.values())},
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.reload()
            return True, f"Updated catalog with {len(items)} suggestions.", len(items)
        except Exception as exc:
            return False, f"Invalid catalog JSON: {exc}", 0

    @staticmethod
    def build_trainer_mod(game_id: str, suggestion: ModSuggestion, lang: str = "en_US") -> TrainerMod:
        return TrainerMod(
            id=new_id(),
            game_id=game_id,
            name=suggestion.display_name(lang),
            category=suggestion.category,
            mod_type=suggestion.mod_type,
            value_type=suggestion.value_type,
            address_expr="0x0",
            target_value=suggestion.target_value,
            min_value=suggestion.min_value,
            max_value=suggestion.max_value,
            step=suggestion.step,
            hotkey=suggestion.hotkey,
            enabled=False,
            description=suggestion.display_desc(lang),
            playstyle=suggestion.playstyle,
            pinned=False,
        )
