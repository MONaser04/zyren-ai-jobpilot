# Shared base image with task-runners (Python 3.13 + uv + UID 1000 runner user)
# Shares base layers on disk and guarantees 100% Python/SQLite runtime parity.
FROM n8nio/runners:2.45.0

USER root

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace \
    JOBPILOT_DB_PATH=/data/sqlite/jobs.sqlite

WORKDIR /workspace

RUN mkdir -p /data/sqlite /workspace/backend/static && \
    chown -R runner:runner /data/sqlite /workspace

COPY requirements.txt /tmp/requirements.txt
RUN cd /opt/runners/task-runner-python && \
    uv pip install -r /tmp/requirements.txt pytest==8.3.5

COPY backend/static /workspace/backend/static

USER runner
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=15s \
  CMD /opt/runners/task-runner-python/.venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

ENTRYPOINT []
CMD ["/opt/runners/task-runner-python/.venv/bin/python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
