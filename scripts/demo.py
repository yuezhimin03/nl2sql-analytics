#!/usr/bin/env python3
"""命令行演示：python3 scripts/demo.py "按地区统计销售额"（无参数跑内置示例）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.service import AnalyticsService  # noqa: E402

if __name__ == "__main__":
    svc = AnalyticsService()
    questions = sys.argv[1:] or ["按地区统计销售额", "销量最高的前5个商品", "删除所有订单"]
    for q in questions:
        r = svc.ask(q)
        print(f"\n问题: {q}\n状态: {r.status}  生成器: {r.generator}  尝试: {r.attempts}")
        if r.sql:
            print(f"SQL: {r.sql}")
        if r.ok:
            print(f"列: {r.columns}")
            for row in r.rows[:10]:
                print(" ", row)
            print(f"解释: {r.explanation}")
        else:
            print(f"错误: {r.error}")
