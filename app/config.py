"""Central configuration; every value comes from environment variables."""
import os


def _bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


APP_NAME = os.getenv("APP_NAME", "AirframeAcademy")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://poh:poh@localhost:5432/poh")
SESSION_SECRET = os.getenv("SESSION_SECRET", "change-me")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
DATA_DIR = os.getenv("DATA_DIR", "/data")
PORT = int(os.getenv("PORT", "8000"))
SECURE_COOKIES = _bool("SECURE_COOKIES")

ABACUS_API_KEY = os.getenv("ABACUS_API_KEY", "")
ABACUS_BASE_URL = os.getenv("ABACUS_BASE_URL", "https://routellm.abacus.ai/v1")
ABACUS_TEXT_MODEL = os.getenv("ABACUS_TEXT_MODEL", "route-llm")
ABACUS_VISION_MODEL = os.getenv("ABACUS_VISION_MODEL", "gpt-4o")
ABACUS_VISION_FALLBACK_MODEL = os.getenv("ABACUS_VISION_FALLBACK_MODEL", "gpt-4.1")
ABACUS_SEARCH_MODEL = os.getenv("ABACUS_SEARCH_MODEL", "route-llm")
MANUAL_SEARCH_PROVIDER = os.getenv("MANUAL_SEARCH_PROVIDER", "abacus_llm")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "180"))
MAX_LESSON_SOURCE_CHARS = int(os.getenv("MAX_LESSON_SOURCE_CHARS", "24000"))
MAX_HOTSPOT_FIGURES = int(os.getenv("MAX_HOTSPOT_FIGURES", "40"))

# TESTING ONLY: deterministic offline generator. Never enable in production.
MOCK_LLM = _bool("MOCK_LLM")

DOCS_DIR = os.path.join(DATA_DIR, "documents")
FIG_DIR = os.path.join(DATA_DIR, "figures")
