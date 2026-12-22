"""VORTEX Nexus Mods Integration — Official GraphQL v2 & REST v1 client + Windows DPAPI credential vault.

Design constraints:
- Uses ONLY official documented Nexus Mods APIs (`api.nexusmods.com/v2/graphql` and `api.nexusmods.com/v1/`).
- No HTML scraping, no undocumented private endpoints, no hardcoded API keys.
- Offline-first: caches catalog results & file lists in SQLite (`external_mods`, `external_mod_files`).
- Never executes downloaded files.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QThread, Signal

from ..core.config import get_data_dir
from ..core.database import Database, now_iso
from ..core.logger import get_logger
from ..core.models import ExternalMod, ExternalModFile, Game

logger = get_logger("services.nexus_client")

NEXUS_GRAPHQL_URL = "https://api.nexusmods.com/v2/graphql"
NEXUS_REST_BASE = "https://api.nexusmods.com/v1"
NEXUS_USER_AGENT = "VORTEX-GameCompanion/1.0.0"
MAX_DOWNLOAD_BYTES = 250 * 1024 * 1024  # 250 MB safety limit

_STEAM_TO_NEXUS_DOMAIN: Dict[str, str] = {
    "812140": "assassinscreedodyssey",
    "1174180": "reddeadredemption2",
    "1091500": "cyberpunk2077",
    "1245620": "eldenring",
    "367520": "hollowknight",
    "582160": "assassinscreedorigins",
    "2208920": "assassinscreedvalhalla",
}

_TITLE_TO_NEXUS_DOMAIN: Dict[str, str] = {
    "assassins creed odyssey": "assassinscreedodyssey",
    "red dead redemption 2": "reddeadredemption2",
    "cyberpunk 2077": "cyberpunk2077",
    "elden ring": "eldenring",
    "hollow knight": "hollowknight",
}

_SORT_MAP: Dict[str, dict] = {
    "endorsements": {"endorsements": {"direction": "DESC"}},
    "downloads": {"downloads": {"direction": "DESC"}},
    "updated": {"updatedAt": {"direction": "DESC"}},
    "name": {"name": {"direction": "ASC"}},
}


def resolve_nexus_domain(game: Game) -> str:
    """Map a Game's official platform ID or title to its Nexus Mods domain name."""
    if game.platform.lower() == "steam" and str(game.platform_id) in _STEAM_TO_NEXUS_DOMAIN:
        return _STEAM_TO_NEXUS_DOMAIN[str(game.platform_id)]
    norm = re.sub(r"[^a-z0-9]+", " ", (game.title or "").lower()).strip()
    if norm in _TITLE_TO_NEXUS_DOMAIN:
        return _TITLE_TO_NEXUS_DOMAIN[norm]
    return re.sub(r"[^a-z0-9]+", "", (game.title or "").lower())


