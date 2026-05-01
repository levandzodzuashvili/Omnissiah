"""FastAPI app entry point.

Phase 1 minimal: /health works, /agents/status reports CLI availability.
The /run + /runs/{id}/stream routes are wired during phase-1 sprint 3.
"""
from __future__ import annotations
import shutil

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel


app = FastAPI(
    title="Omnissiah Orchestrator",
    version="0.1.0",
    description="Multi-agent AI development orchestrator (CLI-driven).",
)

# Permissive CORS for local dev. Tighten before exposing past localhost.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class Health(BaseModel):
    status: str
    version: str


@app.get("/health", response_model=Health)
async def health() -> Health:
    return Health(status="ok", version=app.version)


class CliStatus(BaseModel):
    binary: str
    available: bool


class AgentsStatus(BaseModel):
    claude: CliStatus
    codex: CliStatus
    gemini: CliStatus


@app.get("/agents/status", response_model=AgentsStatus)
async def agents_status() -> AgentsStatus:
    """Reports whether each LLM CLI is on PATH for the orchestrator process.

    Auth state isn't checked here — we'd have to actually invoke the CLI to know.
    PATH presence is necessary but not sufficient.
    """
    return AgentsStatus(
        claude=CliStatus(binary="claude", available=shutil.which("claude") is not None),
        codex=CliStatus(binary="codex",   available=shutil.which("codex")  is not None),
        gemini=CliStatus(binary="gemini", available=shutil.which("gemini") is not None),
    )
