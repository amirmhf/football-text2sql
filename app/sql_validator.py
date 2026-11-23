from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from app.db_sandbox import dry_run_explain
from app.schema_catalog import SchemaCatalog

FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "REPLACE",
    "REINDEX",
    "TRUNCATE",
    "MERGE",
    "GRANT",
    "REVOKE",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
}

FORBIDDEN_FUNCTIONS = {
    "load_extension",
    "fts3_tokenizer",
    "edit",
}

FORBIDDEN_AST_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Pragma,
    exp.Attach,
    exp.Detach,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Merge,
    exp.Set,
    exp.Use,
)


@dataclass
class ValidationResult:
    ok: bool
    normalized_sql: str = ""
    tables_used: list[str] = field(default_factory=list)
    columns_used: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(
        default_factory=lambda: {
            "single_statement": False,
            "read_only_ast": False,
            "no_forbidden_keywords": False,
            "schema_check": False,
            "dry_run": False,
        }
    )
    dry_run_plan: list[str] = field(default_factory=list)
    error: str | None = None


def _strip_single_trailing_semicolon_and_check_multi(sql: str) -> tuple[bool, str, str]:
    """
    Token-level scan outside quotes/comments to ensure there is at most ONE statement
    and return SQL stripped of single-quoted literals (for forbidden keyword check).
    """
    n = len(sql)
    i = 0
    semicolon_positions: list[int] = []
    unquoted_chunks: list[str] = []
    chunk_start = 0

    while i < n:
        ch = sql[i]
        # Line comment --
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            unquoted_chunks.append(sql[chunk_start:i])
            end = sql.find("\n", i + 2)
            i = n if end == -1 else end + 1
            chunk_start = i
            continue
        # Block comment /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            unquoted_chunks.append(sql[chunk_start:i])
            end = sql.find("*/", i + 2)
            if end == -1:
                return False, "", ""
            i = end + 2
            chunk_start = i
            continue
        # Single-quoted string literal '...'
        if ch == "'":
            unquoted_chunks.append(sql[chunk_start:i])
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            unquoted_chunks.append(" ")
            chunk_start = i
            continue
        # Double-quoted identifier "..."
        if ch == '"':
            i += 1
            while i < n:
                if sql[i] == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            continue
        # Backtick-quoted identifier `...`
        if ch == "`":
            i += 1
            while i < n:
                if sql[i] == "`":
                    i += 1
                    break
                i += 1
            continue
        if ch == ";":
            semicolon_positions.append(i)
        i += 1

    unquoted_chunks.append(sql[chunk_start:])
    unquoted_text = "".join(unquoted_chunks)

    if len(semicolon_positions) > 1:
        return False, "", unquoted_text
    if len(semicolon_positions) == 1:
        pos = semicolon_positions[0]
        trailing = sql[pos + 1 :].strip()
        # Allow only whitespace/comments after trailing semicolon
        # Since comments weren't stripped from sql[pos+1:], verify unquoted trailing is empty
        if trailing and not re.fullmatch(r"(?:--[^\n]*|/\*.*?\*/|\s)+", trailing, flags=re.DOTALL):
            return False, "", unquoted_text
        cleaned = sql[:pos].strip()
    else:
        cleaned = sql.strip()

    return bool(cleaned), cleaned, unquoted_text


def _extract_select_outputs(select_node: exp.Select) -> set[str] | None:
    """Return output column aliases of a Select, or None if wildcard * is present."""
    cols: set[str] = set()
    for expr in select_node.expressions:
        if isinstance(expr, exp.Star):
            return None
        if isinstance(expr, exp.Column) and isinstance(expr.this, exp.Star):
            return None
        alias = expr.alias_or_name
        if alias:
            cols.add(alias.lower())
    return cols


def _collect_cte_map(tree: exp.Expression) -> dict[str, set[str] | None]:
    ctes: dict[str, set[str] | None] = {}
    for cte in tree.find_all(exp.CTE):
        name = cte.alias_or_name.lower()
        if not name:
            continue
        inner = cte.this
        if isinstance(inner, exp.Select):
            ctes[name] = _extract_select_outputs(inner)
        else:
            ctes[name] = None
    return ctes


