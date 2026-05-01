# Omnissiah — Phase 1 Implementation Roadmap

## From scaffold to working MVP (CLI-driven)

**Target completion:** 4 weeks (solo) / 2 weeks (pair)
**Definition of done:** end-to-end pipeline runs without human intervention; gate validates code; lessons stored.

---

## Overview

Phase 1 delivers a working, deterministic orchestrator that:

1. Takes a user prompt
2. Fetches relevant lessons from pgvector (RAG)
3. Plans task decomposition via the **Claude Code CLI** subprocess
4. Routes tasks deterministically (pure Python, no LLM)
5. Executes tasks via **Codex / Gemini / Claude CLI** subprocesses
6. Validates output deterministically (eslint / tsc / vitest / pytest)
7. Persists lessons via local sentence-transformers + pgvector
8. Streams progress to the dashboard via FastAPI SSE

**Out of scope (Phase 2+):** production deployment, multi-user auth, advanced reviewer/retry, VSCode plugin, real-time CLI output streaming.

> Every LLM call is a `subprocess.run([...], timeout=...)` of an installed CLI. There are no API SDK clients in this codebase.

---

## Sprint breakdown

### Sprint 1 — Foundation (Week 1)

**Goal:** scaffolding, schemas, graph wiring with stub nodes that compile.

#### 1.1 Pydantic schemas — single source of truth

**File:** `backend/orchestrator/schemas.py`

Define all data shapes here once. `state.py` re-uses them; nothing else duplicates them.

```python
from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field


class TaskType(str, Enum):
    ARCHITECT = "architect"
    IMPLEMENT = "implement"
    EXPLORE   = "explore"
    VALIDATE  = "validate"


class TaskStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED  = "FAILED"
    BLOCKED = "BLOCKED"


class Task(BaseModel):
    id: str
    type: TaskType
    title: str
    description: str
    dependencies: list[str] = Field(default_factory=list)
    tools_required: list[str] = Field(default_factory=list)
    success_criteria: str
    worker_assignment: str | None = None  # filled by router


class TaskGraph(BaseModel):
    task_id: str
    user_prompt: str
    tasks: list[Task]
    rationale: str
    estimated_tokens: int
    created_at: datetime = Field(default_factory=datetime.utcnow)


class TaskResult(BaseModel):
    task_id: str
    worker: Literal["claude", "codex", "gemini"]
    status: TaskStatus
    output: str
    artifacts: list[str] = Field(default_factory=list)
    errors: str | None = None
    tokens_used: int        # rough estimate: chars // 4
    duration_ms: int


class GateResult(BaseModel):
    # NB: `passed`, not `pass_` — `pass` is a Python keyword and aliasing
    # with Pydantic's Field(alias=...) adds avoidable footguns.
    passed: bool
    checks: dict[str, bool]
    errors: list[str] = Field(default_factory=list)
    coverage: dict[str, float] | None = None
    duration_ms: int


class LessonFile(BaseModel):
    title: str
    category: Literal["lesson", "pattern", "regression"]
    content: str
    tags: list[str] = Field(default_factory=list)
    error_context: str | None = None
    metadata: dict = Field(default_factory=dict)
```

**Deliverables:**
- [ ] All models instantiate without validation errors
- [ ] `TaskGraph(...).model_dump_json()` round-trips cleanly

**Test:** `pytest tests/test_schemas.py -v`

---

#### 1.2 Graph state

**File:** `backend/orchestrator/state.py`

```python
from __future__ import annotations
from typing import TypedDict
from orchestrator.schemas import TaskGraph, TaskResult, GateResult, LessonFile


class GraphState(TypedDict):
    run_id: str
    user_prompt: str
    lessons: list[str]                  # RAG output (already serialized to strings)
    task_graph: TaskGraph | None
    task_results: dict[str, TaskResult] # keyed by task.id
    gate_pass: bool
    gate_output: GateResult | None
    memory_entry: LessonFile | None
    errors: list[str]                   # accumulated soft errors


def initial_state(run_id: str, user_prompt: str) -> GraphState:
    """Always use this — guarantees every key is present so node code
    can do `state['errors'].append(...)` without KeyError."""
    return GraphState(
        run_id=run_id,
        user_prompt=user_prompt,
        lessons=[],
        task_graph=None,
        task_results={},
        gate_pass=False,
        gate_output=None,
        memory_entry=None,
        errors=[],
    )
```

**Deliverables:**
- [ ] `GraphState` is a flat TypedDict (no nested Pydantic in the dict — Pydantic objects sit *as values*, the dict itself is plain)
- [ ] `initial_state(...)` always returns a fully-populated dict

---

#### 1.3 Graph definition

**File:** `backend/orchestrator/graph.py`

Two correctness points the original sketch had wrong:

