from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from app.config import settings
from app.db_sandbox import ExecutionResult, execute_readonly_query
from app.entity_grounder import EntityGrounder, GroundedEntities
from app.llm_client import llm_client
from app.schema_catalog import SchemaCatalog
from app.sql_validator import ValidationResult, validate_sql
from app.trace_store import trace_store

_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_PERSIAN_OR_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# Deterministic guards for explicit SQL write commands or DB modification requests
_EXPLICIT_SQL_WRITE_RE = re.compile(
    r"^\s*(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(?:TABLE|VIEW|INDEX)|"
    r"ALTER\s+TABLE|CREATE\s+(?:TABLE|VIEW|INDEX)|TRUNCATE\s+TABLE|ATTACH\s+DATABASE|PRAGMA\s+)",
    re.IGNORECASE,
)
_WRITE_IMPERATIVE_EN_RE = re.compile(
    r"\b(?:delete|remove|drop|erase|truncate|alter|modify|change|update|insert|add)\b.*\b"
    r"(?:match(?:es)?|row(?:s)?|record(?:s)?|table(?:s)?|database|goal(?:s)?|card(?:s)?|score(?:s)?|player(?:s)?|team(?:s)?)\b",
    re.IGNORECASE,
)
_WRITE_IMPERATIVE_FA_RE = re.compile(
    r"(?:حذف\s*کن|پاک\s*کن|پاک\s*سازی|تغییر\s*بده|تغییر\s*ده|اصلاح\s*کن|اضافه\s*کن|درج\s*کن|به‌روزرسانی\s*کن|آپدیت\s*کن)"
)

PROMPT_VERSIONS = {
    "intent_sql": "intent_sql_v2",
    "answer": "answer_v1",
}


@lru_cache(maxsize=8)
def _load_prompt_file(filename: str) -> str:
    path = settings.prompts_dir / filename
    return path.read_text(encoding="utf-8")


def _load_semantic_model() -> str:
    return settings.semantic_model_path.read_text(encoding="utf-8")


def _detect_language(text: str) -> str:
    return "fa" if _PERSIAN_CHAR_RE.search(text or "") else "en"


def _is_explicit_write_request(question: str) -> bool:
    q = (question or "").strip()
    if _EXPLICIT_SQL_WRITE_RE.search(q):
        return True
    if _WRITE_IMPERATIVE_FA_RE.search(q):
        return True
    if _WRITE_IMPERATIVE_EN_RE.search(q):
        if re.search(r"\b(?:which|who|what|how\s+many|list|show|when)\b", q, re.IGNORECASE):
            if not re.search(r"\b(?:delete|drop|truncate|insert|remove|erase)\b", q, re.IGNORECASE):
                return False
        return True
    return False


def _verify_answer_grounding(
    answer_text: str,
    rows: list[list[Any]],
    row_count: int,
    question: str,
    resolved_question: str,
) -> dict[str, Any]:
    """
    Deterministic post-answer verification:
    Checks whether numeric literals in the answer correspond to returned rows, row_count,
    list numbering (1..row_count), or numbers present in the user's question.
    """
    allowed_numbers: set[str] = {str(row_count)}
    for idx in range(1, min(row_count, 50) + 1):
        allowed_numbers.add(str(idx))

    for row in rows:
        for val in row:
            if val is None:
                continue
            s = str(val).translate(_PERSIAN_OR_ARABIC_DIGITS)
            for num in re.findall(r"\d+(?:\.\d+)?", s):
                allowed_numbers.add(num.lstrip("0") or "0")

    for qtxt in (question, resolved_question):
        qnorm = (qtxt or "").translate(_PERSIAN_OR_ARABIC_DIGITS)
        for num in re.findall(r"\d+(?:\.\d+)?", qnorm):
            allowed_numbers.add(num.lstrip("0") or "0")

    ans_norm = (answer_text or "").translate(_PERSIAN_OR_ARABIC_DIGITS)
    found_nums = re.findall(r"\d+(?:\.\d+)?", ans_norm)

    unmatched: list[str] = []
    for num in found_nums:
        canonical = num.lstrip("0") or "0"
        if canonical not in allowed_numbers and num not in allowed_numbers:
            if canonical not in unmatched:
                unmatched.append(num)

    return {
        "grounding_checked": True,
        "passed": len(unmatched) == 0,
        "unmatched_numbers": unmatched,
    }


