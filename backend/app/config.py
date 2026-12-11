import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


DATABASE_URL = os.getenv("DATABASE_URL", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_DIM = 768  # must match vector(768) in db.py

# Limits per upload / workspace
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_FILES_PER_UPLOAD = 30
MAX_DOCS_PER_WORKSPACE = 60
MAX_CHUNKS_PER_DOC = 150
MAX_VISION_PAGES = _int("MAX_VISION_PAGES", 12)  # scanned pages / images read through the model per file
EVIDENCE_LIMIT = 8

# Concurrency: documents are processed in parallel, but model calls share a small budget.
INGEST_WORKERS = _int("INGEST_WORKERS", 3)
LLM_CONCURRENCY = _int("LLM_CONCURRENCY", 4)
DB_POOL_MAX = _int("DB_POOL_MAX", 8)

# Sessions and shares
SESSION_HOURS = _int("SESSION_HOURS", 6)
SHARE_TTL_DAYS = _int("SHARE_TTL_DAYS", 14)
MAX_SHARE_BYTES = 600 * 1024

# Abuse protection for the public demo (per client address, in-memory)
RATE_CHAT_PER_MIN = _int("RATE_CHAT_PER_MIN", 12)
RATE_UPLOAD_PER_HOUR = _int("RATE_UPLOAD_PER_HOUR", 15)
RATE_CONNECT_PER_HOUR = _int("RATE_CONNECT_PER_HOUR", 10)
RATE_SHARE_PER_HOUR = _int("RATE_SHARE_PER_HOUR", 10)
DAILY_QUESTION_CAP = _int("DAILY_QUESTION_CAP", 500)  # protects the free model quota for everyone

# Monitoring
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_JSON = os.getenv("LOG_JSON", "1") != "0"
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
RELEASE = os.getenv("RENDER_GIT_COMMIT", os.getenv("GIT_SHA", ""))[:12]
