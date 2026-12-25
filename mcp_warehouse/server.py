"""JSON-RPC 2.0 MCP stdio server with strict read-only SQL guards and bounded row caps."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_tables",
        "description": "List available warehouse tables and views.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "describe_table",
        "description": "Return column metadata for a warehouse table.",
        "inputSchema": {
            "type": "object",
            "properties": {"table": {"type": "string"}},
            "required": ["table"],
            "additionalProperties": False,
        },
    },
    {
        "name": "preview_rows",
        "description": "Return a bounded preview of rows from a table (max 50 rows).",
        "inputSchema": {
            "type": "object",
            "properties": {"table": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
            "required": ["table"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_readonly_select",
        "description": "Execute a single read-only SELECT or WITH query with enforced row limit.",
        "inputSchema": {
            "type": "object",
            "properties": {"sql": {"type": "string"}, "max_rows": {"type": "integer", "minimum": 1, "maximum": 100}},
            "required": ["sql"],
            "additionalProperties": False,
        },
    },
]


def validate_readonly_sql(sql: str) -> str:
    """Allow only a single SELECT or WITH statement with zero mutating/DDL keywords."""
    cleaned = sql.strip()
    if not cleaned:
        raise ValueError("SQL query must not be empty.")
    without_trailing = cleaned[:-1].strip() if cleaned.endswith(";") else cleaned
    if ";" in without_trailing:
        raise ValueError("Multiple SQL statements are blocked.")
    if not re.match(r"^(SELECT|WITH)\b", without_trailing, re.IGNORECASE):
        raise ValueError("Only SELECT or WITH read-only queries are allowed.")
    match = _FORBIDDEN_KEYWORDS_RE.search(without_trailing)
    if match:
        raise ValueError(f"Blocked forbidden keyword: {match.group(1).upper()}")
    return without_trailing


def init_demo_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS fact_orders (
                order_id TEXT PRIMARY KEY,
                customer_tier TEXT NOT NULL,
                order_date TEXT NOT NULL,
                gross_amount REAL NOT NULL
            );
            INSERT OR REPLACE INTO fact_orders VALUES
                ('ORD-1', 'enterprise', '2026-12-20', 1200.00),
                ('ORD-2', 'pro', '2026-12-21', 395.00),
                ('ORD-3', 'standard', '2026-12-22', 149.50);
            """
        )
        conn.commit()
    finally:
        conn.close()


class WarehouseMCPServer:
    """Handles MCP initialize, tools/list, and tools/call JSON-RPC 2.0 requests."""

    def __init__(self, db_path: Path, audit_log: Path | None = None) -> None:
        self.db_path = db_path.resolve()
        self.audit_log = audit_log

    def _connect_ro(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)

    def _audit(self, tool: str, args: dict[str, Any], status: str) -> None:
        if self.audit_log is None:
            return
        self.audit_log.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "tool": tool,
            "args": args,
            "status": status,
        }
        with self.audit_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        conn = self._connect_ro()
        try:
            if name == "list_tables":
                rows = conn.execute(
                    "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
                payload: dict[str, Any] = {"tables": [{"name": r[0], "type": r[1]} for r in rows]}
            elif name == "describe_table":
                table = str(args.get("table", ""))
                if not _IDENT_RE.fullmatch(table):
                    raise ValueError(f"Invalid table identifier: {table}")
                cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
                if not cols:
                    raise ValueError(f"Table '{table}' not found.")
                payload = {"table": table, "columns": [{"name": c[1], "type": c[2], "notnull": bool(c[3]), "pk": bool(c[5])} for c in cols]}
            elif name == "preview_rows":
                table = str(args.get("table", ""))
                if not _IDENT_RE.fullmatch(table):
                    raise ValueError(f"Invalid table identifier: {table}")
                limit = max(1, min(50, int(args.get("limit", 10))))
                cur = conn.execute(f"SELECT * FROM {table} LIMIT ?", (limit,))
                cols = [d[0] for d in cur.description or []]
                payload = {"table": table, "columns": cols, "rows": [dict(zip(cols, row)) for row in cur.fetchall()]}
            elif name == "run_readonly_select":
                sql = validate_readonly_sql(str(args.get("sql", "")))
                max_rows = max(1, min(100, int(args.get("max_rows", 50))))
                cur = conn.execute(sql)
                cols = [d[0] for d in cur.description or []]
                rows = cur.fetchmany(max_rows)
                payload = {"columns": cols, "rows": [dict(zip(cols, row)) for row in rows], "row_count": len(rows), "capped_at": max_rows}
            else:
                raise ValueError(f"Unknown tool: {name}")
            self._audit(name, args, "OK")
            return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": False}
        except (ValueError, sqlite3.Error) as exc:
            self._audit(name, args, f"ERROR:{exc}")
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        finally:
            conn.close()

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method")
        req_id = request.get("id")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "mcp-warehouse-tool-server", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}
        if method == "tools/call":
            result = self._call_tool(str(params.get("name", "")), dict(params.get("arguments") or {}))
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run guarded read-only MCP warehouse server over stdio.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--audit-log", type=Path, default=None)
    parser.add_argument("--init-demo", action="store_true", help="Seed a sample demo warehouse DB if missing.")
    args = parser.parse_args(argv)
    if args.init_demo:
        init_demo_db(args.db)

    server = WarehouseMCPServer(args.db, audit_log=args.audit_log)
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        response = server.handle_request(json.loads(raw))
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
