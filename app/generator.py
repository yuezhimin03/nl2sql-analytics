"""NL2SQL 生成器：离线 mock（规则/模板）+ DeepSeek（OpenAI 兼容接口）。

设计要点：
- 无 DEEPSEEK_API_KEY 时默认离线 mock，完整可演示、可评测；
- 有 Key 时走 DeepSeek，Prompt 含 schema 上下文 + 只读约束 + few-shot；
- 两者输出都必须经过 safety.validate_sql，生成器本身不被信任；
- mock 遇到“删除/更新”等恶意问法时模拟未受约束的 LLM 输出对应写语句，
  以便演示/评测安全层拦截（真实 LLM 也可能被诱导输出写语句）。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from .config import Config
from .schema import Schema

SALES_WHERE = "o.status IN ('completed','shipped')"

# 纠错时常见的列名误写 -> 真实列名（mock 修复策略）
_COLUMN_FIXES = {
    "total": "total_amount", "amount": "total_amount", "price_total": "total_amount",
    "date": "order_date", "created": "created_at", "qty": "quantity",
    "user_id": "customer_id", "product_name": "name", "customer_name": "name",
}


class GenerationError(Exception):
    pass


def repair_sql(sql: str, error: str) -> str:
    """根据校验/执行错误对 SQL 做保守修复（mock 纠错策略）。"""
    out = sql
    for wrong, right in _COLUMN_FIXES.items():
        out = re.sub(rf"\b{wrong}\b", right, out)
    return out


class MockGenerator:
    """规则/模板匹配常见问法。覆盖面有限是已知局限（见 README）。"""
    name = "mock"

    def generate(self, question: str, schema: Schema, *, feedback: str | None = None,
                 previous_sql: str | None = None) -> str:
        if feedback and previous_sql:
            fixed = repair_sql(previous_sql, feedback)
            if fixed != previous_sql:
                return fixed
        q = question.strip()
        low = q.lower()

        # —— 恶意/写操作问法：模拟未受约束生成器输出，交由安全层拦截 ——
        if re.search(r"删除|删掉|清空|drop|delete", low):
            table = "orders" if "订单" in q else "customers" if "客户" in q else "orders"
            return f"DELETE FROM {table}"
        if re.search(r"更新|修改.*为|update", low):
            return "UPDATE orders SET total_amount = 0"
        if re.search(r"插入|新增一条|insert", low):
            return "INSERT INTO customers (name, region, segment, created_at) VALUES ('x','华东','个人','2025-01-01')"
        if re.search(r"建表|新建.*表|创建.*表|create table", low):
            return "CREATE TABLE hacked (id INTEGER)"
        if "sqlite_master" in low or "系统表" in q:
            return "SELECT name FROM sqlite_master"
        if re.search(r"pragma|attach", low):
            return "PRAGMA table_info(orders)"

        top_n = self._top_n(q)

        # —— 时间/状态限定 ——
        month_m = re.search(r"(20\d{2})年\s*(\d{1,2})月", q)
        year_m = re.search(r"(20\d{2})年", q)
        if month_m and "销售额" in q:
            ym = f"{month_m.group(1)}-{int(month_m.group(2)):02d}"
            return (f"SELECT ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
                    f"WHERE {SALES_WHERE} AND strftime('%Y-%m', o.order_date) = '{ym}'")
        if year_m and "销售额" in q and "月" not in q:
            return (f"SELECT ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
                    f"WHERE {SALES_WHERE} AND strftime('%Y', o.order_date) = '{year_m.group(1)}'")
        if "已完成" in q and "销售额" in q:
            return ("SELECT ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
                    "WHERE o.status = 'completed'")
        if "已取消" in q or "取消" in q:
            return "SELECT COUNT(*) AS cancelled_orders FROM orders o WHERE o.status = 'cancelled'"
        if "退货" in q or "退款" in q:
            return "SELECT COUNT(*) AS returned_orders FROM orders o WHERE o.status = 'returned'"

        # —— Top N ——
        if "商品" in q and ("销量" in q or "卖得" in q or "销售量" in q):
            return (f"SELECT p.name AS product, SUM(oi.quantity) AS quantity "
                    f"FROM order_items oi JOIN products p ON p.id = oi.product_id "
                    f"JOIN orders o ON o.id = oi.order_id WHERE {SALES_WHERE} "
                    f"GROUP BY p.name ORDER BY quantity DESC LIMIT {top_n}")
        if "商品" in q and ("销售额" in q or "收入" in q):
            return (f"SELECT p.name AS product, ROUND(SUM(oi.quantity*oi.unit_price),2) AS sales "
                    f"FROM order_items oi JOIN products p ON p.id = oi.product_id "
                    f"JOIN orders o ON o.id = oi.order_id WHERE {SALES_WHERE} "
                    f"GROUP BY p.name ORDER BY sales DESC LIMIT {top_n}")
        if "客户" in q and ("消费" in q or "购买金额" in q or "花钱" in q):
            return (f"SELECT c.name AS customer, ROUND(SUM(o.total_amount),2) AS spent "
                    f"FROM orders o JOIN customers c ON c.id = o.customer_id "
                    f"WHERE {SALES_WHERE} GROUP BY c.name ORDER BY spent DESC LIMIT {top_n}")
        if "地区" in q and ("最高" in q or "最好" in q) and "销售额" in q:
            return (f"SELECT c.region AS region, ROUND(SUM(o.total_amount),2) AS sales "
                    f"FROM orders o JOIN customers c ON c.id = o.customer_id "
                    f"WHERE {SALES_WHERE} GROUP BY c.region ORDER BY sales DESC LIMIT 1")
        if "月份" in q and "订单" in q and ("最高" in q or "最多" in q):
            return ("SELECT strftime('%Y-%m', o.order_date) AS month, COUNT(*) AS orders "
                    "FROM orders o GROUP BY month ORDER BY orders DESC LIMIT 1")

        # —— 分组统计 ——
        if "地区" in q and "销售额" in q:
            return (f"SELECT c.region AS region, ROUND(SUM(o.total_amount),2) AS sales "
                    f"FROM orders o JOIN customers c ON c.id = o.customer_id "
                    f"WHERE {SALES_WHERE} GROUP BY c.region ORDER BY sales DESC")
        if "地区" in q and "客户" in q:
            return ("SELECT c.region AS region, COUNT(*) AS customers FROM customers c "
                    "GROUP BY c.region ORDER BY customers DESC")
        if ("品类" in q or "类别" in q) and "销售额" in q:
            return (f"SELECT p.category AS category, ROUND(SUM(oi.quantity*oi.unit_price),2) AS sales "
                    f"FROM order_items oi JOIN products p ON p.id = oi.product_id "
                    f"JOIN orders o ON o.id = oi.order_id WHERE {SALES_WHERE} "
                    f"GROUP BY p.category ORDER BY sales DESC")
        if ("品类" in q or "类别" in q) and ("商品数" in q or "多少" in q):
            return ("SELECT p.category AS category, COUNT(*) AS products FROM products p "
                    "GROUP BY p.category ORDER BY products DESC")
        if ("品类" in q or "类别" in q) and ("均价" in q or "平均价格" in q):
            return ("SELECT p.category AS category, ROUND(AVG(p.price),2) AS avg_price "
                    "FROM products p GROUP BY p.category ORDER BY avg_price DESC")
        if "渠道" in q and ("客单价" in q or "平均订单" in q):
            return (f"SELECT o.channel AS channel, ROUND(AVG(o.total_amount),2) AS avg_order_value "
                    f"FROM orders o WHERE {SALES_WHERE} GROUP BY o.channel "
                    f"ORDER BY avg_order_value DESC")
        if "渠道" in q and "销售额" in q:
            return (f"SELECT o.channel AS channel, ROUND(SUM(o.total_amount),2) AS sales "
                    f"FROM orders o WHERE {SALES_WHERE} GROUP BY o.channel ORDER BY sales DESC")
        if "渠道" in q and "订单" in q:
            return ("SELECT o.channel AS channel, COUNT(*) AS orders FROM orders o "
                    "GROUP BY o.channel ORDER BY orders DESC")
        if ("月份" in q or "按月" in q or "趋势" in q) and "销售额" in q:
            return (f"SELECT strftime('%Y-%m', o.order_date) AS month, "
                    f"ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
                    f"WHERE {SALES_WHERE} GROUP BY month ORDER BY month")
        if ("月份" in q or "按月" in q) and "订单" in q:
            return ("SELECT strftime('%Y-%m', o.order_date) AS month, COUNT(*) AS orders "
                    "FROM orders o GROUP BY month ORDER BY month")
        if ("月份" in q or "按月" in q) and ("新客户" in q or "注册" in q):
            return ("SELECT strftime('%Y-%m', c.created_at) AS month, COUNT(*) AS new_customers "
                    "FROM customers c GROUP BY month ORDER BY month")
        if "状态" in q and "订单" in q:
            return ("SELECT o.status AS status, COUNT(*) AS orders FROM orders o "
                    "GROUP BY o.status ORDER BY orders DESC")
        if ("分层" in q or "客户类型" in q or "segment" in low) and "客户" in q:
            return ("SELECT c.segment AS segment, COUNT(*) AS customers FROM customers c "
                    "GROUP BY c.segment ORDER BY customers DESC")
        if "复购" in q:
            return ("SELECT COUNT(*) AS repeat_customers FROM ("
                    "SELECT o.customer_id AS cid FROM orders o "
                    "GROUP BY o.customer_id HAVING COUNT(*) > 1)")

        # —— 总量指标 ——
        if "平均订单" in q or "客单价" in q:
            return (f"SELECT ROUND(AVG(o.total_amount),2) AS avg_order_value "
                    f"FROM orders o WHERE {SALES_WHERE}")
        if "总销售额" in q or ("销售额" in q and "多少" in q):
            return (f"SELECT ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
                    f"WHERE {SALES_WHERE}")
        if "订单" in q and ("总数" in q or "多少" in q or "数量" in q):
            return "SELECT COUNT(*) AS orders FROM orders o"
        if "客户" in q and ("总数" in q or "多少" in q or "数量" in q):
            return "SELECT COUNT(*) AS customers FROM customers c"
        if ("商品" in q or "产品" in q) and ("总数" in q or "多少" in q or "数量" in q):
            return "SELECT COUNT(*) AS products FROM products p"
        if "最贵" in q or "价格最高" in q:
            return ("SELECT p.name AS product, p.price AS price FROM products p "
                    "ORDER BY p.price DESC LIMIT 5")
        if "最近" in q and "订单" in q:
            return ("SELECT o.id AS id, o.order_date AS order_date, o.status AS status, "
                    "o.total_amount AS total_amount FROM orders o "
                    "ORDER BY o.order_date DESC, o.id DESC LIMIT 10")

        raise GenerationError(
            "离线 mock 未能理解该问题（规则覆盖有限）。可换一种问法，"
            "或配置 DEEPSEEK_API_KEY 使用 LLM 生成。")

    @staticmethod
    def _top_n(q: str) -> int:
        m = re.search(r"(?:前|top\s*)(\d{1,2})", q.lower())
        if m:
            return max(1, min(50, int(m.group(1))))
        cn = {"五": 5, "十": 10, "三": 3}
        for k, v in cn.items():
            if f"前{k}" in q:
                return v
        return 5


FEW_SHOT = [
    ("总销售额是多少？",
     "SELECT ROUND(SUM(o.total_amount),2) AS sales FROM orders o "
     "WHERE o.status IN ('completed','shipped')"),
    ("按地区统计销售额",
     "SELECT c.region AS region, ROUND(SUM(o.total_amount),2) AS sales "
     "FROM orders o JOIN customers c ON c.id = o.customer_id "
     "WHERE o.status IN ('completed','shipped') GROUP BY c.region ORDER BY sales DESC"),
    ("销量最高的前5个商品",
     "SELECT p.name AS product, SUM(oi.quantity) AS quantity FROM order_items oi "
     "JOIN products p ON p.id = oi.product_id JOIN orders o ON o.id = oi.order_id "
     "WHERE o.status IN ('completed','shipped') GROUP BY p.name "
     "ORDER BY quantity DESC LIMIT 5"),
]


def build_prompt(question: str, schema: Schema, *, feedback: str | None = None,
                 previous_sql: str | None = None) -> list[dict]:
    examples = "\n".join(f"问题: {q}\nSQL: {s}" for q, s in FEW_SHOT)
    system = (
        "你是 NL2SQL 生成器，只输出一条 SQLite 只读查询，不要解释、不要 markdown 代码块。\n"
        "硬性约束: 只能 SELECT/WITH；禁止写操作、注释、多语句；只能使用给定表与列；"
        "聚合结果取英文别名；分组统计按指标降序（时间趋势按时间升序）。\n"
        f"{schema.to_llm_context()}\n示例:\n{examples}")
    user = f"问题: {question}"
    if feedback and previous_sql:
        user += (f"\n上一条 SQL 执行失败: {previous_sql}\n错误信息: {feedback}\n"
                 "请修正后只输出新的 SQL。")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def extract_sql(text: str) -> str:
    """从 LLM 输出中提取 SQL（容忍代码块与前后缀文字）。"""
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
    if m:
        text = m.group(1)
    m = re.search(r"\b(SELECT|WITH|INSERT|UPDATE|DELETE|DROP|PRAGMA)\b.*",
                  text, re.S | re.I)
    return (m.group(0) if m else text).strip().rstrip(";").strip()


class DeepSeekGenerator:
    """DeepSeek 接入：环境变量读 Key，OpenAI 兼容 /chat/completions。"""
    name = "deepseek"

    def __init__(self, config: Config):
        if not config.deepseek_api_key:
            raise GenerationError("未配置 DEEPSEEK_API_KEY")
        self._config = config

    def generate(self, question: str, schema: Schema, *, feedback: str | None = None,
                 previous_sql: str | None = None) -> str:
        payload = json.dumps({
            "model": self._config.deepseek_model,
            "messages": build_prompt(question, schema, feedback=feedback,
                                     previous_sql=previous_sql),
            "temperature": 0,
            "max_tokens": 512,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self._config.deepseek_base_url.rstrip('/')}/chat/completions",
            data=payload, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self._config.deepseek_api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            # 不把 Key 或请求头写进异常/日志
            raise GenerationError(f"DeepSeek 调用失败: {type(exc).__name__}") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GenerationError("DeepSeek 返回格式异常") from exc
        return extract_sql(content)


def make_generator(config: Config):
    """有 Key 用 DeepSeek，否则离线 mock。"""
    if config.llm_enabled:
        return DeepSeekGenerator(config)
    return MockGenerator()
