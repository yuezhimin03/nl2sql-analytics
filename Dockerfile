FROM python:3.12-slim
WORKDIR /app
COPY . .
# 零第三方依赖：仅使用 Python 标准库
EXPOSE 8000
ENV PORT=8000 PYTHONUNBUFFERED=1
# 如需接入 DeepSeek，运行时注入环境变量（切勿把 Key 写进镜像）：
#   docker run -e DEEPSEEK_API_KEY=... -p 8000:8000 nl2sql-analytics
CMD ["python3", "-m", "app.server"]