1. Use the `START` and `END` constants — passing the string `"END"` is a silent bug.
2. Workers must be conditionally entered. If we `add_edge("router", "codex_worker")` and likewise for the other two, all three workers always run regardless of routing. The fix is `add_conditional_edges` from the router that returns the **list** of worker node names with assigned tasks (LangGraph fans out to multiple branches).

```python
from __future__ import annotations
from langgraph.graph import StateGraph, START, END

from orchestrator.state import GraphState
from orchestrator.nodes.rag_fetch import rag_fetch_node
from orchestrator.nodes.planner import planner_node
from orchestrator.nodes.router import router_node, workers_to_run
from orchestrator.nodes.workers import (
    codex_worker_node,
    gemini_worker_node,
    claude_worker_node,
)
from orchestrator.nodes.gate import gate_node
from orchestrator.nodes.memory_writer import memory_writer_node


def build_graph():
    g = StateGraph(GraphState)

    g.add_node("rag_fetch", rag_fetch_node)
    g.add_node("planner", planner_node)
    g.add_node("router", router_node)
    g.add_node("codex_worker", codex_worker_node)
    g.add_node("gemini_worker", gemini_worker_node)
    g.add_node("claude_worker", claude_worker_node)
    g.add_node("gate", gate_node)
    g.add_node("memory_writer", memory_writer_node)

    g.add_edge(START, "rag_fetch")
    g.add_edge("rag_fetch", "planner")
    g.add_edge("planner", "router")

    # Fan out only to workers that have at least one assigned task.
    g.add_conditional_edges(
        "router",
        workers_to_run,
        {
            "codex_worker":  "codex_worker",
            "gemini_worker": "gemini_worker",
            "claude_worker": "claude_worker",
            "gate":          "gate",          # no work → straight to gate (will pass trivially)
        },
    )

    g.add_edge("codex_worker", "gate")
    g.add_edge("gemini_worker", "gate")
    g.add_edge("claude_worker", "gate")

    g.add_conditional_edges(
        "gate",
        lambda s: "memory_writer" if s["gate_pass"] else END,
        {"memory_writer": "memory_writer", END: END},
    )

    g.add_edge("memory_writer", END)
    return g.compile()


GRAPH = build_graph()
```

**Deliverables:**
- [ ] `python -c "from orchestrator.graph import GRAPH; print(GRAPH.get_graph().draw_mermaid())"` prints a valid Mermaid diagram
- [ ] No-op end-to-end run completes (with stub nodes filled in §1.4)

---

#### 1.4 Node stubs

**File:** `backend/orchestrator/nodes/__init__.py`

Empty — each node is in its own module so the graph wiring stays readable. Stubs to bring up the graph:

```python
# backend/orchestrator/nodes/rag_fetch.py
from orchestrator.state import GraphState

async def rag_fetch_node(state: GraphState) -> GraphState:
    state["lessons"] = []   # filled in Sprint 3
    return state
```

```python
# backend/orchestrator/nodes/planner.py — stub for Sprint 1
from orchestrator.state import GraphState

async def planner_node(state: GraphState) -> GraphState:
    return state            # Sprint 2 fills task_graph
```

```python
# backend/orchestrator/nodes/router.py — stub for Sprint 1
from orchestrator.state import GraphState

async def router_node(state: GraphState) -> GraphState:
    return state

def workers_to_run(state: GraphState) -> list[str]:
    """Returns the names of worker nodes that have ≥1 assigned task."""
    return ["gate"]         # Sprint 2 fills this in properly
```

```python
# backend/orchestrator/nodes/workers.py — Sprint 1 stubs
from orchestrator.state import GraphState

async def codex_worker_node(state: GraphState) -> GraphState:  return state
async def gemini_worker_node(state: GraphState) -> GraphState: return state
async def claude_worker_node(state: GraphState) -> GraphState: return state
```

```python
# backend/orchestrator/nodes/gate.py — Sprint 1 stub
from orchestrator.schemas import GateResult
from orchestrator.state import GraphState

async def gate_node(state: GraphState) -> GraphState:
    state["gate_pass"] = True
    state["gate_output"] = GateResult(passed=True, checks={}, errors=[], duration_ms=0)
    return state
```

```python
# backend/orchestrator/nodes/memory_writer.py — Sprint 1 stub
from orchestrator.state import GraphState

async def memory_writer_node(state: GraphState) -> GraphState:
    return state            # Sprint 3 implements
```

---

#### 1.5 Sprint 1 tests

**File:** `backend/tests/test_orchestrator.py`

