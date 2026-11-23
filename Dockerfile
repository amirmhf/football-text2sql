FROM hub.hamdocker.ir/library/python:3.12-slim

ENV PIP_INDEX_URL=https://repo.hmirror.ir/python/simple/ \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY prompts ./prompts
COPY static ./static
COPY semantic_model.md schema.sql football.db ./

# Lock football.db strictly read-only at OS level and run as non-root user
RUN useradd -m -u 10001 appuser && \
    chmod 444 /app/football.db /app/schema.sql /app/semantic_model.md && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