def _default_refusal_message(capability: str, lang: str) -> str:
    if capability == "refuse_write":
        if lang == "fa":
            return (
                "درخواست شما شامل تغییر یا حذف اطلاعات است. این سیستم فقط دسترسی خواندنی (Read-Only) به "
                "پایگاه داده `football.db` دارد و امکان هیچ‌گونه تغییر، حذف یا درج داده وجود ندارد."
            )
        return (
            "I cannot modify, insert, or delete data. This system has strictly read-only access to `football.db`."
        )
    if lang == "fa":
        return (
            "پایگاه داده `football.db` فقط داده‌های مسابقات، نتایج، ترکیب‌ها، گل‌ها، کارت‌ها، تعویض‌ها، "
            "پنالتی‌ها، تصمیمات VAR، مربیان، داوران و ورزشگاه‌های لیگ برتر ۱۴۰۵-۰۶ (تا هفته ۱۱) را دارد و پاسخ این سؤال در پایگاه داده موجود نیست."
        )
    return (
        "The database `football.db` does not contain that information. It only holds 2026-27 (1405-06) "
        "Persian Gulf Pro League fixtures, standings, lineups, goals, cards, substitutions, penalties, VAR decisions, coaches, referees, and stadiums."
    )


def _default_clarifying_question(lang: str) -> str:
    if lang == "fa":
        return (
            "منظور شما از «بهترین» دقیقاً کدام معیار است؟ برای مثال: بیشترین گل زده، بیشترین کلین‌شیت، "
            "بیشترین دقایق بازی، یا بهترین جایگاه تیم در جدول؟"
        )
    return (
        "Could you clarify which metric you mean? For example: most goals scored, most clean sheets, "
        "most minutes played, or highest league points?"
    )


