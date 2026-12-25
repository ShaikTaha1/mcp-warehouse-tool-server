# MCP Warehouse Tool Server

<p align="center"><img src="./assets/mcp-security.svg" alt="MCP Warehouse Tool Server — Defense-in-Depth Flow" width="100%" /></p>


[![CI](https://github.com/ShaikTaha1/mcp-warehouse-tool-server/actions/workflows/ci.yml/badge.svg)](https://github.com/ShaikTaha1/mcp-warehouse-tool-server/actions)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Protocol](https://img.shields.io/badge/Protocol-MCP%20JSON--RPC%202.0-0F766E?style=flat-square)
![Dependencies](https://img.shields.io/badge/Runtime%20Deps-Zero-success?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)

Minimal, zero-dependency **Model Context Protocol (MCP) JSON-RPC 2.0 server** over stdio exposing **safe, read-only SQL warehouse inspection tools** to AI agents. Designed around defense-in-depth: read-only SQLite URI mode (`?mode=ro`), strict single-statement `SELECT`/`WITH` validation blocking DDL/DML/`ATTACH`/`PRAGMA` injection, identifier regex validation, enforced row caps, and structured JSONL audit logging.

## Protocol & Safety Flow

```mermaid
sequenceDiagram
    participant C as AI Agent / MCP Client
    participant S as WarehouseMCPServer (stdio)
    participant G as Read-Only SQL Guard
    participant DB as SQLite Warehouse (mode=ro)
    participant L as JSONL Audit Log

    C->>S: initialize (protocolVersion 2024-11-05)
    S-->>C: server capabilities (tools)
    C->>S: tools/list
    S-->>C: list_tables, describe_table, preview_rows, run_readonly_select
    C->>S: tools/call run_readonly_select
    S->>G: validate single SELECT / WITH + keyword blocklist
    alt Safe query
        G->>DB: execute read-only with max_rows cap
        DB-->>S: bounded rows
        S->>L: record OK event
        S-->>C: JSON tool result (isError=false)
    else Blocked mutation / multi-statement
        G-->>S: ValueError rejected
        S->>L: record ERROR event
        S-->>C: tool error response (isError=true)
    end
```

## Exposed MCP Tools

| Tool | Required Args | Safety Controls |
| --- | --- | --- |
| `list_tables` | *(none)* | Lists user tables/views; hides `sqlite_*` internal objects |
| `describe_table` | `table` | Validates identifier (`^[A-Za-z_][A-Za-z0-9_]*$`) before inspecting schema |
| `preview_rows` | `table`, optional `limit` | Identifier validation + hard row cap (`1..50`) |
| `run_readonly_select` | `sql`, optional `max_rows` | Read-only URI mode + single `SELECT`/`WITH` check + blocks `INSERT`/`UPDATE`/`DELETE`/`DROP`/`ALTER`/`CREATE`/`REPLACE`/`TRUNCATE`/`ATTACH`/`DETACH`/`PRAGMA`/`VACUUM`/`REINDEX` + hard cap (`1..100`) |

## Quick Start

```bash
# Seed a demo warehouse DB and start the stdio MCP server
python3 -m mcp_warehouse.server --db /tmp/demo_wh.db --audit-log /tmp/mcp_audit.jsonl --init-demo

# Run unit & protocol lifecycle tests
python3 -m unittest discover -s tests -v
```

## Example JSON-RPC Tool Responses

```json
{"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "{\"tables\": [{\"name\": \"fact_orders\", \"type\": \"table\"}]}"}], "isError": false}}
{"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "{\"columns\": [\"customer_tier\", \"gross_amount\"], \"rows\": [{\"customer_tier\": \"enterprise\", \"gross_amount\": 1200.0}, {\"customer_tier\": \"pro\", \"gross_amount\": 395.0}, {\"customer_tier\": \"standard\", \"gross_amount\": 149.5}], \"row_count\": 3, \"capped_at\": 3}"}], "isError": false}}
{"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "Only SELECT or WITH read-only queries are allowed."}], "isError": true}}
```

## Connecting to an MCP Client

Configure your MCP client to spawn over stdio:

```json
{
  "mcpServers": {
    "warehouse-readonly": {
      "command": "python3",
      "args": ["-m", "mcp_warehouse.server", "--db", "/path/to/warehouse.db", "--audit-log", "/path/to/audit.jsonl"]
    }
  }
}
```

## Repository Structure

```text
mcp-warehouse-tool-server/
├── .github/workflows/ci.yml      # GitHub Actions CI
├── mcp_warehouse/
│   └── server.py                 # JSON-RPC 2.0 MCP server, SQL guard, demo seeder, audit log
├── tests/test_server.py          # Guardrail & MCP lifecycle tests
├── LICENSE
└── pyproject.toml
```

## Author & License

MIT License — **Taha Shaik** ([LinkedIn](https://www.linkedin.com/in/shaiktaha) · [GitHub](https://github.com/ShaikTaha1))

## Production Hygiene (`v1.0.0`)

- [`Dockerfile`](Dockerfile) · [`docs/ADR-001.md`](docs/ADR-001.md) · [`SECURITY.md`](SECURITY.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Python `3.11` / `3.12` / `3.13` GitHub Actions matrix CI
