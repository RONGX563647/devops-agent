from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from cryptography.fernet import Fernet, InvalidToken

from devops_agent.config import env_str
from devops_agent.storage import connect, default_db_path

KEY_ENV: Final = "DEVOPS_AGENT_SECRET_KEY"
KEY_FILE_ENV: Final = "DEVOPS_AGENT_SECRET_KEY_FILE"

PLACEHOLDER_PATTERN: Final = r"\{\{secret:([A-Za-z0-9_]+)\}\}"
PLACEHOLDER_RE: Final = re.compile(PLACEHOLDER_PATTERN)

_NAME_RE: Final = re.compile(r"[^A-Za-z0-9_]+")

_FINGERPRINT_CHARS: Final = 12

_HINT_KEEP_CHARS: Final = 4
_HINT_MIN_LEN: Final = 12

_SCHEMA = """
CREATE TABLE IF NOT EXISTS secrets (
    name         TEXT PRIMARY KEY,
    ciphertext   TEXT NOT NULL,
    hint         TEXT NOT NULL DEFAULT '',
    fingerprint  TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT 'input',
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    uses         INTEGER NOT NULL DEFAULT 0
);
"""


def placeholder(name: str) -> str:
    return "{{secret:" + name + "}}"


def safe_name(name: str) -> str:
    cleaned = _NAME_RE.sub("_", name).strip("_")
    return cleaned or "secret"


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:_FINGERPRINT_CHARS]


def hint(value: str) -> str:
    if len(value) <= _HINT_MIN_LEN:
        return f"（{len(value)} 位）"
    return f"{value[:_HINT_KEEP_CHARS]}…（{len(value)} 位）"


def key_file() -> Path:
    override = env_str(KEY_FILE_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return default_db_path().parent / ".secret.key"


def load_key(path: Path | None = None) -> bytes:
    raw = env_str(KEY_ENV, "").strip()
    if raw:
        return raw.encode()
    target = path if path is not None else key_file()
    if target.is_file():
        return target.read_bytes().strip()
    key = Fernet.generate_key()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(key)
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return key


@dataclass(frozen=True, slots=True)
class SecretMeta:
    name: str
    hint: str
    source: str
    created_at: str
    last_used_at: str | None
    uses: int


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SecretVault:
    def __init__(self, db_path: Path | None = None, key: bytes | None = None) -> None:
        self._db = db_path if db_path is not None else default_db_path()
        self._fernet = Fernet(key if key is not None else load_key())
        with connect(self._db) as conn:
            conn.executescript(_SCHEMA)

    def put(self, name: str, value: str, source: str = "input") -> SecretMeta:
        clean = safe_name(name)
        token = self._fernet.encrypt(value.encode("utf-8")).decode("ascii")
        with connect(self._db) as conn:
            conn.execute(
                """
                INSERT INTO secrets (name, ciphertext, hint, fingerprint, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    ciphertext = excluded.ciphertext,
                    hint = excluded.hint,
                    fingerprint = excluded.fingerprint,
                    source = excluded.source
                WHERE secrets.fingerprint <> excluded.fingerprint
                """,
                (clean, token, hint(value), fingerprint(value), source, _now()),
            )
        stored = self._meta(clean)
        assert stored is not None
        return stored

    def name_for_value(self, value: str) -> str | None:
        fp = fingerprint(value)
        with connect(self._db) as conn:
            row = conn.execute(
                "SELECT name FROM secrets WHERE fingerprint = ? LIMIT 1", (fp,)
            ).fetchone()
        return str(row["name"]) if row is not None else None

    def get(self, name: str) -> str | None:
        clean = safe_name(name)
        with connect(self._db) as conn:
            row = conn.execute("SELECT ciphertext FROM secrets WHERE name = ?", (clean,)).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE secrets SET uses = uses + 1, last_used_at = ? WHERE name = ?",
                (_now(), clean),
            )
        try:
            return self._fernet.decrypt(str(row["ciphertext"]).encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return None

    def list(self) -> list[SecretMeta]:
        with connect(self._db) as conn:
            rows = conn.execute(
                """
                SELECT name, hint, source, created_at, last_used_at, uses
                FROM secrets ORDER BY name
                """
            ).fetchall()
        return [_meta_from_row(row) for row in rows]

    def delete(self, name: str) -> bool:
        clean = safe_name(name)
        with connect(self._db) as conn:
            cursor = conn.execute("DELETE FROM secrets WHERE name = ?", (clean,))
            return cursor.rowcount > 0

    def _meta(self, name: str) -> SecretMeta | None:
        with connect(self._db) as conn:
            row = conn.execute(
                """
                SELECT name, hint, source, created_at, last_used_at, uses
                FROM secrets WHERE name = ?
                """,
                (name,),
            ).fetchone()
        return _meta_from_row(row) if row is not None else None


def _meta_from_row(row: sqlite3.Row) -> SecretMeta:
    return SecretMeta(
        name=str(row["name"]),
        hint=str(row["hint"]),
        source=str(row["source"]),
        created_at=str(row["created_at"]),
        last_used_at=str(row["last_used_at"]) if row["last_used_at"] else None,
        uses=int(row["uses"]),
    )


def inject(text: str, resolve: Callable[[str], str | None]) -> tuple[str, dict[str, str]]:
    resolved: dict[str, str] = {}

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        secret = resolve(name)
        if secret is None:
            return match.group(0)
        resolved[name] = secret
        return secret

    return PLACEHOLDER_RE.sub(_replace, text), resolved


def mask(text: str, resolved: dict[str, str]) -> str:
    for name, secret in resolved.items():
        if secret and secret in text:
            text = text.replace(secret, placeholder(name))
    return text


_VAULT: SecretVault | None = None


def get_vault() -> SecretVault:
    global _VAULT
    if _VAULT is None:
        _VAULT = SecretVault()
    return _VAULT


def reset_vault() -> None:
    global _VAULT
    _VAULT = None


def resolver() -> Callable[[str], str | None]:

    def _resolve(name: str) -> str | None:
        try:
            return get_vault().get(name)
        except Exception:
            return None

    return _resolve