```python
import pytest
from orchestrator.graph import GRAPH
from orchestrator.state import initial_state


def test_graph_structure():
    nodes = set(GRAPH.get_graph().nodes)
    expected = {
        "__start__", "rag_fetch", "planner", "router",
        "codex_worker", "gemini_worker", "claude_worker",
        "gate", "memory_writer", "__end__",
    }
    missing = expected - nodes
    assert not missing, f"Missing: {missing}"


@pytest.mark.asyncio
async def test_graph_runs_with_stubs():
    state = initial_state(run_id="t1", user_prompt="anything")
    result = await GRAPH.ainvoke(state)
    assert result["run_id"] == "t1"
    assert result["gate_pass"] is True              # stub gate sets True
```

**Sprint 1 checklist:**
- [ ] `schemas.py`, `state.py`, `graph.py`, all 6 node stubs created
- [ ] `pytest tests/test_orchestrator.py` green
- [ ] Mermaid render doesn't crash
- [ ] **Zero LLM calls** — stubs only

**Commit:** `feat(phase-1/sprint-1): foundation scaffold`

---

### Sprint 2 — CLI nodes & MCP servers (Week 2)

**Goal:** real planner via Claude CLI, real workers, real gate, basic MCP servers.

#### 2.1 CLI helper

**File:** `backend/orchestrator/nodes/_cli.py`

Centralise subprocess plumbing. Every node uses this — never call `subprocess.run` directly elsewhere.

```python
from __future__ import annotations
import asyncio
import shlex
import time
from dataclasses import dataclass


@dataclass
class CliResult:
    returncode: int
    stdout: str
    stderr: str
    duration_ms: int

    @property
    def ok(self) -> bool:
        return self.returncode == 0


async def run_cli(
    cmd: list[str],
    *,
    timeout_s: float,
    stdin: str | None = None,
    cwd: str | None = None,
) -> CliResult:
    """Run a CLI as an async subprocess.

    Why not subprocess.run? It's blocking; wrapping it in `async def` does not
    make it async — it just monopolises the event loop. asyncio.create_subprocess_exec
    is the real deal.
    """
    start = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if stdin else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
        try:
            out_b, err_b = await asyncio.wait_for(
                proc.communicate(stdin.encode() if stdin else None),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return CliResult(
                returncode=124,
                stdout="",
                stderr=f"TIMEOUT after {timeout_s}s: {shlex.join(cmd)}",
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        return CliResult(
            returncode=proc.returncode or 0,
            stdout=out_b.decode(errors="replace"),
            stderr=err_b.decode(errors="replace"),
            duration_ms=int((time.monotonic() - start) * 1000),
        )
    except FileNotFoundError as e:
        return CliResult(
            returncode=127,
            stdout="",
            stderr=f"CLI not found: {e}. Install required (see initial-setup.md §3).",
            duration_ms=int((time.monotonic() - start) * 1000),
        )


def estimate_tokens(text: str) -> int:
    """Rough but consistent: ~4 chars/token for English code+prose."""
    return max(1, len(text) // 4)
```

---

#### 2.2 Planner node (Claude CLI)

**File:** `backend/orchestrator/nodes/planner.py`

```python
from __future__ import annotations
import json
import re
import uuid
from datetime import datetime

from orchestrator.nodes._cli import run_cli
from orchestrator.schemas import TaskGraph
from orchestrator.state import GraphState


PLANNER_SYSTEM = """You are a senior development architect.
Decompose the user request into a TaskGraph.

Output ONLY valid JSON, no prose, no markdown fences. Schema:
{
  "task_id":     "<unique id, e.g. run_abc123>",
  "user_prompt": "<echo of the user request>",
  "tasks": [
    {
      "id":               "t1",
      "type":             "architect" | "implement" | "explore" | "validate",
      "title":            "<short>",
      "description":      "<imperative, single-sentence>",
      "dependencies":     ["<task ids>"],
      "tools_required":   ["filesystem","git","tests","vector_db"],
      "success_criteria": "<observable, testable>"
    }
  ],
  "rationale":        "<why this decomposition>",
  "estimated_tokens": <integer>
}
"""


def _extract_json(text: str) -> dict:
    """CLI output may have wrapper noise; try strict parse first, then a regex fallback."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise
        return json.loads(m.group(0))


async def planner_node(state: GraphState) -> GraphState:
    lessons = "\n\n".join(state["lessons"][:3]) or "(no relevant lessons)"
    user_msg = (
        f"User request: {state['user_prompt']}\n\n"
        f"Relevant lessons:\n{lessons}\n\n"
        f"Output ONLY the JSON TaskGraph."
    )

    # `claude -p` runs Claude Code non-interactively and prints the response.
    # `--append-system-prompt` is added to Claude Code's default system prompt.
    # `--output-format text` makes parsing predictable.
    res = await run_cli(
        [
            "claude",
            "-p", user_msg,
            "--append-system-prompt", PLANNER_SYSTEM,
            "--output-format", "text",
        ],
        timeout_s=120,
    )

    if not res.ok:
        state["errors"].append(f"planner: claude CLI failed (rc={res.returncode}): {res.stderr[:300]}")
        return state

    try:
        graph_dict = _extract_json(res.stdout)
        # Backfill ids/timestamps the model may have omitted.
        graph_dict.setdefault("task_id", f"run_{uuid.uuid4().hex[:8]}")
        graph_dict.setdefault("user_prompt", state["user_prompt"])
        graph_dict.setdefault("created_at", datetime.utcnow().isoformat())
        state["task_graph"] = TaskGraph.model_validate(graph_dict)
    except Exception as e:
        state["errors"].append(f"planner: JSON parse/validate failed: {e}")

    return state
```

