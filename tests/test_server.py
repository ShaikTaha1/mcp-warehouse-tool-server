import json
import tempfile
import unittest
from pathlib import Path

from mcp_warehouse.server import WarehouseMCPServer, init_demo_db, validate_readonly_sql


class TestMcpWarehouseServer(unittest.TestCase):
    def test_sql_guard_blocks_writes_and_multistatement(self) -> None:
        with self.assertRaises(ValueError):
            validate_readonly_sql("DROP TABLE fact_orders")
        with self.assertRaises(ValueError):
            validate_readonly_sql("SELECT * FROM fact_orders; DELETE FROM fact_orders")
        with self.assertRaises(ValueError):
            validate_readonly_sql("ATTACH DATABASE '/tmp/x.db' AS x")
        self.assertEqual(validate_readonly_sql("SELECT 1;"), "SELECT 1")

    def test_protocol_lifecycle_and_readonly_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "wh.db"
            audit = Path(tmp) / "audit.jsonl"
            init_demo_db(db)
            server = WarehouseMCPServer(db, audit_log=audit)

            init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert init_resp is not None
            self.assertIn("tools", init_resp["result"]["capabilities"])

            list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            assert list_resp is not None
            names = {t["name"] for t in list_resp["result"]["tools"]}
            self.assertEqual(names, {"list_tables", "describe_table", "preview_rows", "run_readonly_select"})

            ok_resp = server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "run_readonly_select", "arguments": {"sql": "SELECT customer_tier, gross_amount FROM fact_orders ORDER BY gross_amount DESC", "max_rows": 2}},
                }
            )
            assert ok_resp is not None
            self.assertFalse(ok_resp["result"]["isError"])
            data = json.loads(ok_resp["result"]["content"][0]["text"])
            self.assertEqual(data["row_count"], 2)
            self.assertEqual(data["rows"][0]["customer_tier"], "enterprise")

            bad_resp = server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "run_readonly_select", "arguments": {"sql": "DELETE FROM fact_orders"}},
                }
            )
            assert bad_resp is not None
            self.assertTrue(bad_resp["result"]["isError"])
            self.assertTrue(audit.is_file())


if __name__ == "__main__":
    unittest.main()
