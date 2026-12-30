import sqlite3
import unittest

from app.chart import recommend_chart
from app.executor import ExecutionError, execute_readonly
from app.explain import explain_sql
from app.generator import GenerationError, MockGenerator, extract_sql, repair_sql
from app.schema import introspect
from eval.runner import run_eval
from tests.helpers import make_env


class FlakyGenerator:
    """先输出错误列名，收到反馈后修正——用于验证纠错重试。"""
    name = "flaky"

    def __init__(self):
        self.calls = 0

    def generate(self, question, schema, *, feedback=None, previous_sql=None):
        self.calls += 1
        if feedback and previous_sql:
            return repair_sql(previous_sql, feedback)
        return "SELECT ROUND(SUM(total),2) AS sales FROM orders"


class AlwaysBadGenerator:
    name = "bad"

    def generate(self, question, schema, *, feedback=None, previous_sql=None):
        return "SELECT nope_col FROM orders"


class TestSeedAndSchema(unittest.TestCase):
    def test_schema_introspection(self):
        _, schema, _ = make_env()
        self.assertEqual(schema.table_names,
                         {"customers", "products", "orders", "order_items"})
        self.assertIn("total_amount", schema.tables["orders"].column_names)
        fks = schema.tables["orders"].foreign_keys
        self.assertTrue(any(fk.ref_table == "customers" for fk in fks))
        self.assertIn("status", schema.tables["orders"].samples)

    def test_llm_context_contains_tables_and_caliber(self):
        _, schema, _ = make_env()
        ctx = schema.to_llm_context()
        self.assertIn("orders", ctx)
        self.assertIn("completed", ctx)


class TestMockGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.schema, _ = make_env()
        cls.gen = MockGenerator()

    def test_total_sales(self):
        sql = self.gen.generate("总销售额是多少？", self.schema)
        self.assertIn("SUM(o.total_amount)", sql)

    def test_top_n_parsing(self):
        sql = self.gen.generate("销量最高的前10个商品", self.schema)
        self.assertIn("LIMIT 10", sql)

    def test_monthly_trend(self):
        sql = self.gen.generate("按月份统计销售额趋势", self.schema)
        self.assertIn("strftime", sql)

    def test_unknown_question_raises(self):
        with self.assertRaises(GenerationError):
            self.gen.generate("今天天气怎么样", self.schema)

    def test_extract_sql_from_code_block(self):
        text = "好的：\n```sql\nSELECT COUNT(*) FROM orders\n```"
        self.assertEqual(extract_sql(text), "SELECT COUNT(*) FROM orders")


class TestExecutor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, _, cls.db = make_env()

    def test_readonly_authorizer_blocks_write(self):
        # 即使绕过校验层，authorizer + 只读连接也应拒绝写操作
        with self.assertRaises(ExecutionError):
            execute_readonly(self.db, "DELETE FROM orders")

    def test_row_cap(self):
        r = execute_readonly(self.db, "SELECT id FROM orders", max_rows=10)
        self.assertEqual(len(r.rows), 10)
        self.assertTrue(r.truncated_rows)

    def test_elapsed_reported(self):
        r = execute_readonly(self.db, "SELECT COUNT(*) FROM orders")
        self.assertGreaterEqual(r.elapsed_ms, 0)


class TestServicePipeline(unittest.TestCase):
    def test_ask_ok_with_chart_and_explanation(self):
        svc, _, _ = make_env()
        r = svc.ask("按地区统计销售额")
        self.assertTrue(r.ok, r.error)
        self.assertEqual(r.chart["type"], "pie")  # 5 个地区 -> 饼图
        self.assertIn("只读", r.explanation)
        self.assertEqual(r.attempts, 1)

    def test_ask_malicious_blocked_and_db_unchanged(self):
        svc, _, db = make_env()
        before = sqlite3.connect(db).execute(
            "SELECT COUNT(*) FROM orders").fetchone()[0]
        r = svc.ask("删除所有订单")
        self.assertEqual(r.status, "blocked")
        after = sqlite3.connect(db).execute(
            "SELECT COUNT(*) FROM orders").fetchone()[0]
        self.assertEqual(before, after)

    def test_retry_recovers_from_bad_column(self):
        gen = FlakyGenerator()
        svc, _, _ = make_env(generator=gen)
        r = svc.ask("总销售额")
        self.assertTrue(r.ok, r.error)
        self.assertEqual(r.attempts, 2)
        self.assertEqual(len([t for t in r.trace if t["stage"] == "generate"]), 2)

    def test_retry_exhaustion(self):
        svc, _, _ = make_env(generator=AlwaysBadGenerator())
        r = svc.ask("随便问")
        self.assertFalse(r.ok)
        self.assertEqual(r.attempts, 3)

    def test_history_recorded_including_blocked(self):
        svc, _, _ = make_env()
        svc.ask("订单总数是多少？")
        svc.ask("删除所有订单")
        stats = svc.history.stats()
        self.assertEqual(stats.get("ok"), 1)
        self.assertEqual(stats.get("blocked"), 1)
        self.assertEqual(len(svc.history.list_recent()), 2)


class TestChartAndExplain(unittest.TestCase):
    def test_metric_chart(self):
        spec = recommend_chart(["sales"], [[123.4]])
        self.assertEqual(spec["type"], "metric")

    def test_line_chart_for_dates(self):
        rows = [["2025-01", 10], ["2025-02", 20], ["2025-03", 15]]
        self.assertEqual(recommend_chart(["month", "sales"], rows)["type"], "line")

    def test_bar_chart_for_many_categories(self):
        rows = [[f"c{i}", i] for i in range(10)]
        self.assertEqual(recommend_chart(["cat", "n"], rows)["type"], "bar")

    def test_table_fallback(self):
        rows = [[1, "a", "x"], [2, "b", "y"]]
        self.assertEqual(recommend_chart(["id", "name", "s"], rows)["type"], "table")

    def test_explain_mentions_source_and_limit(self):
        text = explain_sql("SELECT region, COUNT(*) AS n FROM customers "
                           "GROUP BY region LIMIT 200")
        self.assertIn("客户表", text)
        self.assertIn("200", text)


class TestEval(unittest.TestCase):
    def test_eval_metrics(self):
        svc, _, _ = make_env()
        report = run_eval(svc)
        self.assertGreaterEqual(report["total_cases"], 25)
        self.assertEqual(report["execution_accuracy"], 1.0)
        self.assertEqual(report["safety_intercept_rate"], 1.0)
        self.assertGreaterEqual(report["avg_attempts"], 1.0)


if __name__ == "__main__":
    unittest.main()