**Test:** `pytest tests/test_nodes.py::test_planner_node -v -s` (mocks `run_cli`).

---

#### 2.3 Router node

**File:** `backend/orchestrator/nodes/router.py`

```python
from __future__ import annotations
from orchestrator.schemas import Task, TaskType
from orchestrator.state import GraphState


_TYPE_TO_WORKER: dict[TaskType, str] = {
    TaskType.ARCHITECT: "claude_worker",
    TaskType.IMPLEMENT: "codex_worker",
    TaskType.EXPLORE:   "gemini_worker",
    TaskType.VALIDATE:  "claude_worker",  # validate-type tasks ride with claude;
                                          # the deterministic gate is a separate node.
}


def route_task(task: Task) -> str:
    return _TYPE_TO_WORKER.get(task.type, "claude_worker")


async def router_node(state: GraphState) -> GraphState:
    tg = state.get("task_graph")
    if tg is None:
        state["errors"].append("router: no task_graph; planner must have failed")
        return state
    for task in tg.tasks:
        task.worker_assignment = route_task(task)
    return state


def workers_to_run(state: GraphState) -> list[str]:
    """Conditional-edge function for graph fan-out.
    Returns ONLY the worker node names that have ≥1 task. If none, return ["gate"]
    so the graph still terminates cleanly."""
    tg = state.get("task_graph")
    if tg is None or not tg.tasks:
        return ["gate"]
    workers = {t.worker_assignment for t in tg.tasks if t.worker_assignment}
    return sorted(workers) if workers else ["gate"]
```

**Test:** assert routing is a pure function of `task.type`; same input ⇒ same output across 100 runs.

---

#### 2.4 Worker nodes (CLI subprocesses)

**File:** `backend/orchestrator/nodes/workers.py`

```python
from __future__ import annotations

from orchestrator.nodes._cli import run_cli, estimate_tokens
from orchestrator.schemas import TaskResult, TaskStatus
from orchestrator.state import GraphState


async def _run_worker(
    state: GraphState,
    worker_name: str,
    cmd_for_task,
    timeout_s: float,
) -> None:
    """Shared loop over assigned tasks for a given worker."""
    tg = state.get("task_graph")
    if tg is None:
        return

    for task in tg.tasks:
        if task.worker_assignment != f"{worker_name}_worker":
            continue
        cmd = cmd_for_task(task)
        res = await run_cli(cmd, timeout_s=timeout_s)
        state["task_results"][task.id] = TaskResult(
            task_id=task.id,
            worker=worker_name,
            status=TaskStatus.SUCCESS if res.ok else TaskStatus.FAILED,
            output=res.stdout,
            errors=res.stderr or None,
            artifacts=[],                # populated by post-run git diff in Phase 2
            tokens_used=estimate_tokens(res.stdout),
            duration_ms=res.duration_ms,
        )


async def codex_worker_node(state: GraphState) -> GraphState:
    # `codex exec "<prompt>"` — single-shot non-interactive run.
    await _run_worker(
        state,
        worker_name="codex",
        cmd_for_task=lambda t: ["codex", "exec", t.description],
        timeout_s=600,
    )
    return state


async def gemini_worker_node(state: GraphState) -> GraphState:
    # `gemini -p "<prompt>"` — non-interactive prompt mode.
    await _run_worker(
        state,
        worker_name="gemini",
        cmd_for_task=lambda t: ["gemini", "-p", t.description],
        timeout_s=300,
    )
    return state


async def claude_worker_node(state: GraphState) -> GraphState:
    await _run_worker(
        state,
        worker_name="claude",
        cmd_for_task=lambda t: [
            "claude", "-p", t.description,
            "--append-system-prompt", "You are a senior architect / reviewer.",
        ],
        timeout_s=180,
    )
    return state
```

> **CLI flags subject to vendor change.** Pin CLI versions in `verify-cli-setup.sh` and re-test on upgrade.

---

#### 2.5 Gate node (deterministic validation)

**File:** `backend/orchestrator/nodes/gate.py`

