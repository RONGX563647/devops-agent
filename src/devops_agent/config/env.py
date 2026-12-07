from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = PROJECT_ROOT / ".env"


def load_env(path: Path | None = None) -> bool:
    return load_dotenv(dotenv_path=path or ENV_FILE, override=False)
