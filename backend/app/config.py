"""Central configuration for AutoPilot, sourced from environment variables.

Every value has a working default: AutoPilot must boot with zero configuration
and zero credentials. Optional integrations read their keys lazily and degrade
to a clear "not configured" result instead of raising.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # pragma: no cover - optional dependency
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # pragma: no cover
    pass

BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if isinstance(value, str) and value.strip() else default


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name, str(default)))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    return _str(name, "true" if default else "false").lower() in {"1", "true", "yes", "on"}


# --- LLM -------------------------------------------------------------------
LLM_PROVIDER_ORDER = _str("LLM_PROVIDER_ORDER", "gemini,groq,openrouter,ollama")
GEMINI_API_KEY = _str("GEMINI_API_KEY")
GEMINI_MODEL = _str("GEMINI_MODEL", "gemini-2.5-flash")
GROQ_API_KEY = _str("GROQ_API_KEY")
GROQ_MODEL = _str("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_API_KEY = _str("OPENROUTER_API_KEY")
OPENROUTER_MODEL = _str("OPENROUTER_MODEL", "openai/gpt-oss-20b:free")
N8N_URL = _str("N8N_URL", "http://127.0.0.1:5678")

OLLAMA_URL = _str("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = _str("OLLAMA_MODEL", "qwen3.5:4b")
OLLAMA_TIMEOUT = _int("OLLAMA_TIMEOUT", 120)
OLLAMA_MAX_ITERATIONS = _int("OLLAMA_MAX_ITERATIONS", 8)

# --- Server ----------------------------------------------------------------
API_HOST = _str("API_HOST", "127.0.0.1")
API_PORT = _int("API_PORT", 8000)
DATABASE_PATH = _str("DATABASE_PATH", str(BACKEND_ROOT / "autopilot.db"))

# --- Optional credentials --------------------------------------------------
GOOGLE_CLIENT_ID = _str("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _str("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = _str("GOOGLE_REDIRECT_URI", "http://localhost:8000/oauth/google/callback")
GMAIL_SENDER = _str("GMAIL_SENDER")

YOUTUBE_API_KEY = _str("YOUTUBE_API_KEY")
YOUTUBE_CLIENT_ID = _str("YOUTUBE_CLIENT_ID")
YOUTUBE_CLIENT_SECRET = _str("YOUTUBE_CLIENT_SECRET")
YOUTUBE_REDIRECT_URI = _str("YOUTUBE_REDIRECT_URI", "http://localhost:8000/oauth/youtube/callback")

INSTAGRAM_ACCESS_TOKEN = _str("INSTAGRAM_ACCESS_TOKEN")
INSTAGRAM_BUSINESS_ACCOUNT_ID = _str("INSTAGRAM_BUSINESS_ACCOUNT_ID")

X_API_KEY = _str("X_API_KEY")
X_API_SECRET = _str("X_API_SECRET")
X_ACCESS_TOKEN = _str("X_ACCESS_TOKEN")
X_ACCESS_TOKEN_SECRET = _str("X_ACCESS_TOKEN_SECRET")

# --- Web search tuning -----------------------------------------------------
SEARCH_MAX_RESULTS = _int("SEARCH_MAX_RESULTS", 8)
SEARCH_TIMEOUT = _int("SEARCH_TIMEOUT", 20)

# --- Paths -----------------------------------------------------------------
SAMPLE_DATA_DIR = BACKEND_ROOT / "sample_data"
SANDBOX_ROOT = BACKEND_ROOT / "sandbox"


def google_configured() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


def youtube_configured() -> bool:
    return bool(YOUTUBE_API_KEY or (YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET))


def instagram_configured() -> bool:
    return bool(INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ACCOUNT_ID)


def x_configured() -> bool:
    return bool(X_API_KEY and X_API_SECRET and X_ACCESS_TOKEN and X_ACCESS_TOKEN_SECRET)


def gemini_configured() -> bool:
    return bool(_str("GEMINI_API_KEY"))


def groq_configured() -> bool:
    return bool(_str("GROQ_API_KEY"))


def openrouter_configured() -> bool:
    return bool(_str("OPENROUTER_API_KEY"))
