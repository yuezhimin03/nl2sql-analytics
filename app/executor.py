"""执行沙箱：只读连接 + authorizer 第二道防线 + 超时 + 行列上限 + 耗时统计。"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

# authorizer 仅放行的动作；其余（INSERT/UPDATE/DELETE/DDL/PRAGMA/ATTACH 等）一律拒绝
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_TRANSACTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", -1),
}


class ExecutionError(Exception):
    pass


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    elapsed_ms: float
    truncated_rows: bool = False
    truncated_columns: bool = False

    def to_dict(self) -> dict:
        return {"columns": self.columns, "rows": self.rows,
                "row_count": len(self.rows), "elapsed_ms": round(self.elapsed_ms, 2),
                "truncated_rows": self.truncated_rows,
                "truncated_columns": self.truncated_columns}


def _authorizer(action, p1, p2, db_name, trigger):
    if action in _ALLOWED_ACTIONS:
        # 即使是 READ，也拒绝读取系统表
        if action == sqlite3.SQLITE_READ and p1 and str(p1).startswith("sqlite_"):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def execute_readonly(db_path: str | Path, sql: str, *, max_rows: int = 500,
                     max_columns: int = 20, timeout_s: float = 3.0) -> QueryResult:
    """在只读连接上执行已通过校验的 SQL。

    纵深防御：URI mode=ro（文件层只读）+ set_authorizer（语句层拒绝写动作）
    + progress handler 超时中断 + 结果行/列截断。
    """
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    deadline = time.monotonic() + timeout_s
    try:
        conn.set_authorizer(_authorizer)
        # 每执行约 1000 条 VM 指令回调一次，超时返回非 0 中断查询
        conn.set_progress_handler(
            lambda: 1 if time.monotonic() > deadline else 0, 1000)
        start = time.perf_counter()
        try:
            cur = conn.execute(sql)
            columns = [d[0] for d in (cur.description or [])]
            fetched = cur.fetchmany(max_rows + 1)
        except sqlite3.Error as exc:
            raise ExecutionError(str(exc)) from exc
        elapsed = (time.perf_counter() - start) * 1000
    finally:
        conn.close()

    truncated_rows = len(fetched) > max_rows
    fetched = fetched[:max_rows]
    truncated_cols = len(columns) > max_columns
    columns = columns[:max_columns]
    rows = [[_jsonable(v) for v in row[:max_columns]] for row in fetched]
    return QueryResult(columns=columns, rows=rows, elapsed_ms=elapsed,
                       truncated_rows=truncated_rows, truncated_columns=truncated_cols)


def _jsonable(v):
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, (bytes, bytearray)):
        return "<binary>"
    return v
