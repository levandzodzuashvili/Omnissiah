"""Async pgvector-aware storage layer."""
from __future__ import annotations
import json
from typing import Any

import asyncpg
from pgvector.asyncpg import register_vector


class MemoryStore:
    def __init__(self, db_url: str) -> None:
        # asyncpg wants postgres:// or postgresql://, but NOT postgresql+asyncpg://
        # Strip the SQLAlchemy-style driver suffix if present.
        if "+asyncpg" in db_url:
            db_url = db_url.replace("+asyncpg", "")
        self.db_url = db_url
        self.pool: asyncpg.Pool | None = None

    async def init(self) -> None:
        async def _on_connect(conn: asyncpg.Connection) -> None:
            await register_vector(conn)
        self.pool = await asyncpg.create_pool(
            dsn=self.db_url,
            min_size=1,
            max_size=10,
            init=_on_connect,
        )

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def upsert(
        self,
        *,
        title: str,
        category: str,
        content: str,
        embedding: list[float],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        assert self.pool is not None, "call init() first"
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO memory (category, title, content, embedding, metadata)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (title) DO UPDATE SET
                    category   = EXCLUDED.category,
                    content    = EXCLUDED.content,
                    embedding  = EXCLUDED.embedding,
                    metadata   = EXCLUDED.metadata,
                    updated_at = now(),
                    hit_count  = memory.hit_count + 1
                """,
                category, title, content, embedding, json.dumps(metadata or {}),
            )

    async def search(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 5,
        threshold: float = 0.7,
    ) -> list[asyncpg.Record]:
        assert self.pool is not None, "call init() first"
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                """
                SELECT id, title, content, category,
                       1 - (embedding <=> $1) AS similarity
                FROM memory
                WHERE 1 - (embedding <=> $1) > $2
                ORDER BY embedding <=> $1
                LIMIT $3
                """,
                query_embedding, threshold, top_k,
            )

    async def count(self) -> int:
        assert self.pool is not None, "call init() first"
        async with self.pool.acquire() as conn:
            return await conn.fetchval("SELECT count(*) FROM memory")
