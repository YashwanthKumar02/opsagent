# 1. Build the React UI
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# 2. Python service (the MCP server runs as a subprocess of the same image)
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PORT=7860 SESSIONS_DIR=/tmp/opsagent-sessions
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY opsagent opsagent
COPY eval eval
COPY --from=web /web/dist web/dist
RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app
EXPOSE 7860
CMD ["sh", "-c", "uvicorn opsagent.app:app --host 0.0.0.0 --port ${PORT}"]