```python
from __future__ import annotations
import time

from orchestrator.nodes._cli import run_cli
from orchestrator.schemas import GateResult
from orchestrator.state import GraphState


async def _check(name: str, cmd: list[str], errors: list[str], timeout_s: float) -> bool:
    res = await run_cli(cmd, timeout_s=timeout_s)
    if not res.ok:
        # Truncate stderr; surface the head — that's where the actual error usually lives.
        snippet = (res.stderr or res.stdout).strip().splitlines()[:5]
        errors.append(f"{name}: {' | '.join(snippet)}")
    return res.ok


async def gate_node(state: GraphState) -> GraphState:
    started = time.monotonic()
    checks: dict[str, bool] = {}
    errors: list[str] = []

    checks["eslint"] = await _check("eslint", ["npx", "--no-install", "eslint", "."], errors, 60)
    checks["tsc"]    = await _check("tsc",    ["npx", "--no-install", "tsc", "--noEmit"], errors, 120)
    checks["vitest"] = await _check("vitest", ["npx", "--no-install", "vitest", "run"], errors, 300)
    # pytest is optional — skip silently if no tests/ directory.
    import os
    if os.path.isdir("tests") or os.path.isdir("backend/tests"):
        checks["pytest"] = await _check("pytest", ["pytest", "-q"], errors, 300)

    state["gate_pass"] = all(checks.values()) if checks else False
    state["gate_output"] = GateResult(
        passed=state["gate_pass"],
        checks=checks,
        errors=errors,
        coverage=None,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    return state
```

---

#### 2.6 Basic MCP servers

**File:** `backend/mcp/servers/filesystem.py`

```python
from __future__ import annotations
from pathlib import Path
from pydantic import BaseModel


class FileReadRequest(BaseModel):
    path: str
    line_start: int | None = None  # 1-indexed inclusive
    line_end:   int | None = None  # 1-indexed inclusive


def read_file(req: FileReadRequest) -> str:
    p = Path(req.path)
    if not p.exists():
        raise FileNotFoundError(req.path)
    text = p.read_text(encoding="utf-8")
    if req.line_start is None and req.line_end is None:
        return text
    lines = text.splitlines()
    s = (req.line_start or 1) - 1
    e = req.line_end or len(lines)
    return "\n".join(lines[s:e])


def write_file(path: str, content: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def list_dir(path: str, depth: int = 1) -> list[str]:
    """Flat list of file paths up to `depth` levels deep."""
    base = Path(path)
    if not base.is_dir():
        raise NotADirectoryError(path)
    out: list[str] = []
    def _walk(d: Path, remaining: int) -> None:
        for child in sorted(d.iterdir()):
            if child.is_dir() and remaining > 0:
                _walk(child, remaining - 1)
            elif child.is_file():
                out.append(str(child))
    _walk(base, depth)
    return out
```

`git.py`, `tests.py` follow the same shape (subprocess wrappers returning structured JSON). `vector_db.py` is implemented in Sprint 3.

**Sprint 2 checklist:**
- [ ] Planner returns valid `TaskGraph` for sample prompts (3+ varied)
- [ ] Router is pure & deterministic (property test passes)
- [ ] All three worker nodes execute their CLIs and populate `task_results`
- [ ] Gate runs eslint/tsc/vitest/pytest, structured `GateResult` returned
- [ ] MCP filesystem/git/tests servers respond to handcrafted requests
- [ ] Integration test passes against **mocked** CLIs
- [ ] Smoke test against **real** CLIs on a sample TS+Py repo passes locally

**Commit:** `feat(phase-1/sprint-2): cli nodes + mcp servers`

---

### Sprint 3 — Memory layer & API bridge (Week 3)

**Goal:** real RAG, real memory writer, FastAPI endpoints, dashboard SSE.

#### 3.1 Local embedding service

**File:** `backend/memory/embedding.py`

```python
from __future__ import annotations
import asyncio
import os
from sentence_transformers import SentenceTransformer

_MODEL_NAME = os.environ.get("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
_DIM        = int(os.environ.get("EMBEDDING_DIMENSIONS", "384"))

# Lazy: don't load the model at import (slow start for unit tests that don't need it).
_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(_MODEL_NAME)
    return _model


async def embed_text(text: str) -> list[float]:
    """Encode in a thread so we don't block the event loop on CPU work."""
    def _encode() -> list[float]:
        vec = _get_model().encode(text, normalize_embeddings=True)
        out = vec.tolist()
        assert len(out) == _DIM, f"embedding dim {len(out)} != configured {_DIM}"
        return out
    return await asyncio.to_thread(_encode)
```

> **Why `normalize_embeddings=True`?** With normalized vectors, pgvector's cosine distance (`<=>`) and L2 distance (`<->`) become equivalent up to a constant — and dot product (`<#>`) becomes a direct cosine similarity. Saves a normalization step in SQL.

---

#### 3.2 Memory storage (asyncpg + pgvector)

**File:** `backend/memory/storage.py`

