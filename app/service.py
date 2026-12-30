"""问答流水线：生成 -> 安全校验 -> 沙箱执行 -> 图表/解释，含纠错重试与轨迹。"""
from __future__ import annotations

from dataclasses import dataclass, field

from .chart import recommend_chart
from .config import Config
from .executor import ExecutionError, execute_readonly
from .explain import explain_sql
from .generator import GenerationError, make_generator
from .history import HistoryStore
from .safety import validate_sql
from .schema import Schema, introspect
from .seed import ensure_demo_db


@dataclass
class AskResult:
    ok: bool
    question: str
    status: str                     # ok | blocked | error
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    chart: dict | None = None
    explanation: str | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    attempts: int = 0
    elapsed_ms: float | None = None
    generator: str = "mock"
    trace: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "ok", "question", "status", "sql", "columns", "rows", "chart",
            "explanation", "error", "warnings", "attempts", "elapsed_ms",
            "generator", "trace")}


class AnalyticsService:
    def __init__(self, config: Config | None = None, generator=None):
        self.config = config or Config.from_env()
        ensure_demo_db(self.config.db_path)
        self.schema: Schema = introspect(self.config.db_path)
        self.generator = generator or make_generator(self.config)
        self.history = HistoryStore(self.config.history_path)

    def ask(self, question: str, *, record: bool = True) -> AskResult:
        question = (question or "").strip()
        trace: list[dict] = []
        if not question:
            return AskResult(False, question, "error", error="问题不能为空",
                             generator=self.generator.name)
        feedback: str | None = None
        previous_sql: str | None = None
        last_error = "未知错误"
        for attempt in range(1, self.config.max_attempts + 1):
            try:
                sql = self.generator.generate(
                    question, self.schema, feedback=feedback,
                    previous_sql=previous_sql)
            except GenerationError as exc:
                trace.append({"attempt": attempt, "stage": "generate",
                              "error": str(exc)})
                result = AskResult(False, question, "error", error=str(exc),
                                   attempts=attempt, generator=self.generator.name,
                                   trace=trace)
                self._record(result, record)
                return result
            trace.append({"attempt": attempt, "stage": "generate", "sql": sql})

            verdict = validate_sql(sql, self.schema,
                                   default_limit=self.config.default_limit,
                                   max_limit=self.config.max_rows)
            if not verdict.ok:
                msg = "；".join(verdict.errors)
                trace.append({"attempt": attempt, "stage": "validate",
                              "error": msg, "terminal": verdict.terminal})
                if verdict.terminal:
                    result = AskResult(False, question, "blocked", sql=sql,
                                       error=f"安全校验拦截：{msg}",
                                       attempts=attempt,
                                       generator=self.generator.name, trace=trace)
                    self._record(result, record)
                    return result
                feedback, previous_sql, last_error = msg, sql, msg
                continue

            try:
                qr = execute_readonly(
                    self.config.db_path, verdict.sql,
                    max_rows=self.config.max_rows,
                    max_columns=self.config.max_columns,
                    timeout_s=self.config.query_timeout_s)
            except ExecutionError as exc:
                trace.append({"attempt": attempt, "stage": "execute",
                              "error": str(exc)})
                feedback, previous_sql, last_error = str(exc), sql, str(exc)
                continue

            trace.append({"attempt": attempt, "stage": "execute",
                          "row_count": len(qr.rows),
                          "elapsed_ms": round(qr.elapsed_ms, 2)})
            result = AskResult(
                True, question, "ok", sql=verdict.sql, columns=qr.columns,
                rows=qr.rows, chart=recommend_chart(qr.columns, qr.rows),
                explanation=explain_sql(verdict.sql),
                warnings=verdict.warnings, attempts=attempt,
                elapsed_ms=round(qr.elapsed_ms, 2),
                generator=self.generator.name, trace=trace)
            self._record(result, record)
            return result

        result = AskResult(False, question, "error", sql=previous_sql,
                           error=f"重试 {self.config.max_attempts} 次后仍失败：{last_error}",
                           attempts=self.config.max_attempts,
                           generator=self.generator.name, trace=trace)
        self._record(result, record)
        return result

    def _record(self, result: AskResult, enabled: bool) -> None:
        if not enabled:
            return
        self.history.record(
            question=result.question, sql=result.sql, status=result.status,
            generator=result.generator, attempts=result.attempts,
            row_count=len(result.rows) if result.ok else None,
            elapsed_ms=result.elapsed_ms, error=result.error)
