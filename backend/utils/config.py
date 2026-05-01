"""Centralized env loading. Imports load_dotenv once at process start."""
from __future__ import annotations
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env.local from repo root if present.
_REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_REPO_ROOT / ".env.local", override=False)
load_dotenv(_REPO_ROOT / ".env", override=False)


def env(key: str, default: str | None = None) -> str:
    val = os.environ.get(key, default)
    if val is None:
        raise RuntimeError(f"missing required env var: {key}")
    return val


def env_int(key: str, default: int) -> int:
    return int(os.environ.get(key, default))


def env_bool(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


DATABASE_URL          = env("DATABASE_URL", "postgresql://omnissiah:password@localhost:5432/omnissiah_db")
API_KEY               = env("API_KEY", "dev-secret-key-phase1")
EMBEDDING_MODEL       = env("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
EMBEDDING_DIMENSIONS  = env_int("EMBEDDING_DIMENSIONS", 384)
MEMORY_HIT_THRESHOLD  = float(env("MEMORY_HIT_THRESHOLD", "0.7"))
LOG_LEVEL             = env("LOG_LEVEL", "INFO")
