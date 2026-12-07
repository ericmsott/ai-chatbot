FROM ghcr.io/astral-sh/uv:0.11.28 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    FLASK_APP=app:app \
    FLASK_RUN_HOST=0.0.0.0

COPY pyproject.toml uv.lock ./
RUN uv export --locked --no-dev --no-hashes --no-emit-project --output-file /tmp/app-constraints.txt \
    && uv venv \
    && uv pip install --no-cache --python /app/.venv/bin/python --torch-backend cpu \
        --requirements pyproject.toml --extra documents --constraints /tmp/app-constraints.txt \
    && rm /tmp/app-constraints.txt

COPY app.py ./
COPY pipeline/ pipeline/
COPY templates/ templates/
COPY docker/start-app.sh /usr/local/bin/start-app

EXPOSE 5000
ENTRYPOINT ["sh", "/usr/local/bin/start-app"]
CMD ["flask", "run"]
