"""Multi-launcher game scanner (Steam, Epic, GOG, EA, Ubisoft, custom folders) with offline artwork."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.config import AppConfig
from ..core.database import Database, new_id
from ..core.logger import get_logger
from ..core.models import Game

logger = get_logger("services.game_scanner")

_BAD_EXE_KEYWORDS = (
    "unins",
    "setup",
    "install",
    "redist",
    "vcredist",
    "dxsetup",
    "crash",
    "report",
    "helper",
    "updater",
    "launcher_helper",
    "easyanticheat",
    "battleye",
    "beservice",
    "dotnet",
    "unitycrashhandler",
    "ue4prereq",
    "ueprereq",
    "vc_redist",
    "directx",
    "cefprocess",
    "webhelper",
)


def parse_vdf(text: str) -> Dict:
    """Parse Valve KeyValues (VDF / ACF) text into nested dicts."""
    tokens = re.findall(r'"((?:\\.|[^"\\])*)"|(\{)|(\})', text)
    pos = 0

    def _parse_obj() -> Dict:
        nonlocal pos
        obj: Dict = {}
        while pos < len(tokens):
            s_val, lbrace, rbrace = tokens[pos]
            if rbrace:
                pos += 1
                return obj
            if lbrace:
                pos += 1
                _parse_obj()
                continue
            key = s_val.replace('\\"', '"').replace("\\\\", "\\")
            pos += 1
            if pos >= len(tokens):
                break
            nv, nl, nr = tokens[pos]
            if nl:
                pos += 1
                obj[key] = _parse_obj()
            elif nr:
                break
            else:
                obj[key] = nv.replace('\\"', '"').replace("\\\\", "\\")
                pos += 1
        return obj

    return _parse_obj()


def find_best_executable(install_dir: str, title: str = "") -> str:
    """Heuristically pick the main game executable inside install_dir."""
    root = Path(install_dir)
    if not root.exists() or not root.is_dir():
        return ""

    title_words = [w for w in re.split(r"[^a-z0-9]+", title.lower()) if len(w) >= 3]
    best_path = ""
    best_score = -10_000

    # Walk up to depth 3 to keep scan instant
    candidates: List[Path] = []
    for cur_root, dirs, files in os.walk(root):
        rel_depth = len(Path(cur_root).relative_to(root).parts)
        if rel_depth >= 3:
            dirs[:] = []
        # Skip obvious non-game subdirs
        dirs[:] = [
            d for d in dirs if d.lower() not in ("_commonredist", "directx", "redist", "support", "tools", "__pycache__")
        ]
        for fname in files:
            if fname.lower().endswith(".exe"):
                candidates.append(Path(cur_root) / fname)
        if len(candidates) > 120:
            break

    for p in candidates:
        name_l = p.stem.lower()
        full_l = str(p).lower()
        if any(bad in name_l or bad in full_l for bad in _BAD_EXE_KEYWORDS):
            continue
        score = 0
        try:
            size_mb = p.stat().st_size / (1024 * 1024)
            score += min(60, int(size_mb * 2))
        except OSError:
            continue
        if "win64-shipping" in name_l:
            score += 45
        if title_words:
            matches = sum(1 for w in title_words if w in name_l)
            score += matches * 25
        depth = len(p.relative_to(root).parts)
        score -= depth * 5
        if score > best_score:
            best_score = score
            best_path = str(p)

    return best_path


def _find_steam_root() -> Optional[Path]:
    if sys.platform == "win32":
        import winreg

        reg_checks = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
        for hive, subkey, valname in reg_checks:
            try:
                with winreg.OpenKey(hive, subkey) as k:
                    val, _ = winreg.QueryValueEx(k, valname)
                    if val and Path(val).exists():
                        return Path(val)
            except OSError:
                continue
    fallback = Path(r"C:\Program Files (x86)\Steam")
    return fallback if fallback.exists() else None


def _find_steam_artwork(steam_root: Path, app_id: str) -> Tuple[str, str]:
    cache = steam_root / "appcache" / "librarycache"
    cover = ""
    hero = ""

    app_dir = cache / app_id
    cover_candidates = [
        app_dir / "library_600x900.jpg",
        app_dir / "library_capsule.jpg",
        app_dir / "header.jpg",
        cache / f"{app_id}_library_600x900.jpg",
        cache / f"{app_id}_library_capsule.jpg",
        cache / f"{app_id}_header.jpg",
    ]
    hero_candidates = [
        app_dir / "library_hero.jpg",
        app_dir / "header.jpg",
        cache / f"{app_id}_library_hero.jpg",
        cache / f"{app_id}_header.jpg",
    ]
    for c in cover_candidates:
        if c.exists():
            cover = str(c)
            break
    for h in hero_candidates:
        if h.exists():
            hero = str(h)
            break
    if not cover and app_dir.exists():
        for f in app_dir.iterdir():
            if f.suffix.lower() in (".jpg", ".png") and "blur" not in f.name.lower():
                cover = str(f)
                break
    return cover, hero


def scan_steam_games(excluded_ids: set[str]) -> List[Game]:
    steam_root = _find_steam_root()
    if not steam_root:
        return []

    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    library_dirs: List[Path] = [steam_root]
    if vdf_path.exists():
        try:
            data = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="ignore"))
            folders = data.get("libraryfolders", data)
            for val in folders.values():
                if isinstance(val, dict) and "path" in val:
                    p = Path(val["path"])
                    if p.exists() and p not in library_dirs:
                        library_dirs.append(p)
        except Exception as exc:
            logger.warning("Failed parsing libraryfolders.vdf: %s", exc)

    seen_ids: set[str] = set()
    games: List[Game] = []
    for lib in library_dirs:
        steamapps = lib / "steamapps"
        if not steamapps.exists():
            continue
        for acf in steamapps.glob("appmanifest_*.acf"):
            try:
                parsed = parse_vdf(acf.read_text(encoding="utf-8", errors="ignore"))
                appstate = parsed.get("AppState", parsed)
                app_id = str(appstate.get("appid", "")).strip()
                name = str(appstate.get("name", "")).strip()
                installdir = str(appstate.get("installdir", "")).strip()
                if not app_id or not name or app_id in excluded_ids or app_id in seen_ids:
                    continue
                if "redist" in name.lower() or "proton" in name.lower() or "linux runtime" in name.lower():
                    continue
                full_dir = steamapps / "common" / installdir
                if not full_dir.exists():
                    continue
                seen_ids.add(app_id)
                cover, hero = _find_steam_artwork(steam_root, app_id)
                exe_path = find_best_executable(str(full_dir), name)
                games.append(
                    Game(
                        id=new_id(),
                        title=name,
                        platform="Steam",
                        platform_id=app_id,
                        install_dir=str(full_dir),
                        exe_path=exe_path,
                        launch_uri=f"steam://rungameid/{app_id}",
                        cover_path=cover,
                        hero_path=hero,
                    )
                )
            except Exception as exc:
                logger.warning("Error reading %s: %s", acf, exc)
    logger.info("Steam scan found %d games", len(games))
    return games


def parse_epic_manifest(item_path: Path) -> Optional[Game]:
    try:
        raw = json.loads(item_path.read_text(encoding="utf-8", errors="ignore"))
        install_loc = str(raw.get("InstallLocation", "")).strip()
        title = str(raw.get("DisplayName", "")).strip()
        app_name = str(raw.get("AppName", "")).strip()
        launch_exe = str(raw.get("LaunchExecutable", "")).strip()
        if not title or not install_loc or not Path(install_loc).exists():
            return None
        exe_path = str(Path(install_loc) / launch_exe) if launch_exe else find_best_executable(install_loc, title)
        if exe_path and not Path(exe_path).exists():
            exe_path = find_best_executable(install_loc, title)
        return Game(
            id=new_id(),
            title=title,
            platform="Epic",
            platform_id=app_name or title,
            install_dir=install_loc,
            exe_path=exe_path,
            launch_uri=f"com.epicgames.launcher://apps/{app_name}?action=launch&silent=true" if app_name else "",
        )
    except Exception:
        return None


def scan_epic_games() -> List[Game]:
    manifests = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")
    if not manifests.exists():
        return []
    games: List[Game] = []
    for item in manifests.glob("*.item"):
        g = parse_epic_manifest(item)
        if g:
            games.append(g)
    logger.info("Epic scan found %d games", len(games))
    return games


def scan_gog_games() -> List[Game]:
    if sys.platform != "win32":
        return []
    import winreg

    games: List[Game] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games") as root:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, idx)
                    idx += 1
                    with winreg.OpenKey(root, sub) as gk:
                        def _gv(name: str) -> str:
                            try:
                                v, _ = winreg.QueryValueEx(gk, name)
                                return str(v or "").strip()
                            except OSError:
                                return ""

                        title = _gv("gameName") or _gv("GAMENAME")
                        install_dir = _gv("path") or _gv("PATH")
                        exe = _gv("exe") or _gv("EXE")
                        if title and install_dir and Path(install_dir).exists():
                            games.append(
                                Game(
                                    id=new_id(),
                                    title=title,
                                    platform="GOG",
                                    platform_id=sub,
                                    install_dir=install_dir,
                                    exe_path=exe if exe and Path(exe).exists() else find_best_executable(install_dir, title),
                                )
                            )
                except OSError:
                    break
    except OSError:
        return []
    logger.info("GOG scan found %d games", len(games))
    return games


def scan_ubisoft_games() -> List[Game]:
    if sys.platform != "win32":
        return []
    import winreg

    games: List[Game] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs") as root:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, idx)
                    idx += 1
                    with winreg.OpenKey(root, sub) as gk:
                        install_dir, _ = winreg.QueryValueEx(gk, "InstallDir")
                        install_dir = str(install_dir or "").strip()
                        if install_dir and Path(install_dir).exists():
                            title = Path(install_dir).name
                            games.append(
                                Game(
                                    id=new_id(),
                                    title=title,
                                    platform="Ubisoft",
                                    platform_id=sub,
                                    install_dir=install_dir,
                                    exe_path=find_best_executable(install_dir, title),
                                    launch_uri=f"uplay://launch/{sub}/0",
                                )
                            )
                except OSError:
                    break
    except OSError:
        return []
    return games


def scan_custom_dirs(dirs: List[str]) -> List[Game]:
    games: List[Game] = []
    for raw_dir in dirs:
        base = Path(raw_dir)
        if not base.exists() or not base.is_dir():
            continue
        for child in base.iterdir():
            if child.is_dir():
                exe = find_best_executable(str(child), child.name)
                if exe:
                    games.append(
                        Game(
                            id=new_id(),
                            title=child.name,
                            platform="Custom",
                            platform_id=str(child).lower(),
                            install_dir=str(child),
                            exe_path=exe,
                        )
                    )
    return games


def scan_and_merge_library(db: Database, config: AppConfig) -> Tuple[int, int]:
    """Scan all supported launchers and merge into SQLite preserving user data.

    Returns (added_count, updated_count).
    """
    excluded = set(str(x) for x in config.excluded_steam_app_ids)
    discovered: List[Game] = []
    discovered.extend(scan_steam_games(excluded))
    discovered.extend(scan_epic_games())
    discovered.extend(scan_gog_games())
    discovered.extend(scan_ubisoft_games())
    discovered.extend(scan_custom_dirs(config.custom_game_dirs))

    added = 0
    updated = 0
    for g in discovered:
        existing = db.find_game_by_platform(g.platform, g.platform_id)
        if existing is None:
            db.upsert_game(g)
            added += 1
        else:
            changed = False
            if not existing.exe_path and g.exe_path:
                existing.exe_path = g.exe_path
                changed = True
            if not existing.cover_path and g.cover_path:
                existing.cover_path = g.cover_path
                changed = True
            if not existing.hero_path and g.hero_path:
                existing.hero_path = g.hero_path
                changed = True
            if changed:
                db.upsert_game(existing)
                updated += 1
    logger.info("Library scan complete: +%d added, ~%d updated", added, updated)
    return added, updated
