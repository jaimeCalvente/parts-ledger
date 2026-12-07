FROM python:3.14.6-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
# Every setting is an environment variable (deploy/env.example). Inside the container the desk listens on all
# interfaces; compose publishes the port on 127.0.0.1 only, so the plant's proxy is the only way in.
# Live workspace: /data/workspace.json; demo (PARTS_LEDGER_DEMO=industrial): /data/demo-industrial.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PARTS_LEDGER_HOST=0.0.0.0 PARTS_LEDGER_PORT=8112 PARTS_LEDGER_DATA_DIR=/data \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project \
 && useradd --uid 10001 --create-home partsledger \
 && mkdir -p /data/inbox /data/exports /data/backups && chown -R partsledger:partsledger /data
COPY app.py industrial.py ./
COPY static ./static
# The synthetic demo data and sample invoices, so the local demo runs from this same image.
COPY data ./data
COPY samples ./samples
COPY deploy/workspace.industrial.example.json ./deploy/
USER partsledger
VOLUME /data
EXPOSE 8112
# The desk only answers the host names in PARTS_LEDGER_ALLOWED_HOSTS plus localhost and 127.0.0.1, so probe 127.0.0.1.
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8112/health', timeout=2)"
CMD ["python", "app.py"]
