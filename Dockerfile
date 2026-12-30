FROM python:3.15-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.14.0,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-cache --no-install-project

COPY LICENSE NOTICE ./
COPY src/ src/
USER 10001:10001
EXPOSE 8765

CMD ["python", "src/http_runner.py", "--host", "0.0.0.0", "--port", "8765"]
