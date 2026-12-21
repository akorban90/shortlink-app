# syntax=docker/dockerfile:1
# ---- Stage 1: build dependencies into a virtualenv ----
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
WORKDIR /build
COPY requirements.txt .
RUN /venv/bin/pip install -r requirements.txt \
 && /venv/bin/pip uninstall -y pip   # pip isn't needed at runtime

# ---- Stage 2: minimal runtime image (no pip cache, no build tools) ----
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
ARG APP_VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/akorban90/shortlink-app" \
      org.opencontainers.image.title="shortlink-api"
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_VERSION=$APP_VERSION
# Apply Debian security fixes newer than the base image, and remove pip from the runtime.
# UPGRADE_DATE (set by CI to today's UTC date) is part of this layer's cache key, so the
# upgrade really re-runs once a day instead of being reused from the build cache forever.
ARG UPGRADE_DATE=unset
RUN echo "OS package refresh: ${UPGRADE_DATE}" \
 && apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall -y pip
COPY --from=build /venv /venv
WORKDIR /srv
COPY app/ ./app/
# Numeric UID so Kubernetes 'runAsNonRoot' can verify it without /etc/passwd.
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