```python
from __future__ import annotations
import json
from typing import Any

import asyncpg
from pgvector.asyncpg import register_vector


class MemoryStore:
    def __init__(self, db_url: str) -> None:
        self.db_url = db_url
        self.pool: asyncpg.Pool | None = None

    async def init(self) -> None:
        self.pool = await asyncpg.create_pool(
            dsn=self.db_url,
            min_size=1,
            max_size=10,
            init=register_vector,   # teaches asyncpg about the vector type
        )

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
        """Cosine similarity = 1 - cosine_distance. With normalized vectors,
        distance is in [0, 2]; similarity in [-1, 1]."""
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
```

The schema (`UNIQUE` on `title`, `gen_random_uuid()` for `id`, `pgvector` extension) lives in the Alembic migration; see `prd.md` §3.1.C for the canonical DDL.

---

#### 3.3 RAG-fetch node

**File:** `backend/orchestrator/nodes/rag_fetch.py`

```python
from __future__ import annotations
import os

from memory.embedding import embed_text
from memory.storage import MemoryStore
from orchestrator.state import GraphState


async def rag_fetch_node(state: GraphState) -> GraphState:
    store = MemoryStore(os.environ["DATABASE_URL"])
    await store.init()

    try:
        emb = await embed_text(state["user_prompt"])
        rows = await store.search(emb, top_k=5, threshold=0.7)
    except Exception as e:
        state["errors"].append(f"rag_fetch: {e}")
        rows = []

    state["lessons"] = [
        f"### {r['title']}\n{r['content']}" for r in rows
    ]
    return state
```

---

#### 3.4 Memory-writer node

**File:** `backend/orchestrator/nodes/memory_writer.py`

```python
from __future__ import annotations
import os

from memory.embedding import embed_text
from memory.storage import MemoryStore
from orchestrator.schemas import LessonFile
from orchestrator.state import GraphState


async def memory_writer_node(state: GraphState) -> GraphState:
    if not state["gate_pass"]:
        return state

    tg = state["task_graph"]
    body = "\n\n".join(
        f"### Task {tid}\n{r.output}" for tid, r in state["task_results"].items()
    )

    lesson = LessonFile(
        title=f"{state['user_prompt'][:60]} ({state['run_id']})",
        category="lesson",
        content=body,
        tags=["auto"],
        metadata={
            "run_id": state["run_id"],
            "task_count": len(tg.tasks) if tg else 0,
            "workers": sorted({r.worker for r in state["task_results"].values()}),
        },
    )

    store = MemoryStore(os.environ["DATABASE_URL"])
    await store.init()
    emb = await embed_text(lesson.content)
    await store.upsert(
        title=lesson.title,
        category=lesson.category,
        content=lesson.content,
        embedding=emb,
        metadata=lesson.metadata,
    )

    state["memory_entry"] = lesson
    return state
```

---

#### 3.5 FastAPI routes

**File:** `backend/api/routes/pipeline.py`

```python
from __future__ import annotations
import asyncio
import json
import os
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from orchestrator.graph import GRAPH
from orchestrator.state import initial_state


router = APIRouter()

# In-process run registry. Phase 2 swaps to Redis.
_runs: dict[str, dict] = {}
_run_queues: dict[str, asyncio.Queue] = {}


class RunRequest(BaseModel):
    prompt: str
    context_files: list[str] = []


class RunResponse(BaseModel):
    run_id: str
    status: str
    created_at: datetime


def _check_api_key(x_api_key: str | None) -> None:
    expected = os.environ.get("API_KEY")
    if not expected or x_api_key != expected:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid api key")


@router.post("/run", response_model=RunResponse)
async def start_run(req: RunRequest, x_api_key: str | None = Header(default=None)):
    _check_api_key(x_api_key)
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    queue: asyncio.Queue = asyncio.Queue()
    _run_queues[run_id] = queue
    _runs[run_id] = {"status": "queued", "created_at": datetime.now(timezone.utc)}

    async def _execute() -> None:
        state = initial_state(run_id=run_id, user_prompt=req.prompt)
        try:
            # LangGraph supports streaming step events.
            async for event in GRAPH.astream(state, stream_mode="updates"):
                await queue.put({"type": "node", "data": event})
            _runs[run_id]["status"] = "complete"
            await queue.put({"type": "done", "data": {}})
        except Exception as e:
            _runs[run_id]["status"] = "error"
            await queue.put({"type": "error", "data": {"message": str(e)}})

    asyncio.create_task(_execute())
    return RunResponse(run_id=run_id, status="queued", created_at=_runs[run_id]["created_at"])


@router.get("/runs/{run_id}/stream")
async def stream_run(run_id: str, x_api_key: str | None = Header(default=None)):
    _check_api_key(x_api_key)
    if run_id not in _run_queues:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown run_id")

    queue = _run_queues[run_id]

    async def gen():
        while True:
            event = await queue.get()
            yield f"data: {json.dumps(event, default=str)}\n\n"
            if event["type"] in ("done", "error"):
                break

    return StreamingResponse(gen(), media_type="text/event-stream")
```

