"""Web 服务：Python 标准库 http.server，零依赖可跑。

路由：
  GET  /              前端页面
  GET  /static/*      静态资源
  GET  /api/health    健康检查（含生成器类型，不暴露任何密钥）
  GET  /api/schema    Schema 自省结果
  GET  /api/history   查询历史与审计
  POST /api/ask       {"question": "..."} -> AskResult
  POST /api/eval      一键跑评测，返回指标摘要
"""
from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .config import ROOT, Config
from .service import AnalyticsService

STATIC_DIR = ROOT / "static"


def make_handler(service: AnalyticsService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 静默默认日志，避免刷屏
            pass

        def _json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path) -> None:
            if not path.is_file():
                self._json({"error": "not found"}, 404)
                return
            body = path.read_bytes()
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            route = urlparse(self.path).path
            if route == "/":
                self._file(STATIC_DIR / "index.html")
            elif route.startswith("/static/"):
                name = Path(route.removeprefix("/static/")).name  # 防目录穿越
                self._file(STATIC_DIR / name)
            elif route == "/api/health":
                self._json({"status": "ok", "generator": service.generator.name,
                            "llm_enabled": service.config.llm_enabled,
                            "data_notice": "示例数据为虚构数据"})
            elif route == "/api/schema":
                self._json(service.schema.to_dict())
            elif route == "/api/history":
                self._json({"history": service.history.list_recent(50),
                            "stats": service.history.stats()})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):  # noqa: N802
            route = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                self._json({"error": "请求体不是合法 JSON"}, 400)
                return
            if route == "/api/ask":
                question = str(payload.get("question", "")).strip()
                if not question:
                    self._json({"error": "question 不能为空"}, 400)
                    return
                self._json(service.ask(question).to_dict())
            elif route == "/api/eval":
                from eval.runner import run_eval
                report = run_eval(service)
                self._json({k: v for k, v in report.items()
                            if not k.endswith("details")})
            else:
                self._json({"error": "not found"}, 404)

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8000,
          config: Config | None = None) -> ThreadingHTTPServer:
    service = AnalyticsService(config)
    return ThreadingHTTPServer((host, port), make_handler(service))


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", "8000"))
    httpd = serve(port=port)
    print(f"NL2SQL Analytics 已启动: http://127.0.0.1:{port}（示例数据为虚构数据）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
