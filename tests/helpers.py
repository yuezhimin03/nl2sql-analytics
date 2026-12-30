"""测试辅助：在临时目录构建虚构库与服务，避免污染 data/。"""
from __future__ import annotations

import tempfile
from pathlib import Path

from app.config import Config
from app.schema import introspect
from app.seed import build_demo_db
from app.service import AnalyticsService


def make_env(generator=None):
    tmp = tempfile.mkdtemp(prefix="nl2sql-test-")
    db = build_demo_db(Path(tmp) / "demo.db", n_customers=30, n_orders=200)
    config = Config(db_path=db, history_path=Path(tmp) / "history.db")
    service = AnalyticsService(config, generator=generator)
    return service, introspect(db), db
