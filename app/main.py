from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import settings
from app.db_sandbox import execute_readonly_query
from app.entity_grounder import EntityGrounder
from app.pipeline import run_text_to_sql_pipeline
from app.schema_catalog import SchemaCatalog, load_schema_catalog
from app.trace_store import trace_store

STATIC_DIR = settings.base_dir / "static"

_catalog: SchemaCatalog | None = None
_grounder: EntityGrounder | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _catalog, _grounder
    _catalog = load_schema_catalog(settings.db_path)
    _grounder = EntityGrounder(settings.db_path)
    yield


app = FastAPI(
    title="Football AI-Native Text-to-SQL",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=2000)


class AskRequest(BaseModel):
    question: str = Field(..., max_length=1500)
    history: list[ChatMessage] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    rating: Literal["up", "down"]
    note: str | None = Field(default=None, max_length=500)


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health():
    counts_res = execute_readonly_query(
        settings.db_path,
        """
        SELECT
          (SELECT COUNT(*) FROM team) AS teams,
          (SELECT COUNT(*) FROM match) AS total_matches,
          (SELECT COUNT(*) FROM match WHERE status = 'finished') AS finished_matches,
          (SELECT COUNT(*) FROM player) AS players
        """,
        max_rows=1,
        timeout_sec=settings.query_timeout_sec,
    )
    row = counts_res.rows[0] if counts_res.ok and counts_res.rows else [0, 0, 0, 0]
    return {
        "status": "ok",
        "db_mode": "read-only (file:?mode=ro + authorizer)",
        "llm_configured": bool(settings.llm_api_key),
        "llm_model": settings.llm_model,
        "allowed_capabilities": list(settings.allowed_capabilities),
        "stats": {
            "teams": row[0],
            "total_matches": row[1],
            "finished_matches": row[2],
            "players": row[3],
        },
        "trace_stats": trace_store.stats(),
    }


@app.get("/api/schema")
def get_schema():
    if _catalog is None:
        raise HTTPException(status_code=503, detail="Schema catalog not loaded yet.")
    return {
        "relations": [
            {
                "name": _catalog.relation_original_names[k],
                "type": _catalog.table_types[k],
                "columns": _catalog.tables[k],
            }
            for k in _catalog.tables
        ]
    }


@app.post("/api/ask")
def ask_question(payload: AskRequest):
    if _catalog is None or _grounder is None:
        raise HTTPException(status_code=503, detail="System is initializing.")
    try:
        hist = [{"role": m.role, "content": m.content} for m in payload.history]
        result = run_text_to_sql_pipeline(
            question=payload.question,
            history=hist,
            catalog=_catalog,
            grounder=_grounder,
        )
        return result
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Pipeline error: {exc}") from exc


@app.get("/api/traces")
def list_traces(limit: int = 30):
    return {
        "stats": trace_store.stats(),
        "traces": trace_store.list_recent(limit=min(max(limit, 1), 100)),
    }


@app.post("/api/traces/{trace_id}/feedback")
def submit_feedback(trace_id: str, payload: FeedbackRequest):
    ok = trace_store.set_feedback(trace_id, rating=payload.rating, note=payload.note)
    if not ok:
        raise HTTPException(status_code=404, detail="Trace ID not found.")
    return {"ok": True, "trace_id": trace_id, "rating": payload.rating}