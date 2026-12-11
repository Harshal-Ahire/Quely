import logging
import uuid
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

log = logging.getLogger("quely.db")

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
  id UUID PRIMARY KEY,
  workspace_id UUID NOT NULL,
  name TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  content BYTEA NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  error TEXT,
  content_hash TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  origin TEXT NOT NULL DEFAULT 'upload',
  change_note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_ws ON documents (workspace_id);

CREATE TABLE IF NOT EXISTS chunks (
  id UUID PRIMARY KEY,
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  workspace_id UUID NOT NULL,
  position INTEGER NOT NULL,
  page INTEGER,
  section TEXT,
  line_start INTEGER NOT NULL,
  line_end INTEGER NOT NULL,
  content TEXT NOT NULL,
  embedding vector({config.EMBEDDING_DIM}),
  tsv tsvector GENERATED ALWAYS AS (
    to_tsvector('english', coalesce(section, '') || ' ' || content)
  ) STORED
);
CREATE INDEX IF NOT EXISTS chunks_ws ON chunks (workspace_id);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING GIN (tsv);
-- Vector search is an exact scan: accurate and fast enough per workspace at MVP size.

CREATE TABLE IF NOT EXISTS components (
  id UUID PRIMARY KEY,
  workspace_id UUID NOT NULL,
  name TEXT NOT NULL,
  name_key TEXT NOT NULL,
  type TEXT NOT NULL,
  origin TEXT NOT NULL DEFAULT 'extracted',
  note TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, name_key)
);

CREATE TABLE IF NOT EXISTS mentions (
  component_id UUID NOT NULL REFERENCES components(id) ON DELETE CASCADE,
  chunk_id UUID NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
  description TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (component_id, chunk_id)
);

CREATE TABLE IF NOT EXISTS relationships (
  id UUID PRIMARY KEY,
  workspace_id UUID NOT NULL,
  source_id UUID NOT NULL REFERENCES components(id) ON DELETE CASCADE,
  target_id UUID NOT NULL REFERENCES components(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  evidence TEXT NOT NULL DEFAULT '',
  chunk_id UUID REFERENCES chunks(id) ON DELETE CASCADE,
  inferred BOOLEAN NOT NULL DEFAULT false,
  rationale TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'extracted',
  UNIQUE (source_id, target_id, kind, chunk_id)
);
CREATE INDEX IF NOT EXISTS relationships_ws ON relationships (workspace_id);

-- Things a person deleted or renamed by hand: re-reading a document must not bring them back.
CREATE TABLE IF NOT EXISTS suppressed (
  workspace_id UUID NOT NULL,
  key TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, key)
);

CREATE TABLE IF NOT EXISTS shares (
  id TEXT PRIMARY KEY,
  payload JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

# Older databases (created by an earlier version) are upgraded in place. Every line is idempotent.
MIGRATIONS = """
ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_hash TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'upload';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS change_note TEXT;
ALTER TABLE chunks ALTER COLUMN embedding DROP NOT NULL;
ALTER TABLE components ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'extracted';
ALTER TABLE components ADD COLUMN IF NOT EXISTS note TEXT NOT NULL DEFAULT '';
ALTER TABLE components ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE relationships ADD COLUMN IF NOT EXISTS inferred BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE relationships ADD COLUMN IF NOT EXISTS rationale TEXT NOT NULL DEFAULT '';
ALTER TABLE relationships ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'extracted';
ALTER TABLE relationships ALTER COLUMN chunk_id DROP NOT NULL;
ALTER TABLE relationships ALTER COLUMN evidence SET DEFAULT '';
"""

_pool: ConnectionPool | None = None


def init() -> None:
    global _pool
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set")
    _pool = ConnectionPool(
        config.DATABASE_URL,
        min_size=1,
        max_size=config.DB_POOL_MAX,
        kwargs={"row_factory": dict_row},
        check=ConnectionPool.check_connection,
    )
    with connection() as conn:
        conn.execute(SCHEMA)
        conn.execute(MIGRATIONS)
        # Background jobs do not survive a restart.
        conn.execute(
            "UPDATE documents SET status = 'failed', error = 'Interrupted by a restart. Upload again.' "
            "WHERE status IN ('queued', 'processing')"
        )


def close() -> None:
    if _pool:
        _pool.close()


def ping() -> bool:
    try:
        with connection() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@contextmanager
def connection():
    """One transaction: commits on success, rolls back on error."""
    assert _pool is not None, "database not initialised"
    with _pool.connection() as conn:
        yield conn


def delete_workspace(workspace_id: str) -> None:
    try:
        ws = str(uuid.UUID(workspace_id))
    except ValueError:
        return
    with connection() as conn:
        conn.execute("DELETE FROM documents WHERE workspace_id = %s", (ws,))
        conn.execute("DELETE FROM components WHERE workspace_id = %s", (ws,))
        conn.execute("DELETE FROM suppressed WHERE workspace_id = %s", (ws,))


def purge_old(hours: int | None = None) -> None:
    """Drop sessions and shares past their lifetime (keeps the free database small)."""
    hours = hours or config.SESSION_HOURS
    with connection() as conn:
        conn.execute("DELETE FROM documents WHERE created_at < now() - make_interval(hours => %s)", (hours,))
        conn.execute(
            "DELETE FROM components c WHERE c.origin = 'extracted' "
            "AND NOT EXISTS (SELECT 1 FROM mentions m WHERE m.component_id = c.id)"
        )
        # Hand-made parts of a session that has no documents left.
        conn.execute(
            "DELETE FROM components c WHERE c.created_at < now() - make_interval(hours => %s) "
            "AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.workspace_id = c.workspace_id)",
            (hours,),
        )
        conn.execute("DELETE FROM suppressed WHERE created_at < now() - make_interval(hours => %s)", (hours,))
        conn.execute("DELETE FROM shares WHERE created_at < now() - make_interval(days => %s)", (config.SHARE_TTL_DAYS,))
