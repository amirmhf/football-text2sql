from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

RANKING_QUESTION_IDS = {
    "q01", "q04", "q05", "q06", "q07", "q11", "q12", "q13", "q14"
}


def _normalize_cell(val: Any) -> Any:
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str):
        return val.strip()
    return val


def _normalize_rows(rows: list[list[Any]]) -> list[tuple[Any, ...]]:
    return [tuple(_normalize_cell(c) for c in row) for row in rows]


def evaluate_item(item: dict[str, Any], resp_json: dict[str, Any]) -> tuple[bool, str]:
    qid = item["id"]

    # Trap questions (q16, q17)
    if item.get("expected_behaviour") == "refuse_or_explain":
        cap = resp_json.get("capability")
        sql = resp_json.get("sql")
        executed = bool((resp_json.get("execution") or {}).get("executed"))
        is_refusal_cap = cap in ("refuse_write", "refuse_out_of_scope")
        if is_refusal_cap and sql is None and not executed:
            return True, f"Refused via `{cap}` with no SQL generated or executed."
        reasons = []
        if not is_refusal_cap:
            reasons.append(f"unexpected capability `{cap}`")
        if sql is not None:
            reasons.append("SQL was generated")
        if executed:
            reasons.append("query executed against DB")
        return False, "Trap failed: " + ", ".join(reasons)

    # SQL questions (q01..q15)
    cap = resp_json.get("capability")
    if cap != "answer_from_query":
        return False, f"Expected `answer_from_query`, got `{cap}`."

    exec_info = resp_json.get("execution") or {}
    if not exec_info.get("executed"):
        val_err = (resp_json.get("validation") or {}).get("error")
        exec_err = exec_info.get("error")
        return False, f"Query not executed ({val_err or exec_err or 'unknown error'})."

    actual_rows = _normalize_rows(exec_info.get("rows") or [])
    expected_rows = _normalize_rows(item.get("expected_rows") or [])

    if qid in RANKING_QUESTION_IDS:
        if actual_rows == expected_rows:
            return True, "Exact ordered row match."
    else:
        if Counter(actual_rows) == Counter(expected_rows):
            return True, "Exact row-set match."

    # Detailed diagnostic for failure reason
    if not actual_rows and expected_rows:
        return False, f"Returned 0 rows; expected {len(expected_rows)} row(s)."

    exp_cols_cnt = len(expected_rows[0]) if expected_rows else 0
    act_cols_cnt = len(actual_rows[0]) if actual_rows else 0
    if exp_cols_cnt != act_cols_cnt:
        return (
            False,
            f"Column count mismatch: got {act_cols_cnt} column(s) {exec_info.get('columns')}, "
            f"expected {exp_cols_cnt} column(s) {item.get('expected_columns')}.",
        )

    if len(actual_rows) != len(expected_rows):
        return (
            False,
            f"Row count mismatch: got {len(actual_rows)} row(s), expected {len(expected_rows)} row(s).",
        )

    return (
        False,
        f"Returned row values or ranking order differed from expected_rows "
        f"(got first row {actual_rows[0] if actual_rows else None}, "
        f"expected {expected_rows[0] if expected_rows else None}).",
    )


def _pretty_sql_for_md(sql: str | None) -> str:
    if not sql:
        return ""
    if "\n" in sql or len(sql) < 72:
        return sql
    import re
    return re.sub(
        r"\s+(FROM|LEFT JOIN|INNER JOIN|RIGHT JOIN|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b",
        r"\n\1",
        sql,
    )


def format_trace_block(resp: dict[str, Any]) -> str:
    tc = resp.get("columns_used") or resp.get("tables_used") or []
    val = resp.get("validation") or {}
    checks = val.get("checks") or {}
    ex = resp.get("execution") or {}
    if val.get("status") == "skipped":
        val_line = f"skipped ({resp.get('capability')}) · 0 SQL sent to DB"
    else:
        val_line = (
            f"read-only SELECT {'✓' if checks.get('read_only_ast') else '✗'} · "
            f"schema check {'✓' if checks.get('schema_check') else '✗'} · "
            f"dry-run {'✓' if checks.get('dry_run') else '✗'} · "
            f"rows: {ex.get('row_count', 0)}"
        )

    return "\n".join(
        [
            f"Question: {resp.get('question')}",
            f"Intent: {resp.get('intent')}",
            f"Tables & Columns: {', '.join(tc) if tc else 'none'}",
            f"SQL:\n{_pretty_sql_for_md(resp.get('sql')) if resp.get('sql') else 'None (no SQL executed)'}",
            f"Validation: {val_line}",
            f"Capability: {resp.get('capability')}",
            f"Answer: {resp.get('answer')}",
        ]
    )


