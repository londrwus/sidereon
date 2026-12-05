"""Credential encryption at rest (Fernet: AES-128-CBC + HMAC-SHA256, from the `cryptography` package).

Key source, first match wins:
1. `SIDEREON_SECRET_KEY` (process env or .env): a Fernet key (32 url-safe base64 bytes) or any passphrase, which is
   stretched to a key with SHA-256.
2. A key file next to the database (`.sidereon_secret.key`, or `SIDEREON_SECRET_KEY_FILE`), generated on first use
   with owner-only permissions. It is gitignored: never commit it; losing it means users must reconnect accounts.

Sealed tokens look like "v2:<fernet token>". Tokens sealed by the old obfuscation scheme ("v1:", SHAKE-256 keystream)
are still readable and are re-sealed as v2 by `Database` on startup.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)

KEY_FILE_NAME = ".sidereon_secret.key"
PREFIX = "v2:"


def _configured_secret() -> str | None:
    env = os.environ.get("SIDEREON_SECRET_KEY")
    if env:
        return env
    try:
        from app.core.config import get_settings

        return getattr(get_settings(), "sidereon_secret_key", None) or None
    except Exception:  # noqa: BLE001 - settings unavailable (tooling, partial installs)
        return None


def _as_fernet_key(secret: str) -> bytes:
    raw = secret.strip().encode()
    try:
        if len(base64.urlsafe_b64decode(raw)) == 32:
            return raw
    except (binascii.Error, ValueError):
        pass
    return base64.urlsafe_b64encode(hashlib.sha256(raw).digest())


def key_file_for(db_path: Path | str | None) -> Path | None:
    override = os.environ.get("SIDEREON_SECRET_KEY_FILE")
    if override:
        return Path(override)
    if db_path is None or str(db_path) == ":memory:":
        return None
    return Path(db_path).resolve().parent / KEY_FILE_NAME


def _load_or_create_key_file(path: Path) -> bytes:
    if path.exists():
        key = path.read_bytes().strip()
        Fernet(key)  # raises ValueError on a corrupt file rather than silently re-keying
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    log.info("generated a new credential encryption key at %s (keep it out of git)", path)
    return key


def resolve_key(db_path: Path | str | None = None) -> bytes:
    secret = _configured_secret()
    if secret:
        return _as_fernet_key(secret)
    path = key_file_for(db_path)
    if path is None:
        return Fernet.generate_key()  # in-memory databases: ephemeral key
    return _load_or_create_key_file(path)


_SECRET_PARAM = re.compile(
    r"([?&](?:t|token|access_token|api[-_]?key|apikey|key|secret|signature|sig|passphrase|password)=)[^&\s\"']+",
    re.IGNORECASE,
)


def redact(text: str) -> str:
    """Mask secret-looking query parameters in a URL or log line ("...?t=abc" -> "...?t=***")."""
    return _SECRET_PARAM.sub(r"\1***", text)


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            args = record.args if isinstance(record.args, tuple) else (record.args,)
            record.args = tuple(redact(str(a)) if isinstance(a, str) or hasattr(a, "query") else a for a in args)
        elif isinstance(record.msg, str):
            record.msg = redact(record.msg)
        return True


def install_log_redaction() -> None:
    """httpx logs every request URL at INFO; tokens passed as query parameters (IBKR Flex `t`, Helius `api-key`)
    must never reach the logs."""
    for name in ("httpx", "httpcore"):
        lg = logging.getLogger(name)
        if not any(isinstance(f, _RedactFilter) for f in lg.filters):
            lg.addFilter(_RedactFilter())


install_log_redaction()


class CredentialVault:
    """seal(dict) -> "v2:..." / open("v2:..." | legacy "v1:...") -> dict | None. Never logs plaintext."""

    def __init__(self, key: bytes, legacy: Any | None = None) -> None:
        self._fernet = Fernet(key)
        self._legacy = legacy  # object with .open(token) for v1 tokens

    def seal(self, data: dict[str, Any]) -> str:
        raw = json.dumps(data, separators=(",", ":")).encode()
        return PREFIX + self._fernet.encrypt(raw).decode()

    def open(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        if token.startswith(PREFIX):
            try:
                return json.loads(self._fernet.decrypt(token[len(PREFIX) :].encode()))
            except (InvalidToken, ValueError, TypeError):
                log.warning("could not decrypt stored credentials (key changed?)")
                return None
        if token.startswith("v1:") and self._legacy is not None:
            return self._legacy.open(token)
        return None

    @staticmethod
    def needs_reseal(token: str | None) -> bool:
        return bool(token) and not token.startswith(PREFIX)
