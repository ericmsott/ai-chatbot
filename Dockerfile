FROM ghcr.io/astral-sh/uv:0.11.28 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    FLASK_APP=app:app \
    FLASK_RUN_HOST=0.0.0.0

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --extra documents

COPY app.py ./
COPY pipeline/ pipeline/
COPY templates/ templates/
COPY docker/start-app.sh /usr/local/bin/start-app

EXPOSE 5000
ENTRYPOINT ["sh", "/usr/local/bin/start-app"]
CMD ["flask", "run"]