def _ts_to_date(val: object) -> str:
    if isinstance(val, (int, float)) and val > 0:
        return datetime.fromtimestamp(float(val), tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
    if isinstance(val, str):
        return val[:16].replace("T", " ")
    return ""


def _strip_bbcode(text: str) -> str:
    if not text:
        return ""
    cleaned = text.replace("<br />", "\n").replace("<br/>", "\n").replace("<br>", "\n")
    cleaned = re.sub(r"\[/?[a-zA-Z0-9=#\"']+\]", "", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


# ---------------- Windows DPAPI Credential Storage ----------------
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw: bytes) -> bytes:
    if sys.platform != "win32":
        return raw
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), "VORTEX-NexusAPI", None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError(f"DPAPI CryptProtectData failed (WinError {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(encrypted: bytes) -> bytes:
    if sys.platform != "win32":
        return encrypted
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(encrypted, len(encrypted))
    in_blob = _DATA_BLOB(len(encrypted), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError(f"DPAPI CryptUnprotectData failed (WinError {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class NexusCredentialStore:
    """Stores the user's personal Nexus Mods API key encrypted via Windows DPAPI outside Git."""

    def __init__(self, keys_dir: Optional[Path] = None) -> None:
        self.keys_dir = keys_dir or (get_data_dir() / "keys")
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        self._key_path = self.keys_dir / "nexus_api.dpapi"

    def has_api_key(self) -> bool:
        return self._key_path.is_file()

    def save_api_key(self, api_key: str) -> None:
        cleaned = (api_key or "").strip()
        if not cleaned:
            self.clear_api_key()
            return
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        enc = _dpapi_protect(cleaned.encode("utf-8"))
        tmp = self._key_path.with_suffix(".tmp")
        tmp.write_bytes(enc)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self._key_path)

    def load_api_key(self) -> str:
        if not self._key_path.is_file():
            return ""
        try:
            raw = _dpapi_unprotect(self._key_path.read_bytes())
            return raw.decode("utf-8").strip()
        except Exception as exc:
            logger.warning("Failed reading DPAPI Nexus API key: %s", exc)
            return ""

    def clear_api_key(self) -> None:
        self._key_path.unlink(missing_ok=True)


# ---------------- Official Nexus API Client ----------------
class NexusModsClient(QObject):
    mods_loaded = Signal(str, list, int, bool, str)  # (domain, mods, total_count, from_cache, message)
    mod_details_loaded = Signal(bool, object, list, str)  # (ok, ExternalMod|None, files, message)
    download_finished = Signal(bool, str, str)  # (ok, local_path, message)

    def __init__(
        self,
        db: Database,
        cred_store: Optional[NexusCredentialStore] = None,
        *,
        graphql_url: str = NEXUS_GRAPHQL_URL,
        rest_base: str = NEXUS_REST_BASE,
        timeout: int = 10,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.cred_store = cred_store or NexusCredentialStore()
        self.graphql_url = graphql_url
        self.rest_base = rest_base.rstrip("/")
        self.timeout = int(timeout)
        self._workers: List[QThread] = []

    def _headers(self, *, include_auth: bool = True, api_key_override: str = "") -> Dict[str, str]:
        hdrs = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": NEXUS_USER_AGENT,
        }
        key = api_key_override or (self.cred_store.load_api_key() if include_auth else "")
        if key:
            hdrs["apikey"] = key
        return hdrs

    def _graphql(self, query: str, variables: Optional[dict] = None) -> dict:
        payload: dict = {"query": query}
        if variables:
            payload["variables"] = variables
        req = urllib.request.Request(
            self.graphql_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(include_auth=True),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("errors"):
            first = data["errors"][0].get("message", "GraphQL error")
            raise ValueError(first)
        return data.get("data", {})

    def _rest_get(self, path: str, *, api_key_override: str = "") -> Tuple[object, dict]:
        url = f"{self.rest_base}/{path.lstrip('/')}"
        req = urllib.request.Request(url, headers=self._headers(include_auth=True, api_key_override=api_key_override))
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            headers = dict(resp.headers.items())
            body = json.loads(resp.read().decode("utf-8"))
        return body, headers

    def validate_api_key(self, api_key: str = "") -> Tuple[bool, dict, str]:
        key = (api_key or self.cred_store.load_api_key()).strip()
        if not key:
            return False, {}, "No API key configured."
        try:
            body, hdrs = self._rest_get("/users/validate.json", api_key_override=key)
            if isinstance(body, dict):
                info = {
                    "name": str(body.get("name", "")),
                    "is_premium": bool(body.get("is_premium", False)),
                    "is_supporter": bool(body.get("is_supporter", False)),
                    "daily_remaining": hdrs.get("x-rl-daily-remaining", ""),
                    "hourly_remaining": hdrs.get("x-rl-hourly-remaining", ""),
                }
                return True, info, f"Authenticated as {info['name']} ({'Premium' if info['is_premium'] else 'Free'})."
            return False, {}, "Unexpected validation response."
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return False, {}, f"Authentication failed (HTTP {exc.code}): invalid or expired API key."
            return False, {}, f"HTTP error {exc.code}: {exc.reason}"
        except Exception as exc:
            return False, {}, f"Connection failed: {exc}"

    def resolve_game(self, domain_name: str) -> Tuple[bool, dict, str]:
        dom = (domain_name or "").strip().lower()
        if not dom:
            return False, {}, "Empty game domain."
        try:
            data = self._graphql(
                f'{{ game(domainName: "{dom}") {{ id domainName name }} }}'
            )
            g = data.get("game")
            if not g:
                return False, {}, f"Game '{dom}' not found on Nexus Mods."
            return True, g, "OK"
        except Exception as exc:
            return False, {}, str(exc)

    def _node_to_ext_mod(self, node: dict, domain: str, numeric_id: int = 0) -> ExternalMod:
        mid = int(node.get("modId", 0))
        cat = node.get("modCategory") or {}
        reqs_raw = node.get("modRequirements") or {}
        nexus_reqs = ((reqs_raw.get("nexusRequirements") or {}).get("nodes")) or []
        dlc_reqs = reqs_raw.get("dlcRequirements") or []
        g_info = node.get("game") or {}
        gid = int(g_info.get("id") or numeric_id or 0)
        return ExternalMod(
            id=f"nexus:{domain}:{mid}",
            provider="nexus",
            game_domain=domain,
            game_numeric_id=gid,
            mod_id=mid,
            name=str(node.get("name", "")),
            summary=str(node.get("summary", "")),
            description=_strip_bbcode(str(node.get("description", ""))),
            author=str(node.get("author", "")),
            version=str(node.get("version", "")),
            category_name=str(cat.get("name", "")),
            category_id=int(cat.get("id") or 0),
            downloads=int(node.get("downloads") or 0),
            endorsements=int(node.get("endorsements") or 0),
            picture_url=str(node.get("pictureUrl", "")),
            page_url=f"https://www.nexusmods.com/{domain}/mods/{mid}",
            status=str(node.get("status", "published")),
            adult=bool(node.get("adult", False)),
            requirements_json=json.dumps(nexus_reqs, ensure_ascii=False),
            dlc_requirements_json=json.dumps(dlc_reqs, ensure_ascii=False),
            updated_at=_ts_to_date(node.get("updatedAt")),
            fetched_at=now_iso(),
        )

    def search_mods(
        self,
        game_domain: str,
        query: str = "",
        category: str = "",
        sort_by: str = "endorsements",
        count: int = 24,
        offset: int = 0,
    ) -> Tuple[List[ExternalMod], int, bool, str]:
        """Search mods via official Nexus GraphQL v2; falls back to SQLite cache when offline."""
        dom = (game_domain or "").strip().lower()
        sort_obj = _SORT_MAP.get(sort_by, _SORT_MAP["endorsements"])
        flt: dict = {"gameDomainName": {"value": dom}}
        if query.strip():
            flt["name"] = {"value": query.strip(), "op": "WILDCARD"}
        if category.strip() and category.strip().lower() != "all":
            flt["categoryName"] = {"value": category.strip()}

        gql = """
        query SearchMods($filter: ModsFilter!, $sort: [ModsSort!], $count: Int!, $offset: Int!) {
          mods(filter: $filter, sort: $sort, count: $count, offset: $offset) {
            totalCount
            nodes {
              modId
              name
              summary
              author
              version
              updatedAt
              downloads
              endorsements
              pictureUrl
              status
              adult
              modCategory { id name }
              game { id domainName name }
              modRequirements {
                nexusRequirements {
                  nodes { modId modName notes externalRequirement url }
                }
                dlcRequirements {
                  notes
                  gameExpansion { name }
                }
              }
            }
          }
        }
        """
        try:
            data = self._graphql(
                gql,
                variables={"filter": flt, "sort": [sort_obj], "count": int(count), "offset": int(offset)},
            )
            block = data.get("mods") or {}
            total = int(block.get("totalCount") or 0)
            nodes = block.get("nodes") or []
            mods: List[ExternalMod] = []
            for n in nodes:
                m = self._node_to_ext_mod(n, dom)
                prev = self.db.get_external_mod(m.id)
                if prev and prev.description and not m.description:
                    m.description = prev.description
                self.db.upsert_external_mod(m)
                mods.append(m)
            return mods, total, False, f"Loaded {len(mods)} mod(s) from Nexus Mods ({total} total)."
        except Exception as exc:
            logger.warning("Nexus GraphQL unavailable (%s); serving SQLite cache.", exc)
            cached = self.db.list_external_mods(dom, query=query, category=category, sort_by=sort_by)
            return cached, len(cached), True, f"Offline / API unavailable — showing {len(cached)} cached mod(s). ({exc})"

    def get_mod_details(self, game_domain: str, mod_id: int) -> Tuple[bool, Optional[ExternalMod], List[ExternalModFile], str]:
        """Fetch full description, requirements, and files via official GraphQL v2 (with offline fallback)."""
        dom = (game_domain or "").strip().lower()
        ext_id = f"nexus:{dom}:{int(mod_id)}"
        try:
            # Step 1: resolve numeric gameId required by Nexus GraphQL v2 when filtering by modId
            cached_existing = self.db.get_external_mod(ext_id)
            gid = int(cached_existing.game_numeric_id) if (cached_existing and cached_existing.game_numeric_id) else 0
            if gid <= 0:
                ok_g, g_obj, _gmsg = self.resolve_game(dom)
                if ok_g and isinstance(g_obj, dict):
                    gid = int(g_obj.get("id") or 0)

            # Step 2: query mod details using String! variables for gameId and modId (per official v2 schema)
            if gid > 0:
                gql = """
                query ModDetail($gameId: String!, $modId: String!) {
                  mods(filter: {gameId: {value: $gameId}, modId: {value: $modId}}, count: 1) {
                    nodes {
                      modId
                      name
                      summary
                      description
                      author
                      version
                      updatedAt
                      downloads
                      endorsements
                      pictureUrl
                      status
                      adult
                      modCategory { id name }
                      game { id domainName name }
                      modRequirements {
                        nexusRequirements {
                          nodes { modId modName notes externalRequirement url }
                        }
                        dlcRequirements {
                          notes
                          gameExpansion { name }
                        }
                      }
                    }
                  }
                }
                """
                data = self._graphql(gql, variables={"gameId": str(gid), "modId": str(int(mod_id))})
            else:
                gql = """
                query ModDetail($domain: String!, $modId: String!) {
                  game(domainName: $domain) { id domainName name }
                  mods(filter: {gameDomainName: {value: $domain}, modId: {value: $modId}}, count: 1) {
                    nodes {
                      modId
                      name
                      summary
                      description
                      author
                      version
                      updatedAt
                      downloads
                      endorsements
                      pictureUrl
                      status
                      adult
                      modCategory { id name }
                      game { id domainName name }
                      modRequirements {
                        nexusRequirements {
                          nodes { modId modName notes externalRequirement url }
                        }
                        dlcRequirements {
                          notes
                          gameExpansion { name }
                        }
                      }
                    }
                  }
                }
                """
                data = self._graphql(gql, variables={"domain": dom, "modId": str(int(mod_id))})
                g_obj = data.get("game") or {}
                gid = int(g_obj.get("id") or gid or 0)

            nodes = ((data.get("mods") or {}).get("nodes")) or []
            if not nodes:
                return False, None, [], f"Mod #{mod_id} not found on '{dom}'."
            ext_mod = self._node_to_ext_mod(nodes[0], dom, numeric_id=gid)
            gid = int(ext_mod.game_numeric_id or gid or 0)
            self.db.upsert_external_mod(ext_mod)

            files: List[ExternalModFile] = []
            if gid > 0:
                fdata = self._graphql(
                    f'{{ modFiles(gameId: {gid}, modId: {int(mod_id)}) {{ fileId name version category sizeInBytes date description changelogText }} }}'
                )
                for fn in (fdata.get("modFiles") or []):
                    fid = int(fn.get("fileId") or 0)
                    mf = ExternalModFile(
                        id=f"{ext_id}:{fid}",
                        external_mod_id=ext_id,
                        file_id=fid,
                        name=str(fn.get("name", "")),
                        version=str(fn.get("version", "")),
                        category=str(fn.get("category", "")),
                        size_bytes=int(fn.get("sizeInBytes") or 0),
                        uploaded_at=_ts_to_date(fn.get("date")),
                        description=_strip_bbcode(str(fn.get("description", ""))),
                        changelog_json=json.dumps(fn.get("changelogText") or [], ensure_ascii=False),
                    )
                    self.db.upsert_external_mod_file(mf)
                    files.append(mf)
            return True, ext_mod, files, "OK"
        except Exception as exc:
            cached = self.db.get_external_mod(ext_id)
            if cached:
                cfiles = self.db.list_external_mod_files(ext_id)
                return True, cached, cfiles, f"Offline — showing cached details. ({exc})"
            return False, None, [], f"Could not fetch mod details: {exc}"

    def get_categories(self, game_domain: str) -> List[str]:
        """Return real categories from Nexus REST v1 (if authenticated) or observed cached categories."""
        dom = (game_domain or "").strip().lower()
        if self.cred_store.has_api_key():
            try:
                body, _hdrs = self._rest_get(f"/games/{dom}.json")
                if isinstance(body, dict) and isinstance(body.get("categories"), list):
                    names = sorted({str(c.get("name", "")).strip() for c in body["categories"] if c.get("name")})
                    if names:
                        return names
            except Exception:
                pass
        cached = self.db.list_external_mods(dom)
        return sorted({m.category_name for m in cached if m.category_name})

    def get_download_links(
        self,
        game_domain: str,
        mod_id: int,
        file_id: int,
        *,
        nxm_key: str = "",
        nxm_expires: str = "",
    ) -> Tuple[bool, List[dict], str]:
        """Request authorized CDN download link(s) via official Nexus REST v1 API."""
        if not self.cred_store.has_api_key():
            return False, [], "Nexus API key required for direct downloads. Download via browser and use Manual Import."
        dom = (game_domain or "").strip().lower()
        qs = ""
        if nxm_key and nxm_expires:
            qs = "?" + urllib.parse.urlencode({"key": nxm_key, "expires": nxm_expires})
        try:
            body, _hdrs = self._rest_get(
                f"/games/{dom}/mods/{int(mod_id)}/files/{int(file_id)}/download_link.json{qs}"
            )
            if isinstance(body, list) and body:
                return True, body, "OK"
            return False, [], "No download mirrors returned."
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                return False, [], "Direct download requires Nexus Premium (or an nxm:// key). Open the mod page in browser and use Manual Import."
            if exc.code == 401:
                return False, [], "Authentication failed (HTTP 401): invalid or expired API key."
            return False, [], f"HTTP error {exc.code}: {exc.reason}"
        except Exception as exc:
            return False, [], f"Connection error: {exc}"

    def download_mod_file(self, url: str, dest_dir: Path, filename: str) -> Tuple[bool, str, str]:
        """Stream-download an authorized mod archive with 250 MB safety cap (NEVER executes)."""
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename).name) or "nexus_mod.zip"
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = dest_dir / safe_name
        tmp = out.with_suffix(out.suffix + ".part")
        h = hashlib.sha256()
        total = 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": NEXUS_USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp, tmp.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ValueError("Download exceeds 250 MB safety limit.")
                    h.update(chunk)
                    fh.write(chunk)
            tmp.replace(out)
            return True, str(out), h.hexdigest()
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            return False, "", f"Download failed: {exc}"

    # ---------------- Non-blocking QThread helpers ----------------
    def search_mods_async(
        self,
        game_domain: str,
        query: str = "",
        category: str = "",
        sort_by: str = "endorsements",
        count: int = 24,
    ) -> None:
        class _W(QThread):
            done = Signal(str, list, int, bool, str)

            def __init__(self, client: NexusModsClient):
                super().__init__(client)
                self.client = client

            def run(self):
                mods, total, from_cache, msg = self.client.search_mods(
                    game_domain, query=query, category=category, sort_by=sort_by, count=count
                )
                self.done.emit(game_domain, mods, total, from_cache, msg)

        w = _W(self)
        w.done.connect(self.mods_loaded.emit)
        w.finished.connect(lambda wk=w: self._cleanup_worker(wk))
        self._workers.append(w)
        w.start()

    def _cleanup_worker(self, w: QThread) -> None:
        if w in self._workers:
            self._workers.remove(w)
        w.deleteLater()