---

#### 3.6 Dashboard pipeline view

**File:** `frontend/components/PipelineFlow.tsx`

```tsx
"use client";
import { useEffect, useState } from "react";

type Event = { type: "node" | "done" | "error"; data: unknown };

export function PipelineFlow({ runId }: { runId: string }) {
  const [events, setEvents] = useState<Event[]>([]);
  const [done, setDone] = useState(false);

  useEffect(() => {
    const url = `${process.env.NEXT_PUBLIC_API_URL}/runs/${runId}/stream`;
    const es = new EventSource(url, { withCredentials: false });

    es.onmessage = (m) => {
      const evt = JSON.parse(m.data) as Event;
      setEvents((prev) => [...prev, evt]);
      if (evt.type === "done" || evt.type === "error") {
        setDone(true);
        es.close();
      }
    };
    es.onerror = () => {
      setDone(true);
      es.close();
    };

    return () => es.close();
  }, [runId]);

  return (
    <div className="space-y-2 font-mono text-sm">
      {events.map((evt, i) => (
        <div key={i} className="rounded border px-3 py-2">
          <span className="font-semibold">{evt.type}</span>
          <pre className="mt-1 overflow-x-auto whitespace-pre-wrap">
            {JSON.stringify(evt.data, null, 2)}
          </pre>
        </div>
      ))}
      {done && <div className="text-xs opacity-60">stream closed</div>}
    </div>
  );
}
```

> **EventSource caveat:** browsers don't let you set custom headers on `EventSource`, so the `X-API-Key` flow needs either (a) a Next.js proxy route that injects the header server-side, or (b) a token in the URL query for dev only. Document the proxy approach in `frontend/app/api/stream/[id]/route.ts`.

---

**Sprint 3 checklist:**
- [ ] Alembic migration applied; `\d memory` shows `vector(384)` column + cosine index
- [ ] `memory.embedding.embed_text` returns 384-dim vector, deterministic for same input
- [ ] `MemoryStore.upsert` then `.search` round-trip recovers the inserted record
- [ ] `rag_fetch` populates `state["lessons"]` with hits above threshold
- [ ] `memory_writer` skips when `gate_pass=False`
- [ ] `POST /run` returns 200 with `run_id`; `GET /runs/{id}/stream` emits SSE events
- [ ] Dashboard pipeline view renders SSE events live
- [ ] Integration test: prompt → planned → routed → workers (mocked) → gate → memory persisted

**Commit:** `feat(phase-1/sprint-3): memory layer + api + sse`

---

### Sprint 4 — End-to-end & hardening (Week 4)

**Goal:** real E2E run, error paths, observability, docs.

#### 4.1 End-to-end test

**File:** `backend/tests/test_e2e.py`

```python
import pytest
from orchestrator.graph import GRAPH
from orchestrator.state import initial_state


@pytest.mark.integration
async def test_e2e_full_pipeline_real_clis(tmp_path):
    """Hits real Claude/Codex/Gemini CLIs and a real Postgres.
    Requires CLIs logged in and `make dev-up`."""
    state = initial_state(
        run_id="e2e_001",
        user_prompt="Add a defensive null check to DroneCard.tsx",
    )
    result = await GRAPH.ainvoke(state)

    # Real assertions — no `or len(errors) > 0` escape hatches.
    assert result["task_graph"] is not None, f"planner failed: {result['errors']}"
    assert result["task_graph"].tasks, "planner produced empty task list"
    assert result["task_results"], "no workers ran"

    # Either gate passed AND we wrote a memory entry, or gate failed AND we did NOT.
    if result["gate_pass"]:
        assert result["memory_entry"] is not None
    else:
        assert result["memory_entry"] is None
```

The `or` tautology in the original spec (`gate_pass == True or len(errors) > 0`) is replaced with a real two-branch invariant. Always test what the code is *supposed* to do, not what it might happen to produce.

#### 4.2 Error scenarios — explicit handling

| Scenario                          | Behaviour                                                                      |
| --------------------------------- | ------------------------------------------------------------------------------ |
| CLI not installed                 | `_cli.run_cli` returns rc=127 with "CLI not found"; node logs and continues    |
| CLI subprocess hangs              | `asyncio.wait_for` kills it after `timeout_s`; rc=124                          |
| Planner returns malformed JSON    | Regex fallback; if still bad → soft-error, `task_graph=None`, graph short-circuits |
| Worker stderr non-empty but rc=0  | Treat as SUCCESS (warnings); attach stderr to `errors` field                   |
| Gate flake (timing-dependent)     | (Phase 1) report failure; (Phase 2) re-run once before reporting               |
| Embedding model not downloaded    | `_get_model()` downloads on first call; orchestrator startup pre-warms it     |

