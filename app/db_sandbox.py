from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

BLOCKED_FUNCTIONS = {"load_extension", "fts3_tokenizer", "edit"}
BLOCKED_INTERNAL_TABLES = {"sqlite_master", "sqlite_schema", "sqlite_temp_master", "sqlite_temp_schema"}


@dataclass
class ExecutionResult:
    ok: bool
    columns: list[str]
    rows: list[list]
    row_count: int
    truncated: bool
    execution_ms: float
    error: str | None = None


def _strict_user_authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    db_name: str | None,
    trigger_name: str | None,
) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        if arg1 and arg1.lower() in BLOCKED_INTERNAL_TABLES:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        if arg2 and arg2.lower() in BLOCKED_FUNCTIONS:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _open_readonly_sandbox_connection(db_path: Path, timeout_sec: float) -> sqlite3.Connection:
    uri = f"file:{db_path.as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, check_same_thread=False)
    con.set_authorizer(_strict_user_authorizer)
    deadline = time.monotonic() + timeout_sec

    def _progress_check() -> int:
        return 1 if time.monotonic() > deadline else 0

    con.set_progress_handler(_progress_check, 5000)
    return con


def dry_run_explain(db_path: Path, sql: str, timeout_sec: float = 2.0) -> tuple[bool, list[str], str | None]:
    con = _open_readonly_sandbox_connection(db_path, timeout_sec=timeout_sec)
    try:
        rows = con.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
        plan_lines = [str(r[-1]) for r in rows]
        return True, plan_lines, None
    except Exception as exc:
        return False, [], str(exc)
    finally:
        con.close()


def execute_readonly_query(
    db_path: Path,
    sql: str,
    max_rows: int = 200,
    timeout_sec: float = 2.0,
) -> ExecutionResult:
    start = time.perf_counter()
    con = _open_readonly_sandbox_connection(db_path, timeout_sec=timeout_sec)
    try:
        cur = con.execute(sql)
        columns = [d[0] for d in (cur.description or [])]
        fetched = cur.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows = [list(r) for r in fetched[:max_rows]]
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return ExecutionResult(
            ok=True,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            execution_ms=elapsed_ms,
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return ExecutionResult(
            ok=False,
            columns=[],
            rows=[],
            row_count=0,
            truncated=False,
            execution_ms=elapsed_ms,
            error=str(exc),
        )
    finally:
        con.close()