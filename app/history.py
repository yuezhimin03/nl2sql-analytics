"""查询历史与审计：SQLite 持久化（含被安全层拦截的尝试）。"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


class HistoryStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS query_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    question TEXT NOT NULL,
                    sql TEXT,
                    status TEXT NOT NULL,
                    generator TEXT,
                    attempts INTEGER DEFAULT 1,
                    row_count INTEGER,
                    elapsed_ms REAL,
                    error TEXT
                )""")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, *, question: str, sql: str | None, status: str,
               generator: str, attempts: int, row_count: int | None = None,
               elapsed_ms: float | None = None, error: str | None = None) -> int:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO query_history"
                " (ts, question, sql, status, generator, attempts, row_count, elapsed_ms, error)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (ts, question, sql, status, generator, attempts, row_count,
                 elapsed_ms, error))
            return int(cur.lastrowid)

    def list_recent(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM query_history ORDER BY id DESC LIMIT ?",
                (max(1, min(200, limit)),)).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM query_history GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}