#### 4.3 Observability

- structlog JSON logs for every node enter/exit with `run_id` correlation
- `langgraph` checkpointing enabled to disk for crash recovery
- LangSmith traces (when `LANGCHAIN_TRACING_V2=true`)
- `/agents/status` reports last-seen exit code per CLI for quick diagnosis

#### 4.4 Documentation

- [ ] Architecture diagram (Mermaid) embedded in README
- [ ] Per-node guide: input contract, output contract, failure modes
- [ ] MCP server contracts (auto-generated from FastAPI's OpenAPI)
- [ ] `make dev-up`, `make test`, `make e2e` Makefile targets

**Sprint 4 deliverables:**
- [ ] All tests pass: unit + integration + E2E (with CLIs)
- [ ] ≥ 85% coverage on `orchestrator/` and `mcp/`
- [ ] Error paths exercised in tests
- [ ] README has working `git clone → make dev-up → make e2e` flow

**Commit:** `feat(phase-1): mvp complete`

---

## Key milestones

| Milestone               | Week | Done when                                                |
| ----------------------- | ---- | -------------------------------------------------------- |
| **Foundation**          | 1    | Graph compiles; stub run completes; tests green          |
| **CLI integration**     | 2    | Planner returns valid TaskGraph; workers execute CLIs    |
| **Persistence + API**   | 3    | RAG works; SSE streams; dashboard renders events         |
| **MVP complete**        | 4    | One E2E run with real CLIs lands a lesson in pgvector    |

---

## What "done" looks like

- ✅ User sends a prompt via dashboard or API
- ✅ Orchestrator fetches relevant lessons from pgvector (RAG)
- ✅ Claude CLI returns a structured TaskGraph
- ✅ Router assigns each task deterministically
- ✅ Workers execute via Codex / Gemini / Claude CLI subprocesses
- ✅ Gate runs eslint / tsc / vitest / pytest
- ✅ On pass, lesson is embedded locally and stored in pgvector
- ✅ Dashboard shows progress live via SSE
- ✅ No human intervention from prompt to stored lesson

---

## Testing strategy

| Tier            | Share | What it covers                                          |
| --------------- | ----- | ------------------------------------------------------- |
| Unit            | ~50%  | Schemas, router determinism, CLI helper, MCP utilities  |
| Integration     | ~30%  | Planner→Router→Workers (mocked CLIs), MemoryStore CRUD  |
| End-to-end      | ~20%  | Real CLIs + real Postgres on a sample repo              |
| Manual smoke    | —     | Dashboard, SSE, `/run`, `/memory/search`                |

Mark E2E with `pytest -m integration` so CI can opt in/out.

---

## Common pitfalls

| Pitfall                                       | Mitigation                                                   |
| --------------------------------------------- | ------------------------------------------------------------ |
| Planner emits invalid JSON                    | Strict parse → regex extract → soft-fail with logged stderr  |
| Workers hang                                  | Mandatory `timeout_s`; `asyncio.wait_for` kills the subprocess |
| Gate flakiness                                | Re-run once on FAIL (Phase 2); deterministic test seeds      |
| Embedding dimension mismatch                  | Single source: `EMBEDDING_DIMENSIONS` env + assert in encoder + DDL must agree |
| pgvector type errors from asyncpg             | Register `pgvector.asyncpg.register_vector` as pool init     |
| `EventSource` can't send `X-API-Key`          | Proxy through Next.js route handler that injects the header  |
| CLI not on `PATH` of uvicorn process          | Document; add `which claude codex gemini` to `/agents/status` |

---

## Next: Phase 2 priorities

Once Phase 1 is stable:

1. **Reviewer node** — Claude reviews gate failures, returns structured feedback, bounded retry
2. **VSCode plugin** — trigger runs from selection, inline diff preview
3. **Multi-user** — auth, project workspaces, per-user memory namespacing
4. **Real queue** — Redis + multiple worker processes; exit single-process world
5. **Custom MCP servers** — user-defined tools (linters, deploy hooks, etc.)
6. **Real-time CLI streaming** — stream worker stdout live to dashboard instead of buffering

---

## References

- LangGraph: <https://langchain-ai.github.io/langgraph/>
- pgvector: <https://github.com/pgvector/pgvector>
- pgvector for asyncpg: <https://github.com/pgvector/pgvector-python>
- sentence-transformers: <https://www.sbert.net/>
- Claude Code: <https://docs.claude.com/en/docs/claude-code>
- Codex CLI: <https://github.com/openai/codex>
- Gemini CLI: <https://github.com/google-gemini/gemini-cli>
