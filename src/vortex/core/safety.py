"""Single-player safety guard blocking anti-cheat and competitive online processes."""
from __future__ import annotations

from typing import List, Tuple

from ..localization import tr

BLOCKED_ANTI_CHEAT_KEYWORDS: Tuple[str, ...] = (
    "easyanticheat",
    "eac_launcher",
    "beservice",
    "bedaisy",
    "battleye",
    "vgk",
    "vgc",
    "vgtray",
    "faceit",
    "punkbuster",
    "pnkbstra",
    "pnkbstrb",
    "nprotect",
    "gamemon",
    "xigncode",
    "ricochet",
    "equ8",
    "mhyprot",
    "ace-base",
    "esrv",
)

BLOCKED_COMPETITIVE_EXES: Tuple[str, ...] = (
    "valorant",
    "fortniteclient",
    "cs2.exe",
    "csgo.exe",
    "league of legends",
    "riotclient",
    "r5apex",
    "overwatch.exe",
    "destiny2.exe",
    "rainbowsix",
    "tslgame.exe",
    "cod.exe",
    "modernwarfare",
    "dota2.exe",
    "rocketleague.exe",
    "deadbydaylight",
    "rustclient.exe",
    "escapefromtarkov",
    "thefinals",
)


class SafetyGuard:
    """Refuses memory attach on known anti-cheat or competitive multiplayer processes."""

    @staticmethod
    def get_blocklist() -> List[str]:
        return list(BLOCKED_ANTI_CHEAT_KEYWORDS) + list(BLOCKED_COMPETITIVE_EXES)

    @staticmethod
    def check_process(exe_name: str, pid: int = 0) -> Tuple[bool, str]:
        name_l = (exe_name or "").strip().lower()
        if not name_l:
            return False, tr("safety.empty_name")

        for kw in BLOCKED_ANTI_CHEAT_KEYWORDS:
            if kw in name_l:
                return False, tr("safety.blocked_anticheat", name=exe_name, kw=kw)

        for kw in BLOCKED_COMPETITIVE_EXES:
            if kw in name_l:
                return False, tr("safety.blocked_competitive", name=exe_name, kw=kw)

        # Check if known anti-cheat system drivers/services are actively protecting the game
        if pid > 0:
            try:
                import psutil

                proc_name = psutil.Process(pid).name().lower()
                for kw in BLOCKED_ANTI_CHEAT_KEYWORDS + BLOCKED_COMPETITIVE_EXES:
                    if kw in proc_name:
                        return False, tr("safety.blocked_pid", pid=pid, name=proc_name, kw=kw)
            except Exception:
                pass

        return True, tr("safety.allowed")
