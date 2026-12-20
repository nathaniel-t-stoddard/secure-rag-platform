"""Documents, chunks, ingest jobs and query traces, protected by row-level security.

Access rule (``rag_can_read_ctx``): a user reads a row when the row's classification rank is at or
below their clearance, the row has no departments or shares one with the user, and the row's
need-to-know group (if any) is one of the user's groups.

The rule reads the user's attributes only from ``rag_ctx()``, which verifies the HMAC on the
``rag.ctx`` setting with a key in ``rag_secrets``. The app role can neither read that table nor
change the function, so it cannot grant itself access by setting ``rag.ctx`` directly.

Revision ID: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = r"""
-- Extensions are created by infra/db/init-roles.sh (they need a superuser); fail early if missing.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')
     OR NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pgcrypto') THEN
    RAISE EXCEPTION 'extensions vector and pgcrypto are missing: run infra/db/init-roles.sh first';
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_reader') THEN
    RAISE EXCEPTION 'role rag_reader is missing: run infra/db/init-roles.sh as the superuser first';
  END IF;
END $$;

CREATE FUNCTION rag_rank(classification text) RETURNS smallint
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE classification WHEN 'PUBLIC' THEN 0 WHEN 'INTERNAL' THEN 1
                             WHEN 'CONFIDENTIAL' THEN 2 WHEN 'RESTRICTED' THEN 3 END::smallint
$$;

-- Secrets readable only by the owner (the app role has no grant).
CREATE TABLE rag_secrets (name text PRIMARY KEY, value bytea NOT NULL);
REVOKE ALL ON rag_secrets FROM PUBLIC;
ALTER TABLE rag_secrets ENABLE ROW LEVEL SECURITY;  -- no policies: even a stray grant reads nothing

CREATE TABLE documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_key text NOT NULL UNIQUE,
  title text NOT NULL,
  source_type text NOT NULL CHECK (source_type IN ('nist', 'far', 'company', 'upload')),
  format text NOT NULL CHECK (format IN ('oscal-json', 'far-html', 'html', 'markdown', 'docx', 'pdf', 'text')),
  file_name text,
  classification text NOT NULL CHECK (classification IN ('PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')),
  classification_rank smallint GENERATED ALWAYS AS (rag_rank(classification)) STORED,
  departments text[] NOT NULL DEFAULT '{}',
  need_to_know text,
  owner text,
  content bytea,
  -- The data classification standard: above INTERNAL, a document names its departments.
  CONSTRAINT labeled_compartments CHECK (classification IN ('PUBLIC', 'INTERNAL') OR cardinality(departments) > 0),
  CONSTRAINT public_has_no_compartments CHECK (classification <> 'PUBLIC' OR (cardinality(departments) = 0 AND need_to_know IS NULL)),
  sha256 text NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
  error text,
  chunk_count int NOT NULL DEFAULT 0,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
  ord int NOT NULL,
  section_key text NOT NULL,
  doc_title text NOT NULL DEFAULT '',  -- copied from the document by trigger, for full-text search
  locator text NOT NULL,
  heading text NOT NULL,
  text text NOT NULL,
  word_count int NOT NULL,
  embedding vector(384) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english', doc_title || ' ' || locator || ' ' || heading), 'A')
    || setweight(to_tsvector('english', text), 'B')
  ) STORED,
  classification text NOT NULL,
  classification_rank smallint GENERATED ALWAYS AS (rag_rank(classification)) STORED,
  departments text[] NOT NULL,
  need_to_know text,
  flags jsonb NOT NULL DEFAULT '{}',
  UNIQUE (document_id, ord)
);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX chunks_section ON chunks (section_key);

-- A chunk always carries its document's labels: copied here, never supplied by the writer.
CREATE FUNCTION rag_chunk_labels() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  SELECT d.classification, d.departments, d.need_to_know, d.title
    INTO NEW.classification, NEW.departments, NEW.need_to_know, NEW.doc_title
    FROM documents d WHERE d.id = NEW.document_id;
  RETURN NEW;
