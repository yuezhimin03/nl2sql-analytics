"""可选 FastAPI 版本（需自行 pip install fastapi uvicorn）。

默认运行方式是标准库 http.server（app/server.py），零依赖；
本模块仅展示同一服务层如何挂到 FastAPI，逻辑不重复实现。
运行：uvicorn app.fastapi_app:app --port 8000
"""
from __future__ import annotations

try:
    from fastapi import FastAPI
    from pydantic import BaseModel
except ImportError as exc:  # 未安装时给出明确提示，不影响主路径
    raise SystemExit(
        "未安装 fastapi，请先 pip install fastapi uvicorn，"
        "或直接使用零依赖版：python3 -m app.server") from exc

from .service import AnalyticsService

app = FastAPI(title="NL2SQL Analytics（个人项目，示例数据为虚构数据）")
_service = AnalyticsService()


class AskRequest(BaseModel):
    question: str


@app.get("/api/health")
def health():
    return {"status": "ok", "generator": _service.generator.name}


@app.get("/api/schema")
def schema():
    return _service.schema.to_dict()


@app.post("/api/ask")
def ask(req: AskRequest):
    return _service.ask(req.question).to_dict()


@app.get("/api/history")
def history():
    return {"history": _service.history.list_recent(50),
            "stats": _service.history.stats()}
