"""Production RFC 8032 Ed25519 cryptography (OpenSSL-backed via `cryptography`) and strict TrustKeyStore.

Security design:
- Official embedded keys (`OFFICIAL_EMBEDDED_PUBLIC_KEYS`) contain PUBLIC KEYS ONLY.
  Official private signing keys MUST NEVER reside on user machines or in %LOCALAPPDATA%\\Vortex.
- Local Studio keys (`origin="local_studio"`) sign user-created content and are strictly
  classified as `local_signed` — never elevated to `official_signed`.
- Supports key revocation (`revoked=True`) and local key rotation.
"""
from __future__ import annotations

import hashlib
import os
import secrets
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .config import get_data_dir
from .database import Database, now_iso
from .models import TrustedKey

# Read-only official release public keys (key_id -> 64-char hex Ed25519 public key).
# Private keys are kept exclusively offline in controlled release infrastructure.
OFFICIAL_EMBEDDED_PUBLIC_KEYS: Dict[str, str] = {}

SUPPORTED_SIGNATURE_ALGORITHMS = {"ed25519"}


def public_key_from_seed(seed: bytes) -> bytes:
    """Derive 32-byte raw RFC 8032 Ed25519 public key from a 32-byte private seed."""
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes.")
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    return priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def generate_keypair() -> Tuple[bytes, bytes]:
    """Return (seed_32_bytes, public_key_32_bytes) using OS CSPRNG."""
    seed = secrets.token_bytes(32)
    return seed, public_key_from_seed(seed)


def sign_bytes(seed: bytes, message: bytes) -> bytes:
    """Return 64-byte RFC 8032 Ed25519 signature via OpenSSL-backed cryptography."""
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes.")
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    return priv.sign(message)