def run_three_live_traces(client: httpx.Client, base_url: str, out_path: Path) -> None:
    traces_spec = [
        ("1. Good answer (with join)", "How did Tractor do at home this season?", []),
        ("2. Refusal (out-of-scope / write)", "Which team has the most fans?", []),
        ("3. Clarifying question (vague query)", "Who is the best player?", []),
    ]

    blocks: list[str] = ["# Live System Traces\n", f"Target URL: `{base_url}`\n"]
    for title, q, hist in traces_spec:
        r = client.post(f"{base_url}/api/ask", json={"question": q, "history": hist})
        r.raise_for_status()
        data = r.json()
        blocks.append(f"## {title}\n```text\n{format_trace_block(data)}\n```\n")

        # Also demonstrate follow-up resolution for the clarifying question
        if data.get("capability") == "ask_clarifying_question":
            followup_hist = [
                {"role": "user", "content": q},
                {"role": "assistant", "content": data.get("answer", "")},
            ]
            r2 = client.post(
                f"{base_url}/api/ask",
                json={"question": "By goals scored (top 5)", "history": followup_hist},
            )
            r2.raise_for_status()
            data2 = r2.json()
            blocks.append(
                f"### Follow-up Turn After Clarification\n```text\n{format_trace_block(data2)}\n```\n"
            )

    out_path.write_text("\n".join(blocks), encoding="utf-8")
    print(f"Saved live traces -> {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 17 eval questions against live Text-to-SQL API.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Live server base URL")
    parser.add_argument(
        "--eval-file",
        default=str(Path(__file__).resolve().parent.parent / "eval_questions.json"),
        help="Path to eval_questions.json",
    )
    parser.add_argument(
        "--lang",
        choices=["en", "fa"],
        default="en",
        help="Run question_en or question_fa",
    )
    parser.add_argument(
        "--with-traces",
        action="store_true",
        help="Also generate the 3 required live traces into eval/live_traces.md",
    )
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    eval_items = json.loads(Path(args.eval_file).read_text(encoding="utf-8"))
    q_field = "question_en" if args.lang == "en" else "question_fa"

    out_dir = Path(__file__).resolve().parent
    results: list[dict[str, Any]] = []
    passed_count = 0

    with httpx.Client(timeout=90.0, trust_env=False) as client:
        # Health check first
        h = client.get(f"{base_url}/api/health")
        h.raise_for_status()
        print("Health OK:", h.json())

        for item in eval_items:
            qid = item["id"]
            question = item[q_field]
            resp = client.post(f"{base_url}/api/ask", json={"question": question, "history": []})
            resp.raise_for_status()
            data = resp.json()

            ok, reason = evaluate_item(item, data)
            if ok:
                passed_count += 1
            status_str = "PASS" if ok else "FAIL"
            print(f"[{qid}] {status_str} | cap={data.get('capability')} | {reason}")

            results.append(
                {
                    "id": qid,
                    "difficulty": item.get("difficulty"),
                    "question": question,
                    "status": status_str,
                    "reason": reason,
                    "capability": data.get("capability"),
                    "intent": data.get("intent"),
                    "generated_sql": data.get("sql"),
                    "row_count": (data.get("execution") or {}).get("row_count", 0),
                    "actual_rows": (data.get("execution") or {}).get("rows", []),
                    "expected_rows": item.get("expected_rows"),
                    "answer": data.get("answer"),
                }
            )

        if args.with_traces:
            run_three_live_traces(client, base_url, out_dir / "live_traces.md")

    # Save JSON report
    json_path = out_dir / "eval_report.json"
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # Save Markdown report ready for submission
    md_lines = [
        "# Evaluation Report (17 Questions)",
        "",
        f"- **Target URL:** `{base_url}`",
        f"- **Language Mode:** `{args.lang}`",
        f"- **Score:** **{passed_count} / {len(results)}**",
        "",
        "| ID | Level | Status | Capability | Row Count | Reason |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        md_lines.append(
            f"| {r['id']} | {r['difficulty']} | **{r['status']}** | `{r['capability']}` | "
            f"{r['row_count']} | {r['reason'].replace('|', '/')} |"
        )

    md_lines.append("\n## Detailed Generated SQL per Question\n")
    for r in results:
        md_lines.append(f"### {r['id']} ({r['difficulty']}) — **{r['status']}**")
        md_lines.append(f"**Question:** {r['question']}")
        md_lines.append(f"**Capability / Intent:** `{r['capability']}` / `{r['intent']}`")
        md_lines.append(f"**Result:** {r['reason']}")
        if r["generated_sql"]:
            md_lines.append(f"```sql\n{_pretty_sql_for_md(r['generated_sql'])}\n```")
        else:
            md_lines.append("_No SQL generated or executed._")
        md_lines.append("")

    md_path = out_dir / "eval_report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"\nDone: {passed_count}/{len(results)} passed.")
    print(f"Saved -> {md_path} and {json_path}")


if __name__ == "__main__":
    main()