def _direct_select_children(node: exp.Expression) -> list[exp.Select]:
    return [s for s in node.find_all(exp.Select)]


def validate_sql(
    raw_sql: str,
    catalog: SchemaCatalog,
    db_path,
    timeout_sec: float = 2.0,
) -> ValidationResult:
    res = ValidationResult(ok=False)
    if not raw_sql or not raw_sql.strip():
        res.error = "Empty SQL query."
        return res

    # Clean markdown code fences if a model accidentally wraps SQL
    cleaned_input = raw_sql.strip()
    cleaned_input = re.sub(r"^```(?:sql)?\s*", "", cleaned_input, flags=re.IGNORECASE)
    cleaned_input = re.sub(r"\s*```$", "", cleaned_input)

    single_ok, cleaned_sql, unquoted_text = _strip_single_trailing_semicolon_and_check_multi(
        cleaned_input
    )
    if not single_ok:
        res.error = "Rejected: only a single non-empty SQL statement is allowed."
        return res
    res.checks["single_statement"] = True
    res.normalized_sql = cleaned_sql

    # Defense-in-depth keyword check outside single-quoted string literals
    upper_tokens = set(re.findall(r"\b[A-Z_]+\b", unquoted_text.upper()))
    hit_forbidden = upper_tokens & FORBIDDEN_KEYWORDS
    if hit_forbidden:
        res.error = f"Rejected: forbidden SQL keyword(s) detected: {', '.join(sorted(hit_forbidden))}."
        return res
    res.checks["no_forbidden_keywords"] = True

    # Parse AST with sqlglot using SQLite dialect
    try:
        parsed = [t for t in sqlglot.parse(cleaned_sql, read="sqlite") if t is not None]
    except Exception as exc:
        res.error = f"SQL syntax parse error: {exc}"
        return res

    if len(parsed) != 1:
        res.error = "Rejected: parsed query must contain exactly one SQL statement."
        return res

    tree = parsed[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        res.error = f"Rejected: top-level statement must be SELECT or WITH...SELECT, got {type(tree).__name__}."
        return res

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_AST_TYPES):
            res.error = f"Rejected: disallowed SQL AST node {type(node).__name__}."
            return res
        if isinstance(node, exp.Anonymous) and node.name.lower() in FORBIDDEN_FUNCTIONS:
            res.error = f"Rejected: disallowed SQL function '{node.name}'."
            return res
        if isinstance(node, exp.Func) and node.sql_name().lower() in FORBIDDEN_FUNCTIONS:
            res.error = f"Rejected: disallowed SQL function '{node.sql_name()}'."
            return res
    res.checks["read_only_ast"] = True

    # Schema existence check (tables, views, and columns)
    cte_map = _collect_cte_map(tree)
    tables_used_set: set[str] = set()
    columns_used_set: set[str] = set()

    # Check every table reference in the AST
    for tbl in tree.find_all(exp.Table):
        if tbl.db:
            res.error = f"Schema error: qualified database/schema prefix '{tbl.db}' is not allowed."
            return res
        tname = tbl.name.lower()
        if not tname:
            continue
        if tname.startswith("sqlite_"):
            res.error = f"Schema error: internal table '{tbl.name}' cannot be queried."
            return res
        if tname in cte_map:
            continue
        if tname not in catalog.all_relations:
            res.error = f"Schema error: table or view '{tbl.name}' does not exist in schema.sql."
            return res
        tables_used_set.add(catalog.relation_original_names[tname])

    # Scope-aware column validation across Select blocks
    def check_select_scope(select_node: exp.Select, parent_sources: dict[str, tuple[str, set[str] | None]]) -> str | None:
        # Build sources for this Select block
        local_sources: dict[str, tuple[str, set[str] | None]] = dict(parent_sources)

        def register_source(src_expr: exp.Expression | None) -> None:
            if src_expr is None:
                return
            if isinstance(src_expr, exp.Table):
                tname = src_expr.name.lower()
                alias = (src_expr.alias or src_expr.name).lower()
                if tname in cte_map:
                    local_sources[alias] = (tname, cte_map[tname])
                elif tname in catalog.all_relations:
                    local_sources[alias] = (
                        catalog.relation_original_names[tname],
                        catalog.get_columns(tname),
                    )
            elif isinstance(src_expr, exp.Subquery):
                alias = src_expr.alias_or_name.lower()
                inner = src_expr.this
                if alias and isinstance(inner, exp.Select):
                    local_sources[alias] = (alias, _extract_select_outputs(inner))
                elif alias:
                    local_sources[alias] = (alias, None)

        from_clause = select_node.args.get("from_")
        if from_clause is not None:
            register_source(from_clause.this)
        for join in select_node.args.get("joins") or []:
            register_source(join.this)

        select_aliases: set[str] = set()
        for expr in select_node.expressions:
            if isinstance(expr, exp.Alias) and expr.alias:
                select_aliases.add(expr.alias.lower())

        # Walk child nodes belonging to THIS Select without descending into nested Select/CTE definitions
        stack: list[exp.Expression] = []
        for k, v in select_node.args.items():
            if k == "with_":
                continue
            if isinstance(v, list):
                stack.extend(x for x in v if isinstance(x, exp.Expression))
            elif isinstance(v, exp.Expression):
                stack.append(v)

        while stack:
            cur = stack.pop()
            if isinstance(cur, exp.Select):
                err = check_select_scope(cur, local_sources)
                if err:
                    return err
                continue
            if isinstance(cur, exp.Column):
                if isinstance(cur.this, exp.Star):
                    continue
                col_name = cur.name.lower()
                if cur.table:
                    qual = cur.table.lower()
                    if qual not in local_sources:
                        return f"Schema error: unknown table alias '{cur.table}' for column '{cur.name}'."
                    orig_rel, allowed_cols = local_sources[qual]
                    if allowed_cols is not None and col_name not in allowed_cols:
                        return f"Schema error: column '{cur.name}' does not exist in '{orig_rel}'."
                    if orig_rel.lower() in catalog.all_relations:
                        columns_used_set.add(f"{orig_rel}.{col_name}")
                else:
                    # Unqualified column: may match a SELECT alias or any source column in local_sources
                    if col_name in select_aliases:
                        continue
                    matched_real_rel: str | None = None
                    found_anywhere = False
                    for orig_rel, allowed_cols in local_sources.values():
                        if allowed_cols is None:
                            found_anywhere = True
                        elif col_name in allowed_cols:
                            found_anywhere = True
                            if orig_rel.lower() in catalog.all_relations:
                                matched_real_rel = orig_rel
                    if not found_anywhere and local_sources:
                        return f"Schema error: column '{cur.name}' does not exist in referenced tables."
                    if matched_real_rel:
                        columns_used_set.add(f"{matched_real_rel}.{col_name}")
                continue

            for _, child_val in cur.args.items():
                if isinstance(child_val, list):
                    stack.extend(x for x in child_val if isinstance(x, exp.Expression))
                elif isinstance(child_val, exp.Expression):
                    stack.append(child_val)
        return None

    # Validate CTEs first, then top-level Select(s)
    with_clause = tree.args.get("with_")
    if isinstance(with_clause, exp.With):
        for cte in with_clause.expressions:
            if isinstance(cte, exp.CTE) and isinstance(cte.this, exp.Select):
                err = check_select_scope(cte.this, {})
                if err:
                    res.error = err
                    return res

    if isinstance(tree, exp.Select):
        err = check_select_scope(tree, {})
        if err:
            res.error = err
            return res
    else:
        for branch in _direct_select_children(tree):
            err = check_select_scope(branch, {})
            if err:
                res.error = err
                return res

    res.checks["schema_check"] = True
    res.tables_used = sorted(tables_used_set)
    res.columns_used = sorted(columns_used_set)

    # Dry-run on read-only SQLite via EXPLAIN QUERY PLAN
    ok_plan, plan_lines, plan_err = dry_run_explain(db_path, cleaned_sql, timeout_sec=timeout_sec)
    if not ok_plan:
        res.error = f"Dry-run failed: {plan_err}"
        return res

    res.checks["dry_run"] = True
    res.dry_run_plan = plan_lines
    res.ok = True
    return res