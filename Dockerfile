# syntax=docker/dockerfile:1
# Single-stage image: frontend is built on the host (scripts/deploy.sh ensures
# frontend/dist exists), backend deps are locked via uv. This avoids pulling a
# node base image in restricted networks.
# BASE_IMAGE can be pinned to a local image ID by deploy.sh so BuildKit never
# re-downloads base layers from a throttled registry.

ARG BASE_IMAGE=python:3.13-slim
FROM ${BASE_IMAGE} AS runtime
ARG UV_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
ENV PYTHONUNBUFFERED=1 \
    UV_DEFAULT_INDEX=${UV_INDEX} \
    UV_LINK_MODE=copy
WORKDIR /app
RUN pip install --no-cache-dir -i "${UV_INDEX}" uv
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./backend/
COPY backend/src ./backend/src
RUN uv sync --project backend --frozen --no-dev
COPY config/gateway.yaml ./config/gateway.yaml
COPY frontend/dist ./frontend/dist
RUN mkdir -p /app/data
ENV PATH="/app/backend/.venv/bin:${PATH}" \
    WORKBENCH_HOST=0.0.0.0 \
    WORKBENCH_PORT=8000 \
    WORKBENCH_OLLAMA_BASE_URL=http://host.docker.internal:11434 \
    WORKBENCH_DATABASE_URL=sqlite:///./data/workbench.db \
    WORKBENCH_FRONTEND_DIST=frontend/dist \
    WORKBENCH_GATEWAY_CONFIG_PATH=config/gateway.yaml
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=25s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"
CMD ["uvicorn", "workbench.main:app", "--host", "0.0.0.0", "--port", "8000"]