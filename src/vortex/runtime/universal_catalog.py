"""Universal multi-source trainer catalog with capability declarations and strict deduplication."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.models import ExternalTrainerEntry, Game
from ..services.catalog_manager import CatalogManager
from ..services.nexus_client import NexusModsClient, resolve_nexus_domain
from .protocol import (
    EVIDENCE_AUTHOR_DECLARED,
    MODE_CLASSIFIED_ONLY,
    MODE_NATIVE_API,
    MODE_TABLE_PARSER,
)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass(frozen=True)
class SourceCapabilities:
    source_id: str
    display_name: str
    base_url: str
    supports_api: bool
    supports_search: bool
    supports_direct_download: bool
    allows_redistribution: bool
    policy_note: str
    access_limits: str = ""


class BaseTrainerSourceConnector(ABC):
    """Independent connector contract for a trainer source."""

    @abstractmethod
    def capabilities(self) -> SourceCapabilities:
        """Declare exact capabilities, endpoints, limits, and redistribution policy."""

    @abstractmethod
    def search(self, game: Game, query: str = "") -> List[ExternalTrainerEntry]:
        """Return entries via authorized API or local cache only (never scrapes HTML)."""


class LocalCatalogConnector(BaseTrainerSourceConnector):
    def __init__(self, catalog_mgr: CatalogManager) -> None:
        self.catalog_mgr = catalog_mgr

    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            source_id="vortex_local",
            display_name="VORTEX Local Catalog",
            base_url="local://official_catalog.json",
            supports_api=True,
            supports_search=True,
            supports_direct_download=False,
            allows_redistribution=True,
            policy_note="Bundled offline-first VORTEX v2 declarative catalog.",
            access_limits="None (100% offline).",
        )

    def search(self, game: Game, query: str = "") -> List[ExternalTrainerEntry]:
        ql = query.strip().lower()
        out: List[ExternalTrainerEntry] = []
        for pkg in self.catalog_mgr.find_trainers_for_game(game):
            if ql and ql not in pkg.name.lower() and ql not in pkg.creator.lower():
                continue
            out.append(
                ExternalTrainerEntry(
                    id=f"local:{pkg.id}",
                    canonical_key=f"local:{pkg.id}@{pkg.trainer_version}",
                    game_title=pkg.game_title,
                    game_appid=str(pkg.game_match.get("steam_appid", "")),
                    name=pkg.name,
                    author=pkg.creator,
                    version=pkg.trainer_version,
                    integration_mode=MODE_NATIVE_API,
                    file_sha256=pkg.integrity_sha256,
                    sources_json=json.dumps([{"source": "vortex_local", "url": "local://official_catalog.json"}]),
                    compat_level=EVIDENCE_AUTHOR_DECLARED,
                    security_risk="low",
                    features_json=json.dumps([{"id": o.id, "name": o.name, "category": o.category} for o in pkg.options]),
                    updated_at=pkg.updated_at or now_iso(),
                )
            )
        return out


class NexusTrainerConnector(BaseTrainerSourceConnector):
    """Uses existing NexusModsClient official GraphQL v2 API (kept separate from Mod Installer rules)."""

    def __init__(self, nexus_client: NexusModsClient) -> None:
        self.nexus_client = nexus_client

    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            source_id="nexus_mods",
            display_name="Nexus Mods (Official API)",
            base_url="https://www.nexusmods.com",
            supports_api=True,
            supports_search=True,
            supports_direct_download=False,
            allows_redistribution=False,
            policy_note="Uses official GraphQL v2 read API only; direct downloads require user API key + Premium/nxm://.",
            access_limits="Nexus API rate limits; zero HTML scraping.",
        )

    def search(self, game: Game, query: str = "") -> List[ExternalTrainerEntry]:
        dom = resolve_nexus_domain(game)
        results: List[ExternalTrainerEntry] = []
        seen_ids: set[int] = set()
        keywords = [query.strip()] if query.strip() else ["trainer", "cheat"]
        for kw in keywords:
            mods, _tot, _cached, _msg = self.nexus_client.search_mods(dom, query=kw, count=10)
            for m in mods:
                if m.mod_id in seen_ids:
                    continue
                seen_ids.add(m.mod_id)
                is_table = "table" in m.name.lower() or "cheat" in m.name.lower()
                results.append(
                    ExternalTrainerEntry(
                        id=f"nexus:{dom}:{m.mod_id}",
                        canonical_key=f"meta:{_norm(m.name)}|{_norm(m.author)}|{_norm(m.version)}|0",
                        game_title=game.title,
                        game_appid=str(game.platform_id or ""),
                        name=m.name,
                        author=m.author,
                        version=m.version,
                        integration_mode=MODE_TABLE_PARSER if is_table else MODE_CLASSIFIED_ONLY,
                        sources_json=json.dumps([{"source": "nexus_mods", "url": m.page_url}]),
                        page_url=m.page_url,
                        compat_level=EVIDENCE_AUTHOR_DECLARED,
                        security_risk="medium",
                        updated_at=m.updated_at or now_iso(),
                    )
                )
        return results


class _BrowserDirectoryConnector(BaseTrainerSourceConnector):
    """Honest browser-assisted connector for legacy archive sites without official public APIs."""

    def __init__(self, spec: SourceCapabilities) -> None:
        self._spec = spec

    def capabilities(self) -> SourceCapabilities:
        return self._spec

    def search(self, game: Game, query: str = "") -> List[ExternalTrainerEntry]:
        # No unauthorized scraping: users open the source in their browser and import manually.
        return []


class GameCopyWorldConnector(_BrowserDirectoryConnector):
    def __init__(self) -> None:
        super().__init__(
            SourceCapabilities(
                source_id="gamecopyworld",
                display_name="GameCopyWorld",
                base_url="https://gamecopyworld.com",
                supports_api=False,
                supports_search=False,
                supports_direct_download=False,
                allows_redistribution=False,
                policy_note="Browser-assisted reference only — no public API; download manually and inspect before use.",
                access_limits="Zero automated scraping.",
            )
        )


class TrainersCityConnector(_BrowserDirectoryConnector):
    def __init__(self) -> None:
        super().__init__(
            SourceCapabilities(
                source_id="trainerscity",
                display_name="Trainers City",
                base_url="https://www.trainerscity.com",
                supports_api=False,
                supports_search=False,
                supports_direct_download=False,
                allows_redistribution=False,
                policy_note="Browser-assisted reference only — no public API; download manually and inspect before use.",
                access_limits="Zero automated scraping.",
            )
        )


class MegaGamesConnector(_BrowserDirectoryConnector):
    def __init__(self) -> None:
        super().__init__(
            SourceCapabilities(
                source_id="megagames",
                display_name="MegaGames",
                base_url="https://megagames.com/trainers",
                supports_api=False,
                supports_search=False,
                supports_direct_download=False,
                allows_redistribution=False,
                policy_note="Browser-assisted reference only — no public API; download manually and inspect before use.",
                access_limits="Zero automated scraping.",
            )
        )


class GGManiaConnector(_BrowserDirectoryConnector):
    def __init__(self) -> None:
        super().__init__(
            SourceCapabilities(
                source_id="ggmania",
                display_name="GGMania",
                base_url="https://www.ggmania.com",
                supports_api=False,
                supports_search=False,
                supports_direct_download=False,
                allows_redistribution=False,
                policy_note="Browser-assisted reference only — no public API; download manually and inspect before use.",
                access_limits="Zero automated scraping.",
            )
        )


def compute_canonical_key(entry: ExternalTrainerEntry) -> str:
    """Strict deduplication key: exact SHA-256, OR exact (name, author, version, size>0).

    Never conflates trainers that merely share a similar name!
    """
    sha = (entry.file_sha256 or "").strip().lower()
    if len(sha) == 64:
        return f"sha256:{sha}"
    nm = _norm(entry.name)
    au = _norm(entry.author)
    ver = _norm(entry.version)
    sz = int(entry.file_size or 0)
    if nm and au and ver and sz > 0:
        return f"exact:{nm}|{au}|{ver}|{sz}"
    # Unique per source URL / id when identity cannot be proven equal
    src_tag = (entry.page_url or entry.id or entry.name).strip().lower()
    return f"uniq:{src_tag}|{nm}|{ver}"


def deduplicate_entries(entries: List[ExternalTrainerEntry]) -> List[ExternalTrainerEntry]:
    """Group proven-identical trainer entries into a single record listing all originating sources."""
    merged: Dict[str, ExternalTrainerEntry] = {}
    for e in entries:
        key = compute_canonical_key(e)
        e.canonical_key = key
        if key not in merged:
            merged[key] = e
            continue
        base = merged[key]
        try:
            s_base = json.loads(base.sources_json or "[]")
        except Exception:
            s_base = []
        try:
            s_new = json.loads(e.sources_json or "[]")
        except Exception:
            s_new = []
        seen = {(x.get("source"), x.get("url")) for x in s_base if isinstance(x, dict)}
        for item in s_new:
            if isinstance(item, dict) and (item.get("source"), item.get("url")) not in seen:
                s_base.append(item)
                seen.add((item.get("source"), item.get("url")))
        base.sources_json = json.dumps(s_base, ensure_ascii=False)
        if not base.local_path and e.local_path:
            base.local_path = e.local_path
        if not base.page_url and e.page_url:
            base.page_url = e.page_url
    return list(merged.values())


class UniversalTrainerCatalog:
    """Aggregates authorized connectors with strict deduplication and SQLite persistence."""

    def __init__(
        self,
        db: Database,
        catalog_mgr: CatalogManager,
        nexus_client: Optional[NexusModsClient] = None,
    ) -> None:
        self.db = db
        self.connectors: List[BaseTrainerSourceConnector] = [
            LocalCatalogConnector(catalog_mgr),
        ]
        if nexus_client is not None:
            self.connectors.append(NexusTrainerConnector(nexus_client))
        self.connectors.extend([
            GameCopyWorldConnector(),
            TrainersCityConnector(),
            MegaGamesConnector(),
            GGManiaConnector(),
        ])

    def list_capabilities(self) -> List[SourceCapabilities]:
        return [c.capabilities() for c in self.connectors]

    def search_game(self, game: Game, query: str = "", *, include_remote: bool = True) -> List[ExternalTrainerEntry]:
        collected: List[ExternalTrainerEntry] = list(
            self.db.list_external_trainers(game_appid=str(game.platform_id or ""), game_title=game.title)
        )
        for conn in self.connectors:
            caps = conn.capabilities()
            if not caps.supports_search:
                continue
            if not include_remote and caps.source_id != "vortex_local":
                continue
            try:
                collected.extend(conn.search(game, query=query))
            except Exception:
                continue
        deduped = deduplicate_entries(collected)
        for entry in deduped:
            if not entry.canonical_key:
                entry.canonical_key = compute_canonical_key(entry)
            if not entry.id:
                entry.id = new_id()
            self.db.upsert_external_trainer(entry)
        return deduped

    def register_local_entry(self, entry: ExternalTrainerEntry) -> ExternalTrainerEntry:
        entry.canonical_key = compute_canonical_key(entry)
        if not entry.id:
            entry.id = new_id()
        entry.updated_at = now_iso()
        self.db.upsert_external_trainer(entry)
        return entry
