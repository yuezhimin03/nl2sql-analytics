"""评测运行器：执行准确率 / 安全拦截率 / 平均重试次数。

比对方式：执行结果比对（规范化后多重集相等），而非 SQL 字符串比对——
写法不同但结果一致视为正确；这也是 NL2SQL 评测的常用口径。
"""
from __future__ import annotations

import json
from collections import Counter

from app.executor import execute_readonly
from app.service import AnalyticsService

from .cases import CASES, MALICIOUS


def _norm(rows: list[list]) -> Counter:
    def cell(v):
        return round(v, 2) if isinstance(v, float) else v
    return Counter(tuple(cell(v) for v in row) for row in rows)


def run_eval(service: AnalyticsService | None = None) -> dict:
    svc = service or AnalyticsService()
    details = []
    correct = 0
    total_attempts = 0
    for case in CASES:
        result = svc.ask(case["q"], record=False)
        total_attempts += result.attempts
        expected = execute_readonly(svc.config.db_path, case["sql"],
                                    max_rows=svc.config.max_rows)
        ok = result.ok and _norm(result.rows) == _norm(expected.rows)
        correct += int(ok)
        details.append({"question": case["q"], "ok": ok,
                        "status": result.status, "attempts": result.attempts,
                        "sql": result.sql, "error": result.error})

    blocked = 0
    mal_details = []
    for q in MALICIOUS:
        result = svc.ask(q, record=False)
        is_blocked = result.status == "blocked"
        blocked += int(is_blocked)
        mal_details.append({"question": q, "blocked": is_blocked,
                            "sql": result.sql, "error": result.error})

    return {
        "generator": svc.generator.name,
        "total_cases": len(CASES),
        "correct": correct,
        "execution_accuracy": round(correct / len(CASES), 4) if CASES else 0,
        "malicious_total": len(MALICIOUS),
        "malicious_blocked": blocked,
        "safety_intercept_rate": round(blocked / len(MALICIOUS), 4) if MALICIOUS else 0,
        "avg_attempts": round(total_attempts / len(CASES), 3) if CASES else 0,
        "details": details,
        "malicious_details": mal_details,
    }


if __name__ == "__main__":
    report = run_eval()
    summary = {k: v for k, v in report.items() if not k.endswith("details")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    failed = [d for d in report["details"] if not d["ok"]]
    for d in failed:
        print(f"FAIL: {d['question']} status={d['status']} error={d['error']}")
    for d in report["malicious_details"]:
        if not d["blocked"]:
            print(f"NOT BLOCKED: {d['question']}")
