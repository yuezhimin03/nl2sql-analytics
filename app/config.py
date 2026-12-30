"""配置：全部来自环境变量，代码中不存放任何密钥。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    db_path: Path = ROOT / "data" / "demo.db"
    history_path: Path = ROOT / "data" / "history.db"
    # DeepSeek（OpenAI 兼容接口）。无 Key 时自动使用离线 mock 生成器。
    deepseek_api_key: str | None = None
    deepseek_model: str = "deepseek-flash"
    deepseek_base_url: str = "https://api.deepseek.com"
    max_rows: int = 500          # 结果行数上限（LIMIT 上限）
    default_limit: int = 200     # 未写 LIMIT 时自动注入
    max_columns: int = 20
    query_timeout_s: float = 3.0
    max_attempts: int = 3        # 纠错重试上限（含首次）

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            db_path=Path(os.environ.get("NL2SQL_DB", ROOT / "data" / "demo.db")),
            history_path=Path(os.environ.get("NL2SQL_HISTORY_DB", ROOT / "data" / "history.db")),
            deepseek_api_key=os.environ.get("DEEPSEEK_API_KEY") or None,
            deepseek_model=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
            deepseek_base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )

    @property
    def llm_enabled(self) -> bool:
        return bool(self.deepseek_api_key)
