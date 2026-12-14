"""Shortlink API: create short links, redirect, and report click stats."""

import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from prometheus_client import Counter, Histogram, make_asgi_app
from pydantic import BaseModel

from .codes import generate_code, is_valid_code, validate_url
from .logging_setup import configure_logging
from .store import PostgresRedisStore, Store

configure_logging()
log = logging.getLogger("api")

APP_VERSION = os.getenv("APP_VERSION", "dev")

# --- Prometheus metrics (scraped from /metrics in phase 5) ---
REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Request latency", ["method", "route"])
LINKS_CREATED = Counter("links_created_total", "Short links created")
REDIRECTS = Counter("redirects_total", "Redirects served", ["result"])


class CreateLink(BaseModel):
    url: str


def create_app(store: Store | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if store is not None:  # tests inject a fake store
            app.state.store = store
            yield
            return
        real = PostgresRedisStore(os.environ["DATABASE_URL"], os.environ["REDIS_URL"])
        real.migrate()
        app.state.store = real
        log.info("api started", extra={"version": APP_VERSION})
        yield
        real.close()

    app = FastAPI(title="shortlink-api", version=APP_VERSION, lifespan=lifespan)
    app.mount("/metrics", make_asgi_app())

    def get_store(request: Request) -> Store:
        return request.app.state.store

    StoreDep = Annotated[Store, Depends(get_store)]

    @app.middleware("http")
    async def observe(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        # Use the route template ("/r/{code}"), not the raw path, to keep label cardinality low.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        if route != "/metrics":
            LATENCY.labels(request.method, route).observe(time.perf_counter() - start)
            REQUESTS.labels(request.method, route, response.status_code).inc()
        return response

    # --- Health probes (used by Docker Compose now, Kubernetes in phase 3) ---
    @app.get("/healthz", include_in_schema=False)
    def liveness():
        """Liveness: is the process alive? Never check dependencies here."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readiness(s: StoreDep):
        """Readiness: can we serve traffic? Checks Postgres and Redis."""
        try:
            s.ping()
        except Exception:
            log.warning("readiness check failed", exc_info=True)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    @app.get("/api/version")
    def version():
        return {"version": APP_VERSION}

    @app.post("/api/links", status_code=201)
    def create_link(body: CreateLink, request: Request, s: StoreDep):
        try:
            url = validate_url(body.url)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        for _ in range(5):  # retry on the (very unlikely) code collision
            code = generate_code()
            if s.create_link(code, url):
                LINKS_CREATED.inc()
                base = os.getenv("PUBLIC_BASE_URL", str(request.base_url).rstrip("/"))
                return {"code": code, "url": url, "short_url": f"{base}/r/{code}"}
        raise HTTPException(status_code=503, detail="could not allocate a code")

    @app.get("/api/links/{code}")
    def link_stats(code: str, s: StoreDep):
        stats = s.get_stats(code) if is_valid_code(code) else None
        if stats is None:
            raise HTTPException(status_code=404, detail="not found")
        return stats

    @app.get("/r/{code}")
    def redirect(code: str, s: StoreDep):
        url = s.get_url(code) if is_valid_code(code) else None
        if url is None:
            REDIRECTS.labels("miss").inc()
            return Response(status_code=404)
        s.record_click(code)
        REDIRECTS.labels("hit").inc()
        return RedirectResponse(url, status_code=302)

    return app
