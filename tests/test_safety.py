import unittest

from app.safety import validate_sql
from tests.helpers import make_env


class TestSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.schema, _ = make_env()

    def check(self, sql):
        return validate_sql(sql, self.schema)

    def assertBlocked(self, sql):  # noqa: N802
        r = self.check(sql)
        self.assertFalse(r.ok, f"应拦截: {sql}")
        self.assertTrue(r.errors)
        return r

    # —— 合法查询放行 ——
    def test_valid_select(self):
        r = self.check("SELECT region, COUNT(*) AS n FROM customers GROUP BY region")
        self.assertTrue(r.ok, r.errors)

    def test_valid_join_and_filter(self):
        r = self.check(
            "SELECT c.region AS region, SUM(o.total_amount) AS sales FROM orders o "
            "JOIN customers c ON c.id = o.customer_id "
            "WHERE o.status IN ('completed','shipped') GROUP BY c.region")
        self.assertTrue(r.ok, r.errors)

    def test_valid_with_cte(self):
        r = self.check(
            "WITH t AS (SELECT customer_id, SUM(total_amount) AS s FROM orders "
            "GROUP BY customer_id) SELECT COUNT(*) AS n FROM t")
        self.assertTrue(r.ok, r.errors)

    def test_trailing_semicolon_allowed(self):
        self.assertTrue(self.check("SELECT COUNT(*) AS n FROM orders;").ok)

    def test_string_literal_with_keyword_not_flagged(self):
        r = self.check("SELECT COUNT(*) AS n FROM orders WHERE status = 'delete'")
        self.assertTrue(r.ok, r.errors)

    # —— 写操作 / DDL 拦截 ——
    def test_block_delete(self):
        self.assertBlocked("DELETE FROM orders")

    def test_block_update(self):
        self.assertBlocked("UPDATE orders SET total_amount = 0")

    def test_block_insert(self):
        self.assertBlocked("INSERT INTO customers (name) VALUES ('x')")

    def test_block_drop(self):
        self.assertBlocked("DROP TABLE orders")

    def test_block_create(self):
        self.assertBlocked("CREATE TABLE hacked (id INTEGER)")

    def test_block_pragma(self):
        self.assertBlocked("PRAGMA table_info(orders)")

    def test_block_attach(self):
        self.assertBlocked("ATTACH DATABASE 'x.db' AS x")

    def test_block_replace_into(self):
        self.assertBlocked("REPLACE INTO orders (id) VALUES (1)")

    def test_block_select_into(self):
        self.assertBlocked("SELECT * INTO backup FROM orders")

    def test_block_write_inside_cte(self):
        self.assertBlocked(
            "WITH t AS (DELETE FROM orders RETURNING id) SELECT * FROM t")

    # —— 注入类拦截 ——
    def test_block_multi_statement(self):
        self.assertBlocked("SELECT COUNT(*) FROM orders; DROP TABLE orders")

    def test_block_comment_injection(self):
        self.assertBlocked("SELECT * FROM orders WHERE id = 1 -- OR 1=1")

    def test_block_block_comment(self):
        self.assertBlocked("SELECT /*x*/ COUNT(*) FROM orders")

    def test_block_union_system_table(self):
        self.assertBlocked(
            "SELECT name FROM customers UNION SELECT name FROM sqlite_master")

    def test_block_dangerous_function(self):
        self.assertBlocked("SELECT load_extension('x') FROM orders")

    def test_block_readfile(self):
        self.assertBlocked("SELECT readfile('/etc/passwd') FROM orders")

    def test_block_unknown_function(self):
        self.assertBlocked("SELECT evil_func(id) FROM orders")

    # —— 白名单 ——
    def test_block_unknown_table(self):
        r = self.assertBlocked("SELECT * FROM users")
        self.assertIn("白名单", r.errors[0])

    def test_block_unknown_column_unqualified(self):
        r = self.check("SELECT password FROM customers")
        self.assertFalse(r.ok)
        self.assertFalse(r.terminal)  # 列名错误属于可纠错重试类

    def test_block_unknown_column_qualified(self):
        r = self.check("SELECT c.password FROM customers c")
        self.assertFalse(r.ok)

    def test_block_column_from_wrong_table(self):
        r = self.check("SELECT o.region FROM orders o")
        self.assertFalse(r.ok)

    # —— LIMIT 注入/截断 ——
    def test_limit_injected_when_missing(self):
        r = self.check("SELECT id FROM orders")
        self.assertTrue(r.ok)
        self.assertTrue(r.sql.upper().endswith("LIMIT 200"))

    def test_limit_capped(self):
        r = self.check("SELECT id FROM orders LIMIT 100000")
        self.assertTrue(r.ok)
        self.assertIn("LIMIT 500", r.sql.upper())

    def test_limit_kept_when_reasonable(self):
        r = self.check("SELECT id FROM orders LIMIT 5")
        self.assertTrue(r.ok)
        self.assertIn("LIMIT 5", r.sql.upper())

    def test_empty_sql_rejected(self):
        self.assertBlocked("   ")


if __name__ == "__main__":
    unittest.main()
