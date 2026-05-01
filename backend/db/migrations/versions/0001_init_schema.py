"""init schema with pgvector + memory + task_runs tables

Revision ID: 0001_init_schema
Revises:
Create Date: 2026-05-01

"""
from __future__ import annotations
from alembic import op


revision = "0001_init_schema"
down_revision = None
branch_labels = None
depends_on = None


# Embedding dimension MUST match EMBEDDING_DIMENSIONS in .env (default 384 for all-MiniLM-L6-v2).
EMBEDDING_DIM = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")  # for gen_random_uuid()

    op.execute(f"""
        CREATE TABLE memory (
            id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            category    TEXT        NOT NULL CHECK (category IN ('lesson','pattern','regression')),
            title       TEXT        NOT NULL UNIQUE,
            content     TEXT        NOT NULL,
            embedding   vector({EMBEDDING_DIM}),
            metadata    JSONB       NOT NULL DEFAULT '{{}}'::jsonb,
            hit_count   INT         NOT NULL DEFAULT 0,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # ivfflat is good enough for tens of thousands of rows; switch to hnsw for larger sets.
    op.execute("""
        CREATE INDEX memory_embedding_idx
        ON memory USING ivfflat (embedding vector_cosine_ops)
        WITH (lists = 100)
    """)
    op.execute("CREATE INDEX memory_category_idx ON memory (category)")

    op.execute("""
        CREATE TABLE task_runs (
            id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            run_id          TEXT        NOT NULL UNIQUE,
            user_prompt     TEXT        NOT NULL,
            status          TEXT        NOT NULL CHECK (status IN ('queued','running','complete','error')),
            task_graph      JSONB,
            task_results    JSONB       NOT NULL DEFAULT '{}'::jsonb,
            gate_output     JSONB,
            errors          JSONB       NOT NULL DEFAULT '[]'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX task_runs_status_idx ON task_runs (status)")
    op.execute("CREATE INDEX task_runs_created_at_idx ON task_runs (created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS task_runs")
    op.execute("DROP TABLE IF EXISTS memory")
    # Don't drop pgvector / pgcrypto extensions — other databases may use them.
