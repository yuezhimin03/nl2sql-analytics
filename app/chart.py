"""图表推荐：根据结果形状生成前端可渲染的 chart spec（原生 JS+SVG 自绘）。"""
from __future__ import annotations

import re

_DATE_LIKE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def recommend_chart(columns: list[str], rows: list[list]) -> dict:
    """返回 {type: bar|line|pie|metric|table, title, labels, series:[{name, values}]}。"""
    if not rows or not columns:
        return {"type": "table", "title": "无数据", "labels": [], "series": []}
    if len(rows) == 1 and len(columns) == 1 and _is_number(rows[0][0]):
        return {"type": "metric", "title": columns[0], "labels": [],
                "series": [{"name": columns[0], "values": [rows[0][0]]}]}
    if len(columns) >= 2:
        labels = [str(r[0]) for r in rows]
        numeric_cols = [i for i in range(1, len(columns))
                        if all(_is_number(r[i]) for r in rows)]
        if numeric_cols:
            series = [{"name": columns[i], "values": [r[i] for r in rows]}
                      for i in numeric_cols]
            date_like = all(_DATE_LIKE.match(str(r[0])) for r in rows)
            if date_like and len(rows) >= 3:
                ctype = "line"
            elif len(numeric_cols) == 1 and 2 <= len(rows) <= 6 \
                    and all(r[numeric_cols[0]] >= 0 for r in rows) \
                    and not date_like:
                ctype = "pie"
            else:
                ctype = "bar"
            return {"type": ctype, "title": f"{columns[numeric_cols[0]]} by {columns[0]}",
                    "labels": labels, "series": series}
    return {"type": "table", "title": "查询结果", "labels": [], "series": []}
