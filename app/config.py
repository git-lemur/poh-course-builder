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
MAX_HOTSPOT_FIGURES = int(os.getenv("MAX_HOTSPOT_FIGURES", "10"))

# ---- cost controls for PDF -> course generation (see README "Generation cost") ----
# Cheap model: per-section fact extraction (most of the tokens). Author model: course plan + final lesson writing.
ABACUS_CHEAP_MODEL = os.getenv("ABACUS_CHEAP_MODEL", "gpt-4o-mini")
ABACUS_AUTHOR_MODEL = os.getenv("ABACUS_AUTHOR_MODEL", "") or ABACUS_TEXT_MODEL
MAX_PAGES_PER_JOB = int(os.getenv("MAX_PAGES_PER_JOB", "400"))          # selected content pages per generation job
MAX_SECTION_CHARS = int(os.getenv("MAX_SECTION_CHARS", "16000"))        # source chars per cheap extraction call
MAX_LESSONS_PER_JOB = int(os.getenv("MAX_LESSONS_PER_JOB", "40"))       # author-model lesson calls per job
MAX_AUTHOR_SOURCE_CHARS = int(os.getenv("MAX_AUTHOR_SOURCE_CHARS", "3000"))  # raw excerpt sent with the facts
OCR_ENABLED = _bool("OCR_ENABLED", "true")                               # local tesseract, pages without text only
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "300"))
ENABLE_VISION_HOTSPOTS = _bool("ENABLE_VISION_HOTSPOTS")                 # send figure images to a vision model (off)
MAX_LESSON_SOURCE_CHARS = MAX_SECTION_CHARS  # legacy name
# Optional: credits per 1M tokens for each model, only used to show a credit estimate to the admin (0 = tokens only).
CREDITS_PER_1M_CHEAP = float(os.getenv("CREDITS_PER_1M_CHEAP", "0") or 0)
CREDITS_PER_1M_AUTHOR = float(os.getenv("CREDITS_PER_1M_AUTHOR", "0") or 0)

# TESTING ONLY: deterministic offline generator. Never enable in production.
MOCK_LLM = _bool("MOCK_LLM")

DOCS_DIR = os.path.join(DATA_DIR, "documents")
FIG_DIR = os.path.join(DATA_DIR, "figures")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