END $$;
CREATE TRIGGER chunks_labels BEFORE INSERT OR UPDATE ON chunks FOR EACH ROW EXECUTE FUNCTION rag_chunk_labels();

CREATE FUNCTION rag_relabel_chunks() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE chunks SET classification = NEW.classification WHERE document_id = NEW.id;  -- trigger copies all labels
  RETURN NEW;
END $$;
CREATE TRIGGER documents_relabel AFTER UPDATE OF classification, departments, need_to_know, title ON documents
  FOR EACH ROW EXECUTE FUNCTION rag_relabel_chunks();

CREATE TABLE ingest_jobs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
  attempts int NOT NULL DEFAULT 0,
  error text,
  worker text,
  enqueued_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  finished_at timestamptz
);
CREATE INDEX ingest_jobs_queued ON ingest_jobs (id) WHERE status = 'queued';

CREATE TABLE query_traces (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  username text NOT NULL,
  question text NOT NULL,
  mode text NOT NULL,
  abstained boolean NOT NULL,
  answer text,
  -- Every chunk the query retrieved (not only those cited): the trace reveals all of them.
  source_chunk_ids bigint[] NOT NULL DEFAULT '{}',
  payload jsonb NOT NULL DEFAULT '{}',
  total_ms int NOT NULL,
  cost_usd numeric(10, 6) NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX query_traces_created ON query_traces (created_at DESC);

-- Verified access context: NULL unless rag.ctx is signed with the key and not expired.
CREATE FUNCTION rag_ctx() RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  raw text := current_setting('rag.ctx', true);
  payload bytea;
  key bytea;
  body jsonb;
BEGIN
  IF raw IS NULL OR raw = '' OR position('.' IN raw) = 0 THEN
    RETURN NULL;
  END IF;
  SELECT value INTO key FROM rag_secrets WHERE name = 'context_key';
  IF key IS NULL THEN
    RETURN NULL;
  END IF;
  BEGIN
    payload := decode(split_part(raw, '.', 1), 'base64');
  EXCEPTION WHEN others THEN
    RETURN NULL;
  END;
  IF encode(hmac(payload, key, 'sha256'), 'hex') <> split_part(raw, '.', 2) THEN
    RETURN NULL;
  END IF;
  body := convert_from(payload, 'UTF8')::jsonb;
  IF (body ->> 'exp')::bigint < extract(epoch FROM now()) THEN
    RETURN NULL;
  END IF;
  RETURN body;
END $$;
REVOKE ALL ON FUNCTION rag_ctx() FROM PUBLIC;

CREATE FUNCTION rag_can_read_ctx(ctx jsonb, rank smallint, departments text[], need_to_know text) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT coalesce(
    ctx IS NOT NULL
    AND rank <= (ctx ->> 'clearance')::int
    AND (cardinality(departments) = 0 OR (ctx -> 'departments') ?| departments)
    AND (need_to_know IS NULL OR (ctx -> 'groups') ? need_to_know),
    false)
$$;

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingest_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE query_traces ENABLE ROW LEVEL SECURITY;

-- (SELECT rag_ctx()) runs once per statement as an InitPlan, not once per row.
CREATE POLICY documents_read ON documents FOR SELECT TO rag_reader
  USING (rag_can_read_ctx((SELECT rag_ctx()), classification_rank, departments, need_to_know));
-- Uploaders can only create documents they could read themselves.
CREATE POLICY documents_upload ON documents FOR INSERT TO rag_reader
  WITH CHECK (
    rag_can_read_ctx((SELECT rag_ctx()), rag_rank(classification), departments, need_to_know)
    AND ((SELECT rag_ctx()) -> 'groups') ? 'uploader'
    AND created_by = (SELECT rag_ctx()) ->> 'sub'
  );
CREATE POLICY chunks_read ON chunks FOR SELECT TO rag_reader
  USING (rag_can_read_ctx((SELECT rag_ctx()), classification_rank, departments, need_to_know));
CREATE POLICY jobs_read ON ingest_jobs FOR SELECT TO rag_reader
  USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
CREATE POLICY jobs_enqueue ON ingest_jobs FOR INSERT TO rag_reader
  WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
-- A trace is as sensitive as its sources: visible to its author, or to an administrator who can
-- read every chunk it used (chunks are themselves filtered by RLS inside this subquery).
CREATE POLICY traces_read ON query_traces FOR SELECT TO rag_reader
  USING (
    username = (SELECT rag_ctx()) ->> 'sub'
    OR (((SELECT rag_ctx()) -> 'groups') ? 'admin'
        AND cardinality(source_chunk_ids) = (SELECT count(*) FROM chunks c WHERE c.id = ANY (source_chunk_ids)))
  );
CREATE POLICY traces_write ON query_traces FOR INSERT TO rag_reader
  WITH CHECK (username = (SELECT rag_ctx()) ->> 'sub');

-- Counts without content, so administrators can run the platform without reading what's in it.
-- Both return nothing unless the verified context carries the admin group.
CREATE FUNCTION rag_corpus_summary()
RETURNS TABLE (classification text, documents bigint, chunks bigint, ready bigint, failed bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT d.classification, count(*), coalesce(sum(d.chunk_count), 0)::bigint,
         count(*) FILTER (WHERE d.status = 'ready'), count(*) FILTER (WHERE d.status = 'failed')
  FROM documents d
  WHERE coalesce((rag_ctx() -> 'groups') ? 'admin', false)
  GROUP BY d.classification ORDER BY min(d.classification_rank)
$$;
CREATE FUNCTION rag_trace_summary(since timestamptz)
RETURNS TABLE (queries bigint, abstained bigint, p50_ms double precision, p95_ms double precision, cost_usd numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT count(*), count(*) FILTER (WHERE abstained),
         percentile_cont(0.5) WITHIN GROUP (ORDER BY total_ms), percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms),
         coalesce(sum(t.cost_usd), 0)
  FROM query_traces t
  WHERE t.created_at >= since AND coalesce((rag_ctx() -> 'groups') ? 'admin', false)
$$;
REVOKE ALL ON FUNCTION rag_corpus_summary() FROM PUBLIC;
REVOKE ALL ON FUNCTION rag_trace_summary(timestamptz) FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO rag_reader;
GRANT SELECT ON documents, chunks, ingest_jobs, query_traces TO rag_reader;
GRANT INSERT ON documents, ingest_jobs, query_traces TO rag_reader;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO rag_reader;
GRANT EXECUTE ON FUNCTION rag_ctx(), rag_corpus_summary(), rag_trace_summary(timestamptz) TO rag_reader;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS query_traces, ingest_jobs, chunks, documents, rag_secrets CASCADE;
DROP FUNCTION IF EXISTS rag_ctx(), rag_can_read_ctx(jsonb, smallint, text[], text), rag_corpus_summary(),
  rag_trace_summary(timestamptz), rag_chunk_labels(), rag_relabel_chunks(), rag_rank(text);
"""


def split_sql(script: str) -> list[str]:
    """Split on semicolons outside dollar-quoted bodies and comments (asyncpg runs one statement at a time)."""
    statements, buf, in_dollar, i = [], [], False, 0
    while i < len(script):
        if script.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        ch = script[i]
        if not in_dollar and script.startswith("--", i):
            end = script.find("\n", i)
            i = len(script) if end == -1 else end
            continue
        if ch == ";" and not in_dollar:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def upgrade() -> None:
    for statement in split_sql(UPGRADE):
        op.execute(statement)


def downgrade() -> None:
    for statement in split_sql(DOWNGRADE):
        op.execute(statement)
