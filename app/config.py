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
# Manual finder (see app/search.py): "auto" or a comma-separated list of abacus, duckduckgo, brave, tavily
MANUAL_SEARCH_PROVIDERS = os.getenv("SEARCH_PROVIDER") or os.getenv("MANUAL_SEARCH_PROVIDERS") or "abacus_agent"
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
MANUAL_SEARCH_MAX_CANDIDATES = int(os.getenv("MANUAL_SEARCH_MAX_CANDIDATES", "8"))
MANUAL_MAX_PDF_MB = int(os.getenv("MANUAL_MAX_PDF_MB", "150"))
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "180"))
MAX_LESSON_SOURCE_CHARS = int(os.getenv("MAX_LESSON_SOURCE_CHARS", "24000"))
MAX_HOTSPOT_FIGURES = int(os.getenv("MAX_HOTSPOT_FIGURES", "40"))

# TESTING ONLY: deterministic offline generator. Never enable in production.
MOCK_LLM = _bool("MOCK_LLM")

DOCS_DIR = os.path.join(DATA_DIR, "documents")
FIG_DIR = os.path.join(DATA_DIR, "figures")
