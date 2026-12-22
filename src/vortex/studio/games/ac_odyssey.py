"""Assassin's Creed Odyssey game-specific adapter (read-only Anvil + declarative ACOdyssey.ini presets)."""
from __future__ import annotations

from pathlib import Path
from typing import List

from ...core.models import Game
from .base import ConfigModPreset, GameAdapter, GameAdapterSpec


class ACOdysseyAdapter(GameAdapter):
    STEAM_APPID = "812140"
    NEXUS_DOMAIN = "assassinscreedodyssey"
    NEXUS_GAME_ID = 2610

    # Format routing targets (own independent specification; no third-party code copied)
    FORMAT_TARGET_MAP = {
        ".forger2": "ForgerPatches",
        ".dds": "ResoRep/modded",
        ".asi": "scripts",
    }

    def matches(self, game: Game) -> bool:
        if game.platform.lower() == "steam" and str(game.platform_id) == self.STEAM_APPID:
            return True
        return "assassin's creed odyssey" in (game.title or "").lower() or "acodyssey" in (game.exe_path or "").lower()

    def discover_config_paths(self, game: Game) -> List[Path]:
        found: List[Path] = []
        candidates = [
            Path.home() / "Documents" / "Assassin's Creed Odyssey" / "ACOdyssey.ini",
        ]
        if game.install_dir:
            candidates.append(Path(game.install_dir) / "streaminginstall.ini")
        for c in candidates:
            if c.is_file():
                found.append(c)
        return found

    def describe(self, game: Game) -> GameAdapterSpec:
        return GameAdapterSpec(
            adapter_id="ac_odyssey_anvil",
            game_title="Assassin's Creed Odyssey",
            steam_appid=self.STEAM_APPID,
            engine_type="anvil",
            supported_formats=[
                ".forger2 (ForgerPatches/)",
                ".dds (ResoRep/modded/)",
                ".forge / .data (dlc_XX/ or root with backup)",
                "Extracted/ (AnvilToolkit layout)",
                "fomod/ModuleConfig.xml",
                ".ini (ACOdyssey.ini)",
                ".json (embedding/prefetch manifests)",
                ".zip (archives)",
            ],
            supported_features=[
                "Read-only PE & modular DLC layout inspection",
                "Smart ACO format routing with mandatory vanilla backup & rollback",
                "Declarative INI settings patching with byte-for-byte rollback",
                "Nexus Mods GraphQL v2 catalog integration (domain: assassinscreedodyssey)",
            ],
            dependencies=[
                "Forger Patch Manager (for .forger2)",
                "Resorep (for loose .dds textures)",
                "AnvilToolkit (for .forge/.data/Extracted)",
                "User Documents/Assassin's Creed Odyssey/ACOdyssey.ini",
            ],
            limitations=[
                "ACOdyssey.exe (~273 MB) has empty PE version strings and high section entropy (.pdata ~7.94)",
                ".forge archives are proprietary packed containers (metadata only)",
                "No verified runtime trainer addresses bundled; compatibility remains unconfirmed",
            ],
            config_paths_found=[str(p) for p in self.discover_config_paths(game)],
        )

    def get_supported_config_mods(self, game: Game) -> List[ConfigModPreset]:
        return [
            ConfigModPreset(
                id="aco_clean_image",
                name="Clean Image Preset (ACOdyssey.ini)",
                description="Disables Bloom and DOF for a crisper presentation.",
                target_filename="ACOdyssey.ini",
                overrides={"Graphics.Bloom": "0", "Graphics.DOF": "0"},
            ),
            ConfigModPreset(
                id="aco_fps_cap_60",
                name="60 FPS Cap Preset (ACOdyssey.ini)",
                description="Enables a clean 60 FPS frame cap inside Graphics settings.",
                target_filename="ACOdyssey.ini",
                overrides={"Graphics.MaxFPS": "60", "Graphics.IsFpsLimitEnabled": "1"},
            ),
        ]
