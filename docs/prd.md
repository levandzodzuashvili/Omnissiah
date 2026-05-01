# Omnissiah — AI Development Orchestrator

## Technical PRD v1.1

**Status:** Pre-Alpha (Phase 1 Planning)
**Last Updated:** 2026-04-29
**Author:** Development Team

---

## 1. Executive Summary

**Omnissiah** is a multi-agent AI development orchestrator that unifies **Claude Code**, **OpenAI Codex CLI**, and **Google Gemini CLI** into a single, memory-aware system. It decomposes user requests into task graphs, routes to the optimal worker CLI, validates output deterministically, and learns from failures via vectorized memory.

**Architectural commitment:** Omnissiah talks to LLMs **only via their official CLIs** (subprocess calls), never via direct API SDKs. This eliminates per-key billing surprises, leverages the auth state the developer already has, and makes runs reproducible by replay-from-shell.

**Core value proposition:**

- **Multiplexed agents** — leverage each CLI's strengths (Claude: architecture/review, Codex: implementation, Gemini: exploration/second-read)
- **Deterministic gates** — block broken code from being committed
- **Persistent memory** — learn from caught errors, reduce repeat-debugging
- **IDE integration** (Phase 2) — VSCode/Cursor → orchestrator feedback loop

**Target users:** Solo developers and small teams building production features in TypeScript/Python codebases.

**MVP scope (Phase 1):** Single feature request → task graph → CLI workers → deterministic gate → persisted lesson, with progress streamed to a Next.js dashboard.

---

## 2. Problem Statement

### Pain points in the current AI-assisted workflow

1. **Model lock-in:** one CLI per session. Can't combine Claude's planning + Codex's speed + Gemini's exploration in one feature.
2. **No safety gate:** AI output lands in the editor without validation. Tests fail silently after the fact.
3. **Amnesia:** the same mistake gets re-made across sessions. No persistent learning.
4. **Tool fragmentation:** three terminals, three quotas, no integrated view of what's running.
5. **Quota opacity:** no per-CLI usage tracking, leading to surprise rate-limits.

### Omnissiah's solution

```
User Prompt
    ↓ (RAG: fetch relevant lessons from pgvector)
    ↓
Claude Planner CLI (outputs JSON TaskGraph)
    ↓
LangGraph Router (pure-Python, deterministic task→worker assignment)
    ↓
Workers (run sequentially or in parallel as the graph allows)
    ├─ Codex CLI:    implementation
    ├─ Gemini CLI:   exploration / second-read
    └─ Claude CLI:   architecture / review
    ↓
Deterministic Gate (eslint / tsc / vitest / pytest, all via subprocess)
    ├─ PASS → Memory Writer → persist lesson
    └─ FAIL → log + (Phase 2) reroute to reviewer
    ↓
Shared Memory (pgvector + /memory/lessons/*.md + Obsidian sync, optional)
```

---

## 3. Architecture & Design

### 3.1 System components

#### A. Orchestrator (LangGraph, Python)

**Responsibility:** workflow engine, state management, node execution.

- **Nodes:**
  - `rag_fetch` → pgvector similarity search over past lessons
  - `planner` → Claude Code CLI subprocess, returns a `TaskGraph` JSON
  - `router` → pure Python (no LLM); deterministic `task.type → worker` mapping
  - `codex_worker`, `gemini_worker`, `claude_worker` → CLI subprocess wrappers
  - `gate` → deterministic validation (eslint, tsc, vitest, pytest as subprocesses)
  - `reviewer` → Claude CLI on test failure (Phase 2; bounded retry loop)
  - `memory_writer` → extract lesson, embed, persist to pgvector + filesystem

- **State:**
  ```python
  class GraphState(TypedDict):
      run_id: str
      user_prompt: str
      lessons: list[str]                       # RAG results
      task_graph: TaskGraph | None             # planner output
      task_results: dict[str, TaskResult]      # keyed by task.id
      gate_pass: bool
      gate_output: GateResult | None
      memory_entry: LessonFile | None
      errors: list[str]                        # accumulated soft errors
  ```

#### B. MCP servers (shared tooling)

**Responsibility:** deterministic operations exposed to all workers.

