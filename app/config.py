from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    base_dir: Path = BASE_DIR
    db_path: Path = Path(os.getenv("FOOTBALL_DB_PATH", str(BASE_DIR / "football.db"))).resolve()
    semantic_model_path: Path = Path(
        os.getenv("SEMANTIC_MODEL_PATH", str(BASE_DIR / "semantic_model.md"))
    ).resolve()
    prompts_dir: Path = BASE_DIR / "prompts"
    eval_questions_path: Path = Path(
        os.getenv("EVAL_QUESTIONS_PATH", str(BASE_DIR / "eval_questions.json"))
    ).resolve()

    # GapGPT / OpenAI-compatible LLM settings
    llm_api_key: str = os.getenv("LLM_API_KEY", "").strip()
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.gapgpt.app/v1").strip()
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o").strip()
    llm_temperature: float = float(os.getenv("LLM_TEMPERATURE", "0.0"))
    llm_timeout_sec: float = float(os.getenv("LLM_TIMEOUT_SEC", "45.0"))

    # Sandbox & Governance caps
    max_rows: int = int(os.getenv("MAX_ROWS", "200"))
    query_timeout_sec: float = float(os.getenv("QUERY_TIMEOUT_SEC", "2.0"))
    max_sql_repair_attempts: int = int(os.getenv("MAX_SQL_REPAIR_ATTEMPTS", "2"))
    max_history_turns: int = int(os.getenv("MAX_HISTORY_TURNS", "3"))
    max_trace_history: int = int(os.getenv("MAX_TRACE_HISTORY", "100"))

    allowed_capabilities: tuple[str, ...] = (
        "answer_from_query",
        "ask_clarifying_question",
        "refuse_write",
        "refuse_out_of_scope",
    )


settings = Settings()