def run_text_to_sql_pipeline(
    question: str,
    history: list[dict[str, str]] | None,
    catalog: SchemaCatalog,
    grounder: EntityGrounder,
) -> dict[str, Any]:
    trace_id = str(uuid.uuid4())[:12]
    total_start = time.perf_counter()
    lang_guess = _detect_language(question)
    trimmed_history = (history or [])[-(settings.max_history_turns * 2) :]
    control_loop: list[dict[str, Any]] = []
    usage_totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "llm_calls": 0}

    def add_usage(resp_usage_tuple: tuple[int, int, int]) -> None:
        usage_totals["prompt_tokens"] += resp_usage_tuple[0]
        usage_totals["completion_tokens"] += resp_usage_tuple[1]
        usage_totals["total_tokens"] += resp_usage_tuple[2]
        usage_totals["llm_calls"] += 1

    cleaned_q = (question or "").strip()
    if not cleaned_q:
        clarify = _default_clarifying_question(lang_guess)
        result = _build_non_query_response(
            trace_id=trace_id,
            question=cleaned_q,
            resolved_question=cleaned_q,
            language=lang_guess,
            intent="empty_input",
            capability="ask_clarifying_question",
            answer=clarify,
            grounded_entities={},
            control_loop=[{"step": "1. Intent", "status": "ok", "detail": "Empty input -> ask clarification"}],
            usage_totals=usage_totals,
            total_start=total_start,
        )
        trace_store.add(result)
        return result

    # ------------------------------------------------------------------
    # STEP 0 (Pre-LLM Deterministic Guard for literal SQL write commands)
    # ------------------------------------------------------------------
    if _EXPLICIT_SQL_WRITE_RE.search(cleaned_q):
        msg = _default_refusal_message("refuse_write", lang_guess)
        control_loop = [
            {"step": "1. Intent", "status": "ok", "detail": "intent=write_request, capability=refuse_write (deterministic guard)"},
            {"step": "2. Context", "status": "skipped", "detail": "Write SQL statement blocked before LLM/DB."},
            {"step": "3. Reason", "status": "blocked", "detail": "No SQL generated."},
            {"step": "4. Decide", "status": "blocked", "detail": "Literal write/DDL statement rejected at policy gate."},
            {"step": "5. Execute", "status": "blocked", "detail": "0 queries sent to DB."},
            {"step": "6. Verify", "status": "ok", "detail": "Refusal returned without touching DB."},
        ]
        result = _build_non_query_response(
            trace_id=trace_id,
            question=cleaned_q,
            resolved_question=cleaned_q,
            language=lang_guess,
            intent="write_request",
            capability="refuse_write",
            answer=msg,
            grounded_entities={},
            control_loop=control_loop,
            usage_totals=usage_totals,
            total_start=total_start,
        )
        trace_store.add(result)
        return result

    # ------------------------------------------------------------------
    # CONTEXT PREPARATION (Semantic Model + Schema + Entity Grounding)
    # ------------------------------------------------------------------
    semantic_model_text = _load_semantic_model()
    schema_summary = catalog.format_schema_summary()
    user_history_texts = [
        m.get("content", "") for m in trimmed_history if m.get("role") == "user"
    ]
    ground_source = " ".join(user_history_texts + [cleaned_q]).strip()
    grounded: GroundedEntities = grounder.ground(ground_source)
    grounded_text = grounded.format_for_prompt()

    # ------------------------------------------------------------------
    # STEP 1 + STEP 3 (UNIFIED LLM CALL): INTENT ROUTING + SQL REASONING
    # ------------------------------------------------------------------
    system_prompt = _load_prompt_file("intent_sql_v2.md")
    history_block = ""
    if trimmed_history:
        history_lines = "\n".join(
            f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in trimmed_history
        )
        history_block = f"## Conversation History\n{history_lines}\n\n"

    user_prompt = (
        f"## Semantic Model\n{semantic_model_text}\n\n"
        f"## Database Schema Summary\n{schema_summary}\n\n"
        f"## Grounded Entities from football.db\n{grounded_text}\n\n"
        f"{history_block}"
        f"## Latest User Message\n{cleaned_q}\n"
    )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    first_resp = llm_client.chat(messages, expect_json=True)
    add_usage((first_resp.prompt_tokens, first_resp.completion_tokens, first_resp.total_tokens))
    first_json = first_resp.parsed_json or {}

    intent_label = str(first_json.get("intent") or "unknown").strip()
    capability = str(first_json.get("capability") or "refuse_out_of_scope").strip()
    language = str(first_json.get("language") or lang_guess).strip()
    if language not in ("en", "fa"):
        language = lang_guess
    resolved_question = str(first_json.get("resolved_question") or cleaned_q).strip()

    # Deterministic Governance Safety Override
    if _is_explicit_write_request(cleaned_q) or _is_explicit_write_request(resolved_question):
        capability = "refuse_write"
        intent_label = "write_request"

    if capability not in settings.allowed_capabilities:
        capability = "refuse_out_of_scope"

    control_loop.append(
        {
            "step": "1. Intent",
            "status": "ok",
            "detail": f"intent={intent_label}, capability={capability}, lang={language}",
            "latency_ms": first_resp.latency_ms,
        }
    )
    control_loop.append(
        {
            "step": "2. Context",
            "status": "ok",
            "detail": (
                f"Compiled semantic_model.md + {len(catalog.all_relations)} schema relations; "
                f"grounded teams={len(grounded.teams)}, players={len(grounded.players)}, "
                f"coaches={len(grounded.coaches)}, referees={len(grounded.referees)}"
            ),
        }
    )

    # Hard Capability Gate: ONLY `answer_from_query` may proceed to Validation & Execution
    if capability != "answer_from_query":
        if capability == "ask_clarifying_question":
            msg = str(first_json.get("clarifying_question") or "").strip() or _default_clarifying_question(
                language
            )
            gate_reason = "Ambiguous intent: awaiting user clarification before running SQL."
        elif capability == "refuse_write":
            msg = str(first_json.get("refusal_reason") or "").strip() or _default_refusal_message(
                "refuse_write", language
            )
            gate_reason = "Write/DDL operation refused at capability gate; any proposed SQL discarded."
        else:
            msg = str(first_json.get("refusal_reason") or "").strip() or _default_refusal_message(
                "refuse_out_of_scope", language
            )
            gate_reason = "Out-of-scope request refused at capability gate; any proposed SQL discarded."

        control_loop.append({"step": "3. Reason", "status": "blocked", "detail": gate_reason})
        control_loop.append({"step": "4. Decide", "status": "blocked", "detail": gate_reason})
        control_loop.append({"step": "5. Execute", "status": "blocked", "detail": "0 queries sent to DB."})
        control_loop.append(
            {"step": "6. Verify", "status": "ok", "detail": "Refusal/clarification returned without guessing."}
        )

        result = _build_non_query_response(
            trace_id=trace_id,
            question=cleaned_q,
            resolved_question=resolved_question,
            language=language,
            intent=intent_label,
            capability=capability,
            answer=msg,
            grounded_entities=grounded.to_summary_dict(),
            control_loop=control_loop,
            usage_totals=usage_totals,
            total_start=total_start,
        )
        trace_store.add(result)
        return result

    # ------------------------------------------------------------------
    # STEP 3 & 4: VALIDATE SQL & DRY-RUN (+ BOUNDED SELF-REPAIR)
    # ------------------------------------------------------------------
    candidate_sql = str(first_json.get("sql") or "").strip()
    raw_tc = first_json.get("tables_and_columns")
    declared_cols: list[str] = [str(x) for x in raw_tc] if isinstance(raw_tc, list) else []
    sql_reasoning = str(first_json.get("reasoning") or "").strip()

    repair_attempts = 0
    repair_errors: list[str] = []
    val_res = validate_sql(
        candidate_sql,
        catalog=catalog,
        db_path=settings.db_path,
        timeout_sec=settings.query_timeout_sec,
    )

    last_json = first_json
    while not val_res.ok and repair_attempts < settings.max_sql_repair_attempts:
        repair_errors.append(val_res.error or "Unknown validation error")
        repair_attempts += 1
        messages.append({"role": "assistant", "content": json.dumps(last_json, ensure_ascii=False)})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Your SQL failed deterministic validation/dry-run with error:\n{val_res.error}\n"
                    f"Fix ONLY the SQL using real tables/columns in schema.sql and return the JSON object "
                    f"with capability='answer_from_query'."
                ),
            }
        )
        repair_resp = llm_client.chat(messages, expect_json=True)
        add_usage((repair_resp.prompt_tokens, repair_resp.completion_tokens, repair_resp.total_tokens))
        last_json = repair_resp.parsed_json or {}
        candidate_sql = str(last_json.get("sql") or "").strip()
        if isinstance(last_json.get("tables_and_columns"), list):
            declared_cols = [str(x) for x in last_json["tables_and_columns"]]
        if last_json.get("reasoning"):
            sql_reasoning = str(last_json["reasoning"]).strip()

        val_res = validate_sql(
            candidate_sql,
            catalog=catalog,
            db_path=settings.db_path,
            timeout_sec=settings.query_timeout_sec,
        )

    if not val_res.ok and val_res.error and (not repair_errors or repair_errors[-1] != val_res.error):
        repair_errors.append(val_res.error)

    control_loop.append(
        {
            "step": "3. Reason",
            "status": "ok" if candidate_sql else "error",
            "detail": sql_reasoning or "Generated SQLite SELECT query.",
            "repair_attempts": repair_attempts,
        }
    )

    if not val_res.ok:
        control_loop.append(
            {
                "step": "4. Decide",
                "status": "rejected",
                "detail": f"Validation/Dry-run rejected SQL after {repair_attempts} repair(s): {val_res.error}",
            }
        )
        control_loop.append(
            {"step": "5. Execute", "status": "blocked", "detail": "Not executed due to validation failure."}
        )
        control_loop.append({"step": "6. Verify", "status": "ok", "detail": "Safe validation error reported."})

        err_msg = (
            "متأسفانه کوئری تولیدشده نتوانست از مرحله اعتبارسنجی امنیتی و بررسی اسکیمای پایگاه داده عبور کند."
            if language == "fa"
            else "The generated SQL did not pass safety/schema validation and dry-run checks, so it was not executed."
        )
        result = {
            "trace_id": trace_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "prompt_versions": PROMPT_VERSIONS,
            "question": cleaned_q,
            "resolved_question": resolved_question,
            "language": language,
            "intent": intent_label,
            "capability": capability,
            "answer": err_msg,
            "sql": val_res.normalized_sql or candidate_sql or None,
            "tables_used": val_res.tables_used,
            "columns_used": val_res.columns_used or declared_cols,
            "validation": {
                "status": "failed",
                "checks": val_res.checks,
                "dry_run_plan": val_res.dry_run_plan,
                "error": val_res.error,
                "repair_attempts": repair_attempts,
                "repair_errors": repair_errors,
            },
            "execution": {
                "executed": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "truncated": False,
                "execution_ms": 0.0,
                "error": None,
            },
            "verification": {"grounding_checked": False, "passed": False, "unmatched_numbers": []},
            "grounded_entities": grounded.to_summary_dict(),
            "control_loop": control_loop,
            "llm_usage": usage_totals,
            "total_latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
            "feedback": None,
        }
        trace_store.add(result)
        return result

    control_loop.append(
        {
            "step": "4. Decide",
            "status": "ok",
            "detail": (
                f"read-only SELECT ✓ | schema check ✓ | dry-run ✓ "
                f"(repairs={repair_attempts})"
            ),
        }
    )

    # ------------------------------------------------------------------
    # STEP 5: DETERMINISTIC SANDBOX EXECUTION
    # ------------------------------------------------------------------
    exec_res: ExecutionResult = execute_readonly_query(
        db_path=settings.db_path,
        sql=val_res.normalized_sql,
        max_rows=settings.max_rows,
        timeout_sec=settings.query_timeout_sec,
    )

    if not exec_res.ok:
        control_loop.append(
            {"step": "5. Execute", "status": "error", "detail": f"Sandbox execution error: {exec_res.error}"}
        )
        control_loop.append({"step": "6. Verify", "status": "ok", "detail": "Returned safe execution notice."})
        fail_msg = (
            "اجرای کوئری در محیط محدود (Sandbox) با خطا یا محدودیت زمانی مواجه شد و پاسخی تولید نشد."
            if language == "fa"
            else "Query execution hit a sandbox limit or runtime error, so no answer was guessed."
        )
        result = {
            "trace_id": trace_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "prompt_versions": PROMPT_VERSIONS,
            "question": cleaned_q,
            "resolved_question": resolved_question,
            "language": language,
            "intent": intent_label,
            "capability": capability,
            "answer": fail_msg,
            "sql": val_res.normalized_sql,
            "tables_used": val_res.tables_used,
            "columns_used": val_res.columns_used or declared_cols,
            "validation": {
                "status": "passed",
                "checks": val_res.checks,
                "dry_run_plan": val_res.dry_run_plan,
                "error": None,
                "repair_attempts": repair_attempts,
                "repair_errors": repair_errors,
            },
            "execution": {
                "executed": False,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "truncated": False,
                "execution_ms": exec_res.execution_ms,
                "error": exec_res.error,
            },
            "verification": {"grounding_checked": False, "passed": False, "unmatched_numbers": []},
            "grounded_entities": grounded.to_summary_dict(),
            "control_loop": control_loop,
            "llm_usage": usage_totals,
            "total_latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
            "feedback": None,
        }
        trace_store.add(result)
        return result

    control_loop.append(
        {
            "step": "5. Execute",
            "status": "ok",
            "detail": f"Executed in read-only mode (authorizer + timer); rows={exec_res.row_count} ({exec_res.execution_ms} ms)",
        }
    )

    # ------------------------------------------------------------------
    # STEP 6: VERIFY & GROUNDED ANSWER FORMATTING (LLM Call #2)
    # ------------------------------------------------------------------
    if exec_res.row_count == 0:
        answer_text = (
            "این کوئری در پایگاه داده `football.db` هیچ سطری برنگرداند (نتیجه‌ای یافت نشد)."
            if language == "fa"
            else "The query returned 0 rows from `football.db` (no matching records were found)."
        )
        verification = {"grounding_checked": True, "passed": True, "unmatched_numbers": []}
    else:
        answer_system = _load_prompt_file("answer_v1.md")
        rows_payload = {
            "question": cleaned_q,
            "resolved_question": resolved_question,
            "language": language,
            "sql": val_res.normalized_sql,
            "columns": exec_res.columns,
            "rows": exec_res.rows,
            "row_count": exec_res.row_count,
            "truncated": exec_res.truncated,
        }
        ans_resp = llm_client.chat(
            [
                {"role": "system", "content": answer_system},
                {"role": "user", "content": json.dumps(rows_payload, ensure_ascii=False)},
            ],
            expect_json=False,
        )
        add_usage((ans_resp.prompt_tokens, ans_resp.completion_tokens, ans_resp.total_tokens))
        answer_text = ans_resp.content
        verification = _verify_answer_grounding(
            answer_text=answer_text,
            rows=exec_res.rows,
            row_count=exec_res.row_count,
            question=cleaned_q,
            resolved_question=resolved_question,
        )

    control_loop.append(
        {
            "step": "6. Verify",
            "status": "ok" if verification["passed"] else "warning",
            "detail": (
                "All numeric facts grounded in returned rows ✓"
                if verification["passed"]
                else f"Warning: unmatched numbers in prose: {verification['unmatched_numbers']}"
            ),
        }
    )

    merged_columns = val_res.columns_used or declared_cols

    result = {
        "trace_id": trace_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "prompt_versions": PROMPT_VERSIONS,
        "question": cleaned_q,
        "resolved_question": resolved_question,
        "language": language,
        "intent": intent_label,
        "capability": capability,
        "answer": answer_text,
        "sql": val_res.normalized_sql,
        "tables_used": val_res.tables_used,
        "columns_used": merged_columns,
        "validation": {
            "status": "passed",
            "checks": val_res.checks,
            "dry_run_plan": val_res.dry_run_plan,
            "error": None,
            "repair_attempts": repair_attempts,
            "repair_errors": repair_errors,
        },
        "execution": {
            "executed": True,
            "columns": exec_res.columns,
            "rows": exec_res.rows,
            "row_count": exec_res.row_count,
            "truncated": exec_res.truncated,
            "execution_ms": exec_res.execution_ms,
            "error": None,
        },
        "verification": verification,
        "grounded_entities": grounded.to_summary_dict(),
        "control_loop": control_loop,
        "llm_usage": usage_totals,
        "total_latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
        "feedback": None,
    }
    trace_store.add(result)
    return result