1. **filesystem** — `read_file(path, lines_range?)`, `write_file(path, content)`, `list_dir(path, depth)`. Rate-limit 100 req/min per worker.
2. **git** — `status()`, `diff(file?, staged_only?)`, `commit(message, amend?)`, `create_branch(name)`.
3. **tests** — `run_eslint()`, `run_tsc()`, `run_vitest(pattern?)`, `run_pytest(path?)`. Returns structured JSON `{pass, errors, coverage}`.
4. **vector_db** — `search(query, top_k=5, threshold=0.7)`, `upsert_lesson(...)`, `list_categories()`.
5. **obsidian** *(optional, deferrable)* — `sync_lesson(path, vault_dir)`, `tag_entry(path, tags)`.

#### C. Memory layer (PostgreSQL + pgvector)

**Responsibility:** persistent, searchable knowledge base.

```
/memory/
├── lessons/          ← one .md per caught error
├── patterns/         ← working code snippets
├── regressions/      ← test files that lock in fixes
└── (pgvector index lives in Postgres, not on disk)
```

**Schema:**

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE memory (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  category    TEXT NOT NULL CHECK (category IN ('lesson','pattern','regression')),
  title       TEXT NOT NULL UNIQUE,
  content     TEXT NOT NULL,
  embedding   vector(384),                        -- all-MiniLM-L6-v2 dim
  metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
  hit_count   INT  NOT NULL DEFAULT 0,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX memory_embedding_idx
  ON memory USING ivfflat (embedding vector_cosine_ops)
  WITH (lists = 100);

CREATE INDEX memory_category_idx ON memory (category);
```

> **Embedding dimension is 384** because we use `all-MiniLM-L6-v2` (sentence-transformers, runs locally — no API key). If switching to a different embedding model later, this column requires a migration.

#### D. FastAPI bridge (Python)

**Responsibility:** HTTP/SSE surface between dashboard, IDE plugin (Phase 2), and orchestrator.

```
POST   /run                 → enqueue a run, returns {run_id, status}
GET    /runs/{id}/stream    → Server-Sent Events: node start/end, task state, gate result
GET    /agents/status       → CLI availability, recent quota usage estimates
GET    /memory/search?q=…   → semantic search over stored lessons
GET    /health              → liveness/readiness
```

#### E. Dashboard (Next.js 15 + TypeScript)

**Responsibility:** monitor and trigger the orchestrator.

- **Command page:** prompt input, run trigger
- **Pipeline view:** DAG visualization of an active run
- **Agents page:** per-CLI availability + estimated token usage
- **Memory browser:** vector grid with lesson previews, filter by category/tag
- **History:** past runs, error logs, links to LangSmith traces (when enabled)

#### F. IDE integration (VSCode/Cursor) — Phase 2

- Keybind `Ctrl+K Ctrl+O` (or `Cmd+K Cmd+O`) → open Omnissiah panel
- Selection-as-context: auto-include selected code/test file
- Inline diff preview on completion, one-click apply
- Status bar: running agent + estimated tokens

### 3.2 Data flow

```
┌─────────────────────────────────────────┐
│         User (Dashboard / IDE)          │
└─────────────────────────────────────────┘
              ↓ prompt
┌─────────────────────────────────────────┐
│   FastAPI gateway (static API key MVP)  │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│   In-process queue (Phase 1)            │
│   Redis-backed (Phase 2 multi-worker)   │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│   LangGraph orchestrator (Python)       │
│   1. RAG fetch     (pgvector)           │
│   2. Planner       (claude CLI)         │
│   3. Router        (deterministic)      │
│   4. Workers       (codex/gemini/claude │
│                     CLIs via subprocess)│
│   5. Gate          (eslint/tsc/vitest/  │
│                     pytest)             │
│   6. Memory writer (sentence-trf+pgv)   │
└─────────────────────────────────────────┘
     ↓ SSE stream of node events
┌─────────────────────────────────────────┐
│   Dashboard / IDE plugin                │
└─────────────────────────────────────────┘
```

---

## 4. Phase 1: Core orchestrator + MVP

### 4.1 Scope

**Goal:** prove end-to-end flow works with a deterministic gate.

**In scope:**

- LangGraph with planner, router, three CLI workers, gate, memory writer
- MCP servers: filesystem, git, tests, vector_db
- PostgreSQL + pgvector memory layer
- FastAPI bridge with SSE streaming
- Next.js dashboard with command input + pipeline view
- One end-to-end test on a sample feature
- Obsidian sync (optional; can defer to Phase 2)

**Out of scope (Phase 2+):**

- VSCode/Cursor plugin
- Reviewer node with bounded retry
- Multi-user auth, workspaces, RBAC
- Distributed worker pool
- Real-time token streaming from CLIs (Phase 1 buffers full output)

### 4.2 Success criteria

| Metric                       | Target                          | Validation                                    |
| ---------------------------- | ------------------------------- | --------------------------------------------- |
| **E2E run time**             | < 5 min for a small feature     | Single feature: prompt → tested code          |
| **Gate accuracy**            | 0 false-positives on valid code | Manual sample of 20 runs                      |
| **Memory recall**            | ≥ 1 of top-3 lessons relevant   | Manual inspection on 10 sample errors         |
| **Dashboard latency**        | < 500 ms node-event to render   | SSE timing test                               |
| **Reproducibility**          | Identical task graph on rerun   | Same prompt twice → same task ids/types       |

### 4.3 Deliverables

1. **Orchestrator module** — `graph.py`, `state.py`, `schemas.py`, `nodes/` (7 files)
2. **MCP servers** — `mcp/servers/{filesystem,git,tests,vector_db}.py`
3. **Memory layer** — Alembic migrations, pgvector index, 10 starter lessons
4. **FastAPI bridge** — `/run`, `/runs/{id}/stream`, `/health`, `/memory/search`
5. **Dashboard MVP** — command page + pipeline view + token meter
6. **Documentation** — architecture diagram, node guide, MCP contracts, deployment checklist

---

## 5. Technology stack

| Layer             | Tech                                       | Rationale                                       |
| ----------------- | ------------------------------------------ | ----------------------------------------------- |
| **Orchestration** | LangGraph (Python 3.11+)                   | Explicit DAG, async-first, checkpointing        |
| **LLM access**    | Claude Code CLI, Codex CLI, Gemini CLI     | Reuses dev's existing auth; no API keys to manage |
| **Embeddings**    | `sentence-transformers` (all-MiniLM-L6-v2) | Local, 384-dim, no API call, deterministic       |
| **MCP servers**   | FastAPI handlers exposed over HTTP         | Type-safe, async, introspectable via OpenAPI    |
| **Persistence**   | PostgreSQL 15 + pgvector                   | ACID + vector search in one store               |
| **Job queue**     | In-process asyncio (MVP) → Redis (Phase 2) | Start simple, scale when needed                 |
| **Dashboard**     | Next.js 15 (App Router) + TypeScript       | First-class SSE, server components              |
| **IDE plugin**    | VS Code Extension API (Phase 2)            | —                                               |
| **Deployment**    | Docker Compose (MVP) → K8s (later)         | Reproducible local stack                        |
| **Observability** | structlog + LangSmith (optional)           | Trace runs end-to-end                           |

---

## 6. Critical design decisions

### 6.1 Why LangGraph?

- Explicit DAG control instead of agentic loops
- Async-first
- Streaming and state checkpoints out of the box
- LangSmith integration (free for solo dev)
- Minimal "magic" — the graph is the program

### 6.2 Why three CLIs (and why CLI, not API)?

- **Claude Code:** strong at planning, multi-step reasoning, code review
- **Codex:** fast, focused implementation; tight scope per task
- **Gemini:** large context window, exploration, second-opinion reviews

CLI access (vs SDK) buys us:

- ✅ No API key plumbing — devs are already logged in
- ✅ One quota model per CLI; no double-billing surprise
- ✅ Reproducible: every node action is a shell command we can replay
- ✅ Works offline once CLIs are configured

The trade-off — slower latency, no streaming, rough token estimates — is acceptable for Phase 1.

### 6.3 Router is deterministic, not an LLM

```python
def route_task(task: Task) -> str:
    return {
        TaskType.ARCHITECT: "claude_worker",
        TaskType.IMPLEMENT: "codex_worker",
        TaskType.EXPLORE:   "gemini_worker",
        TaskType.VALIDATE:  "claude_worker",   # validates via gate; this name routes the task back
    }[task.type]
```

Routing is testable, debuggable, and free. Letting an LLM route would add latency and non-determinism to a step that has only four cases.

### 6.4 Why deterministic gate before memory writer?

Run lint/tsc/vitest/pytest **before** persisting the lesson. This prevents corrupted patterns from spreading. Test failures (in Phase 2) trigger the reviewer node with a bounded retry budget.

### 6.5 Why pgvector (not a vector-only DB)?

- Full ACID — lessons don't disappear
- SQL-native joins on metadata (tags, dates, run ids)
- One database to back up, monitor, and migrate

---

## 7. API contracts

### 7.1 Planner output (`TaskGraph`)

```python
class TaskType(str, Enum):
    ARCHITECT = "architect"
    IMPLEMENT = "implement"
    EXPLORE   = "explore"
    VALIDATE  = "validate"

class Task(BaseModel):
    id: str                              # "t1", "t2", ...
    type: TaskType
    title: str
    description: str
    dependencies: list[str] = []         # other task ids that must finish first
    tools_required: list[str] = []       # MCP tool names
    success_criteria: str
    worker_assignment: str | None = None # filled by router

class TaskGraph(BaseModel):
    task_id: str                         # unique run id
    user_prompt: str
    tasks: list[Task]
    rationale: str                       # why this decomposition
    estimated_tokens: int
    created_at: datetime
```

### 7.2 Worker output (`TaskResult`)

```python
class TaskStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED  = "FAILED"
    BLOCKED = "BLOCKED"

class TaskResult(BaseModel):
    task_id: str
    worker: str                          # "claude" | "codex" | "gemini"
    status: TaskStatus
    output: str                          # CLI stdout
    artifacts: list[str] = []            # files modified (from git diff)
    errors: str | None = None            # CLI stderr if non-empty
    tokens_used: int                     # estimated: chars // 4
    duration_ms: int
```

### 7.3 Gate output (`GateResult`)

```python
class GateResult(BaseModel):
    passed: bool                         # NB: avoids the Python keyword `pass`
    checks: dict[str, bool]              # {"eslint": True, "tsc": True, ...}
    errors: list[str] = []
    coverage: dict[str, float] | None = None  # line %, branch %
    duration_ms: int
```

### 7.4 Lesson file (`LessonFile`)

```python
class LessonFile(BaseModel):
    title: str                           # short, unique
    category: Literal["lesson", "pattern", "regression"]
    content: str                         # the lesson body, markdown
    tags: list[str] = []
    error_context: str | None = None     # original failing diff/log, redacted
    metadata: dict = {}                  # run_id, models_involved, etc.
```

---

## 8. Risks & mitigations

| Risk                                   | Impact                                  | Mitigation                                                       |
| -------------------------------------- | --------------------------------------- | ---------------------------------------------------------------- |
| **CLI quota exhaustion**               | Pipeline stalls mid-run                 | Per-CLI usage estimate; pre-flight check; surface in dashboard   |
| **CLI flag drift** (vendor changes)    | Subprocess calls fail                   | Pin CLI versions in `verify-cli-setup`; integration smoke test  |
| **Test suite flakiness**               | Gate non-deterministic                  | Run gate twice on FAIL; require deterministic seeds              |
| **Embedding staleness**                | RAG returns irrelevant lessons          | Track `hit_count`; manual review of dead entries; weekly refresh |
| **Planner emits invalid JSON**         | Pipeline halts at planner               | Strict Pydantic validation + one regex-extract retry             |
| **Prompt injection via user input**    | Worker leaks data or breaks scope       | Treat `user_prompt` as untrusted; pass via flag, not interpolation |
| **Subprocess hangs**                   | Pipeline stuck                          | Mandatory `timeout=` on every `subprocess.run`                   |
| **Multi-tenancy data leak** (future)   | Cross-user lesson contamination         | Namespace embeddings + filesystem by user_id from day one of P2  |

---

## 9. Roadmap

### Phase 2 (Q3 2026)

- VSCode/Cursor plugin
- Reviewer node with bounded retry on gate failure
- Multi-user auth + project workspaces
- Slack/Discord webhook for run completion
- Real Redis-backed queue, multiple worker processes

### Phase 3 (Q4 2026)

- Distributed worker pool (K8s)
- Custom user-defined MCP servers
- A/B testing on planner prompt templates
- Cost analytics (CLI quota burn-rate per project)

### Phase 4+ (2027)

- Cross-project knowledge transfer (federated lessons)
- Autonomous code review (no human approval on low-risk diffs)
- Self-tuning router based on historical task→worker success rates

---

## 10. Long-term success metrics

- **Feature velocity:** ≥ 2× faster from idea → merged code (vs solo developer baseline)
- **Defect rate:** ≥ 30% reduction in production bugs traceable to AI-generated code
- **Lesson reuse:** ≥ 40% of runs hit at least one stored lesson via RAG
- **Operator effort:** "I describe the feature; Omnissiah handles plan + impl + tests"
- **CLI quota efficiency:** track tokens-per-feature trend; aim for downward slope as memory grows