def verify_bytes(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte RFC 8032 Ed25519 signature against a 32-byte raw public key."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        pub = Ed25519PublicKey.from_public_bytes(public_key)
        pub.verify(signature, message)
        return True
    except (InvalidSignature, ValueError):
        return False


def export_public_pem(public_key: bytes) -> str:
    pub = Ed25519PublicKey.from_public_bytes(public_key)
    return pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def import_public_pem(pem_text: str) -> bytes:
    pub = serialization.load_pem_public_key(pem_text.encode("ascii"))
    if not isinstance(pub, Ed25519PublicKey):
        raise ValueError("PEM public key is not Ed25519.")
    return pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


# ---------------- Signature Formatting Helpers ----------------
def compute_key_id(public_key: bytes) -> str:
    return hashlib.sha256(public_key).hexdigest()[:16]


def format_signature(key_id: str, sig_bytes: bytes) -> str:
    return f"ed25519:{key_id}:{sig_bytes.hex()}"


def parse_signature_detailed(sig_str: str) -> Tuple[str, str, Optional[bytes]]:
    """Return (algorithm, key_id, raw_sig_bytes_or_none)."""
    parts = (sig_str or "").strip().split(":")
    if len(parts) != 3:
        return "", "", None
    alg = parts[0].strip().lower()
    key_id = parts[1].strip()
    if not alg or not key_id:
        return alg, key_id, None
    try:
        raw = bytes.fromhex(parts[2].strip())
    except ValueError:
        return alg, key_id, None
    return alg, key_id, raw


def parse_signature(sig_str: str) -> Optional[Tuple[str, bytes]]:
    alg, key_id, raw = parse_signature_detailed(sig_str)
    if alg != "ed25519" or not key_id or raw is None or len(raw) != 64:
        return None
    return key_id, raw


# ---------------- Strict TrustKeyStore ----------------
class TrustKeyStore:
    """Separates official embedded public keys from local user signing keys with revocation & rotation."""

    def __init__(
        self,
        db: Database,
        keys_dir: Optional[Path] = None,
        official_keys: Optional[Dict[str, str]] = None,
    ) -> None:
        self.db = db
        self.keys_dir = keys_dir or (get_data_dir() / "keys")
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        self._seed_path = self.keys_dir / "local_publisher.seed"
        self._official_keys = dict(OFFICIAL_EMBEDDED_PUBLIC_KEYS if official_keys is None else official_keys)

    def _build_official_records(self) -> Dict[str, TrustedKey]:
        out: Dict[str, TrustedKey] = {}
        for kid, pub_hex in self._official_keys.items():
            # Allow SQLite revocation override if an embedded key was revoked
            db_rec = self.db.get_trusted_key(kid)
            revoked = bool(db_rec.revoked) if db_rec else False
            rev_reason = db_rec.revoked_reason if db_rec else ""
            out[kid] = TrustedKey(
                key_id=kid,
                label="VORTEX Official Embedded Key",
                public_key_hex=pub_hex.lower(),
                algorithm="ed25519",
                origin="official",
                enabled=not revoked,
                revoked=revoked,
                revoked_reason=rev_reason,
                created_at=db_rec.created_at if db_rec else "",
            )
        return out

    def list_trusted_keys(self, *, enabled_only: bool = False) -> List[TrustedKey]:
        merged: Dict[str, TrustedKey] = {}
        for k in self.db.list_trusted_keys():
            # Prevent a DB record from spoofing origin="official" unless it is genuinely embedded
            if k.origin == "official" and k.key_id not in self._official_keys:
                k.origin = "imported"
            merged[k.key_id] = k
        for kid, ok in self._build_official_records().items():
            merged[kid] = ok
        items = list(merged.values())
        if enabled_only:
            return [k for k in items if k.enabled and not k.revoked]
        return items

    def get_key_records(self) -> Dict[str, TrustedKey]:
        """Return ALL known key records (including revoked ones) for strict validator enforcement."""
        return {k.key_id: k for k in self.list_trusted_keys(enabled_only=False)}

    def get_trusted_key_map(self) -> Dict[str, str]:
        return {k.key_id: k.public_key_hex for k in self.list_trusted_keys(enabled_only=True)}

    def add_trusted_key(
        self,
        label: str,
        public_key_hex: str,
        *,
        key_id: str = "",
        origin: str = "imported",
    ) -> TrustedKey:
        if origin == "official":
            raise ValueError("Cannot register an 'official' key dynamically; official keys must be embedded.")
        if origin not in ("local_studio", "imported"):
            origin = "imported"
        pub = bytes.fromhex(public_key_hex.strip())
        if len(pub) != 32:
            raise ValueError("Ed25519 public key must be 32 bytes (64 hex chars).")
        kid = key_id.strip() or compute_key_id(pub)
        tk = TrustedKey(
            key_id=kid,
            label=label.strip() or kid,
            public_key_hex=pub.hex(),
            algorithm="ed25519",
            origin=origin,
            enabled=True,
            revoked=False,
            revoked_reason="",
            created_at=now_iso(),
        )
        self.db.upsert_trusted_key(tk)
        return tk

    def revoke_key(self, key_id: str, reason: str = "Revoked by user") -> bool:
        rec = self.get_key_records().get(key_id)
        if not rec:
            return False
        rec.enabled = False
        rec.revoked = True
        rec.revoked_reason = reason
        self.db.upsert_trusted_key(rec)
        return True

    def remove_trusted_key(self, key_id: str) -> None:
        self.db.delete_trusted_key(key_id)

    def has_local_publisher_key(self) -> bool:
        return self._seed_path.is_file()

    def ensure_local_publisher_key(self, label: str = "VORTEX Local Studio Publisher") -> Tuple[TrustedKey, bytes]:
        """Load or create the local Ed25519 signing seed (origin='local_studio', never 'official')."""
        if self._seed_path.is_file():
            seed = bytes.fromhex(self._seed_path.read_text(encoding="utf-8").strip())
            if len(seed) != 32:
                raise ValueError("Corrupt local publisher seed file.")
            pub = public_key_from_seed(seed)
            kid = compute_key_id(pub)
            existing = self.db.get_trusted_key(kid)
            if existing:
                if existing.origin == "official":
                    existing.origin = "local_studio"
                    self.db.upsert_trusted_key(existing)
                return existing, seed
            return self.add_trusted_key(label, pub.hex(), key_id=kid, origin="local_studio"), seed

        seed, pub = generate_keypair()
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._seed_path.with_suffix(".tmp")
        tmp.write_text(seed.hex(), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self._seed_path)
        kid = compute_key_id(pub)
        tk = self.add_trusted_key(label, pub.hex(), key_id=kid, origin="local_studio")
        return tk, seed

    def rotate_local_publisher_key(
        self,
        label: str = "VORTEX Local Studio Publisher (Rotated)",
        *,
        revoke_previous: bool = True,
    ) -> Tuple[TrustedKey, Optional[str]]:
        """Rotate the local user signing seed and optionally revoke the previous public key."""
        prev_kid: Optional[str] = None
        if self._seed_path.is_file():
            try:
                old_seed = bytes.fromhex(self._seed_path.read_text(encoding="utf-8").strip())
                if len(old_seed) == 32:
                    prev_kid = compute_key_id(public_key_from_seed(old_seed))
            except ValueError:
                pass
            if revoke_previous and prev_kid:
                self.revoke_key(prev_kid, reason="Rotated to new local publisher key")
            self._seed_path.unlink(missing_ok=True)
        new_tk, _new_seed = self.ensure_local_publisher_key(label=label)
        return new_tk, prev_kid

    def sign_canonical_bytes(self, message: bytes) -> str:
        tk, seed = self.ensure_local_publisher_key()
        if tk.revoked or not tk.enabled:
            raise ValueError(f"Local publisher key '{tk.key_id}' is revoked or disabled. Rotate key before signing.")
        sig = sign_bytes(seed, message)
        return format_signature(tk.key_id, sig)
