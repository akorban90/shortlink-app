# syntax=docker/dockerfile:1
# nginx-unprivileged runs as UID 101 and listens on 8080 (no root needed for ports < 1024).
# Mainline (1.31) is the branch nginx recommends; it also carries the newest security fixes.
FROM nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
ARG APP_VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/akorban90/shortlink-app" \
      org.opencontainers.image.title="shortlink-frontend"

# Patch Alpine packages newer than the base image. nginx itself comes from nginx.org's
# build, so it is excluded here and updated by bumping the base image (Dependabot).
# curl isn't used by anything, so remove it (smaller attack surface).
USER root
SHELL ["/bin/ash", "-eo", "pipefail", "-c"]
# UPGRADE_DATE (set by CI to today's UTC date) is part of this layer's cache key, so the
# upgrade really re-runs once a day instead of being reused from the build cache forever.
ARG UPGRADE_DATE=unset
# Word-splitting the package list is intended here.
# hadolint ignore=SC2046
RUN echo "OS package refresh: ${UPGRADE_DATE}" \
 && apk upgrade --no-cache $(apk info -q | grep -v '^nginx') \
 && apk del --no-cache curl
USER 101

ENV API_UPSTREAM=http://api:8000
COPY templates/ /etc/nginx/templates/
COPY public/ /usr/share/nginx/html/
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
