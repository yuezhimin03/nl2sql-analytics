#!/usr/bin/env python3
"""一键跑评测：python3 scripts/run_eval.py（在项目根目录执行）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.runner import run_eval  # noqa: E402
import json  # noqa: E402

if __name__ == "__main__":
    report = run_eval()
    print(json.dumps({k: v for k, v in report.items() if not k.endswith("details")},
                     ensure_ascii=False, indent=2))
    for d in report["details"]:
        if not d["ok"]:
            print(f"FAIL: {d['question']} status={d['status']} error={d['error']}")
    for d in report["malicious_details"]:
        if not d["blocked"]:
            print(f"NOT BLOCKED: {d['question']}")
