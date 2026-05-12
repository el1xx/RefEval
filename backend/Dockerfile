FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock ./

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

COPY src/ ./src/

EXPOSE 8000

CMD ["uvicorn", "src.api_backend:app", "--host", "0.0.0.0", "--port", "8000"]