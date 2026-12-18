FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
COPY app ./app

RUN pip install --no-cache-dir .

RUN mkdir -p /data /config \
    && cp app/distribution/default_rules.json /config/default_rules.json

ARG APP_VERSION=local
ENV APP_VERSION=$APP_VERSION \
    DATABASE_URL=sqlite:////data/budget.db \
    DEFAULT_RULES_PATH=/config/default_rules.json

EXPOSE 8000

CMD ["sh", "-c", "python -m app.migrate && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
