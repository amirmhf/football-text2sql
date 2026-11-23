from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SchemaCatalog:
    tables: dict[str, list[str]]
    table_types: dict[str, str]
    ddl_statements: dict[str, str]
    relation_original_names: dict[str, str]

    @property
    def all_relations(self) -> set[str]:
        return set(self.tables.keys())

    def get_columns(self, relation_name: str) -> set[str]:
        return set(self.tables.get(relation_name.lower(), []))

    def format_schema_summary(self) -> str:
        lines: list[str] = []
        for rel_lower, cols in self.tables.items():
            orig = self.relation_original_names[rel_lower]
            rtype = self.table_types[rel_lower].upper()
            lines.append(f"- {rtype} `{orig}` ({', '.join(cols)})")
        return "\n".join(lines)


def _ro_introspection_authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    db_name: str | None,
    trigger_name: str | None,
) -> int:
    # Allow read-only introspection on startup (including sqlite_master and pragma_table_info)
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
    if action in allowed_actions:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def load_schema_catalog(db_path: Path) -> SchemaCatalog:
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found: {db_path}")

    uri = f"file:{db_path.as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, check_same_thread=False)
    try:
        con.set_authorizer(_ro_introspection_authorizer)
        rows = con.execute(
            """
            SELECT name, type, sql
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, rowid
            """
        ).fetchall()

        tables: dict[str, list[str]] = {}
        table_types: dict[str, str] = {}
        ddl_statements: dict[str, str] = {}
        relation_original_names: dict[str, str] = {}

        for name, rtype, sql in rows:
            rel_lower = name.lower()
            # pragma_table_info table-valued function works under SELECT/READ authorizer
            col_rows = con.execute(f'SELECT name FROM pragma_table_info("{name}")').fetchall()
            cols = [c[0].lower() for c in col_rows]
            tables[rel_lower] = cols
            table_types[rel_lower] = rtype
            ddl_statements[rel_lower] = sql or ""
            relation_original_names[rel_lower] = name

        return SchemaCatalog(
            tables=tables,
            table_types=table_types,
            ddl_statements=ddl_statements,
            relation_original_names=relation_original_names,
        )
    finally:
        con.close()