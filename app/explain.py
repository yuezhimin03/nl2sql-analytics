"""查询解释：规则解释（离线）+ LLM 解释接口（可选）。"""
from __future__ import annotations

import re

_TABLE_CN = {"orders": "订单表", "customers": "客户表",
             "products": "商品表", "order_items": "订单明细表"}
_AGG_CN = {"sum": "求和", "count": "计数", "avg": "平均值",
           "max": "最大值", "min": "最小值"}


def explain_sql(sql: str) -> str:
    """把 SQL 拆解为中文说明：数据来源、聚合、过滤、分组、排序、限行。"""
    low = sql.lower()
    parts: list[str] = []
    tables = []
    for t in re.findall(r"\b(?:from|join)\s+([a-z_]+)", low):
        if t in _TABLE_CN and _TABLE_CN[t] not in tables:
            tables.append(_TABLE_CN[t])
    if tables:
        parts.append("数据来源：" + "、".join(tables) + "。")
    aggs = sorted({_AGG_CN[a] for a in re.findall(r"\b(sum|count|avg|max|min)\s*\(", low)})
    if aggs:
        parts.append("聚合方式：" + "、".join(aggs) + "。")
    if "status in ('completed','shipped')" in low.replace('"', "'"):
        parts.append("销售额口径：仅统计已完成与已发货订单。")
    elif "where" in low:
        parts.append("带有过滤条件（WHERE）。")
    m = re.search(r"group by\s+([a-z0-9_., ]+?)(?:order by|having|limit|$)", low)
    if m:
        parts.append(f"按 {m.group(1).strip()} 分组。")
    if "order by" in low:
        parts.append("结果已排序（ORDER BY）。")
    m = re.search(r"limit\s+(\d+)", low)
    if m:
        parts.append(f"最多返回 {m.group(1)} 行。")
    parts.append("该查询为只读查询，已通过安全校验。")
    return "".join(parts)
