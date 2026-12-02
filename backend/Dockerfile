FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=10000

WORKDIR /app/backend

RUN addgroup --system app && adduser --system --ingroup app app
COPY backend/pyproject.toml ./pyproject.toml
RUN pip install --no-cache-dir .

COPY --chown=app:app backend/ .
COPY --chown=app:app policies/ /app/policies/
COPY --chown=app:app deploy/prices.json ./deploy/prices.json
RUN MOCK_LLM=true python -m app.rag.ingest && chown app:app .rag-index.json

USER app
EXPOSE 10000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\" --proxy-headers --forwarded-allow-ips='*'"]
