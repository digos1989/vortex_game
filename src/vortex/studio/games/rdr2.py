"""Red Dead Redemption 2 game-specific adapter (read-only RAGE + declarative system.xml presets)."""
from __future__ import annotations

from pathlib import Path
from typing import List

from ...core.models import Game
from .base import ConfigModPreset, GameAdapter, GameAdapterSpec


class RDR2Adapter(GameAdapter):
    STEAM_APPID = "1174180"

    def matches(self, game: Game) -> bool:
        if game.platform.lower() == "steam" and str(game.platform_id) == self.STEAM_APPID:
            return True
        return "red dead redemption 2" in (game.title or "").lower()

    def discover_config_paths(self, game: Game) -> List[Path]:
        found: List[Path] = []
        candidates = [
            Path.home() / "Documents" / "Rockstar Games" / "Red Dead Redemption 2" / "Settings" / "system.xml",
        ]
        if game.install_dir:
            candidates.append(Path(game.install_dir) / "installscript.vdf")
        for c in candidates:
            if c.is_file():
                found.append(c)
        return found

    def describe(self, game: Game) -> GameAdapterSpec:
        return GameAdapterSpec(
            adapter_id="rdr2_rage",
            game_title="Red Dead Redemption 2",
            steam_appid=self.STEAM_APPID,
            engine_type="rage",
            supported_formats=[".xml (system.xml)", ".rpf (read-only metadata)"],
            supported_features=[
                "Read-only PE & RPF container inspection",
                "Declarative XML graphics/settings patching with byte-for-byte rollback",
            ],
            dependencies=["User Documents/Rockstar Games/Red Dead Redemption 2/Settings/system.xml"],
            limitations=[
                "RDR2.exe exhibits high section entropy (.text ~7.997); no unpacking or runtime bypass performed",
                "Proprietary .rpf archives are read-only metadata only",
                "No verified runtime trainer addresses bundled; Story Mode compatibility remains unconfirmed",
            ],
            config_paths_found=[str(p) for p in self.discover_config_paths(game)],
        )

    def get_supported_config_mods(self, game: Game) -> List[ConfigModPreset]:
        return [
            ConfigModPreset(
                id="rdr2_disable_motion_blur",
                name="Disable Motion Blur (system.xml)",
                description="Sets advancedGraphics/motionBlur@value to 'false' for sharper motion clarity.",
                target_filename="system.xml",
                overrides={"advancedGraphics/motionBlur@value": "false"},
            ),
            ConfigModPreset(
                id="rdr2_sharp_dlss",
                name="Enhanced DLSS Sharpening (system.xml)",
                description="Sets graphics/dlssSharpen@value to '0.600000' and disables FXAA.",
                target_filename="system.xml",
                overrides={
                    "graphics/dlssSharpen@value": "0.600000",
                    "graphics/fxaaEnabled@value": "false",
                },
            ),
        ]