def _build_non_query_response(
    trace_id: str,
    question: str,
    resolved_question: str,
    language: str,
    intent: str,
    capability: str,
    answer: str,
    grounded_entities: dict[str, Any],
    control_loop: list[dict[str, Any]],
    usage_totals: dict[str, int],
    total_start: float,
) -> dict[str, Any]:
    return {
        "trace_id": trace_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "prompt_versions": PROMPT_VERSIONS,
        "question": question,
        "resolved_question": resolved_question,
        "language": language,
        "intent": intent,
        "capability": capability,
        "answer": answer,
        "sql": None,
        "tables_used": [],
        "columns_used": [],
        "validation": {
            "status": "skipped",
            "checks": {
                "single_statement": False,
                "read_only_ast": False,
                "no_forbidden_keywords": False,
                "schema_check": False,
                "dry_run": False,
            },
            "dry_run_plan": [],
            "error": None,
            "repair_attempts": 0,
            "repair_errors": [],
        },
        "execution": {
            "executed": False,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "truncated": False,
            "execution_ms": 0.0,
            "error": None,
        },
        "verification": {"grounding_checked": True, "passed": True, "unmatched_numbers": []},
        "grounded_entities": grounded_entities,
        "control_loop": control_loop,
        "llm_usage": usage_totals,
        "total_latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
        "feedback": None,
    }
