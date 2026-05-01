"""Seed pgvector with starter lessons. Idempotent (uses ON CONFLICT (title))."""
from __future__ import annotations
import asyncio
import os
import sys
from pathlib import Path

# Allow running from repo root or from backend/.
_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from memory.embedding import embed_text                      # noqa: E402
from memory.storage import MemoryStore                       # noqa: E402
from utils.config import DATABASE_URL                        # noqa: E402


LESSONS = [
    {
        "title": "Always null-check optional foreign keys before downstream lookup",
        "category": "lesson",
        "content": (
            "When dereferencing optional FKs (e.g. drone?.theater_id), guard with "
            "`if (!drone?.theater_id) return null;` before downstream lookups. "
            "Silent undefined → DB query with NaN → confusing 500."
        ),
        "tags": ["typescript", "null-safety"],
    },
    {
        "title": "Supabase RLS: enable for every new table at creation",
        "category": "lesson",
        "content": (
            "Run `ALTER TABLE foo ENABLE ROW LEVEL SECURITY;` immediately after CREATE TABLE. "
            "Default-disabled RLS means service-role queries pass while user JWT queries "
            "either return everything (bad) or nothing (silent UI bug)."
        ),
        "tags": ["supabase", "security", "postgres"],
    },
    {
        "title": "Zod optional vs nullable vs default: pick deliberately",
        "category": "pattern",
        "content": (
            "z.string().optional() = string | undefined. "
            "z.string().nullable() = string | null. "
            "z.string().default('x') = string (never absent). "
            "Mixing them on form schemas leads to runtime undefined-vs-null confusion."
        ),
        "tags": ["zod", "typescript", "validation"],
    },
    {
        "title": "Hydration mismatch: never render Date.now() or Math.random() on first paint",
        "category": "lesson",
        "content": (
            "Server and client render at different times → mismatched HTML → React hydration error. "
            "Render dynamic values inside useEffect, or wrap in <Suspense> with a stable fallback."
        ),
        "tags": ["react", "next.js", "hydration"],
    },
    {
        "title": "Always pass timeout= to subprocess.run / asyncio subprocesses",
        "category": "pattern",
        "content": (
            "A subprocess that hangs takes the orchestrator with it. Set a hard timeout; "
            "use asyncio.wait_for + proc.kill() on TimeoutError. Map rc=124 to TIMEOUT in your error model."
        ),
        "tags": ["python", "subprocess", "reliability"],
    },
    {
        "title": "pgvector dimensions: fixed at column creation, painful to migrate",
        "category": "lesson",
        "content": (
            "vector(384) and vector(1536) are different types. Changing dimensions requires DROP COLUMN + "
            "ADD COLUMN + re-embed every row. Pick the model for your use case BEFORE seeding."
        ),
        "tags": ["pgvector", "postgres", "embeddings"],
    },
    {
        "title": "asyncpg + pgvector: register the type on pool init",
        "category": "pattern",
        "content": (
            "`pool = await asyncpg.create_pool(dsn, init=lambda c: pgvector.asyncpg.register_vector(c))`. "
            "Without this, embedding=$1 raises 'cannot adapt type list'."
        ),
        "tags": ["asyncpg", "pgvector", "python"],
    },
    {
        "title": "FastAPI SSE endpoints must yield bytes/strings, not dicts",
        "category": "pattern",
        "content": (
            "StreamingResponse needs an async generator yielding `f\"data: {json.dumps(payload)}\\n\\n\"`. "
            "Yielding a dict gives 'cannot serialize dict to bytes' deep in starlette."
        ),
        "tags": ["fastapi", "sse", "starlette"],
    },
    {
        "title": "EventSource cannot send custom headers; proxy through Next.js",
        "category": "lesson",
        "content": (
            "`new EventSource(url)` only sends cookies. To inject X-API-Key, write a Next.js Route Handler "
            "(`app/api/stream/[id]/route.ts`) that fetches the upstream SSE with the header and re-streams it."
        ),
        "tags": ["next.js", "sse", "auth"],
    },
    {
        "title": "Pydantic v2: `pass` is a reserved word; use `passed` for booleans",
        "category": "lesson",
        "content": (
            "`pass: bool` errors at class-body parse time. Aliasing via Field(alias='pass') works "
            "but adds round-trip footguns. Just rename to `passed` and move on."
        ),
        "tags": ["pydantic", "python"],
    },
]


async def main() -> None:
    print(f"Seeding {len(LESSONS)} lessons -> {DATABASE_URL}")
    store = MemoryStore(DATABASE_URL)
    await store.init()
    try:
        for lesson in LESSONS:
            emb = await embed_text(lesson["content"])
            await store.upsert(
                title=lesson["title"],
                category=lesson["category"],
                content=lesson["content"],
                embedding=emb,
                metadata={"tags": lesson["tags"]},
            )
        total = await store.count()
        print(f"Done. memory.count() = {total}")
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
