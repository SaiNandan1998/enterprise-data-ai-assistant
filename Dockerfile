FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[anthropic,openai,bedrock,ui]"

COPY . .
RUN pip install --no-deps -e . && assistant bootstrap

EXPOSE 8000 8501
HEALTHCHECK CMD python -c "import httpx; httpx.get('http://localhost:8000/health').raise_for_status()" || exit 1
CMD ["uvicorn", "assistant.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
