"""Storage layer: Postgres is the source of truth, Redis is a cache and a click queue.

The API talks to the `Store` interface only, so tests can swap in an in-memory fake.
"""

import json
import time
from typing import Protocol

import redis
from psycopg_pool import ConnectionPool

CACHE_TTL_SECONDS = 3600
CLICK_QUEUE = "clicks"

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    code        VARCHAR(32) PRIMARY KEY,
    url         TEXT        NOT NULL,
    clicks      BIGINT      NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


class Store(Protocol):
    def create_link(self, code: str, url: str) -> bool:
        """Insert a link. Return False if the code is already taken."""

    def get_url(self, code: str) -> str | None: ...

    def get_stats(self, code: str) -> dict | None: ...

    def record_click(self, code: str) -> None: ...

    def ping(self) -> None:
        """Raise if a dependency is unreachable (used by the readiness probe)."""


class PostgresRedisStore:
    def __init__(self, database_url: str, redis_url: str):
        self.pool = ConnectionPool(database_url, min_size=1, max_size=10, open=True)
        self.redis = redis.Redis.from_url(redis_url, decode_responses=True)

    def migrate(self) -> None:
        # Fine for a demo. Production would run versioned migrations
        # (e.g. Alembic) as a separate Kubernetes Job before rollout.
        with self.pool.connection() as conn:
            conn.execute(SCHEMA)

    def create_link(self, code: str, url: str) -> bool:
        with self.pool.connection() as conn:
            cur = conn.execute(
                "INSERT INTO links (code, url) VALUES (%s, %s) ON CONFLICT (code) DO NOTHING",
                (code, url),
            )
            return cur.rowcount == 1

    def get_url(self, code: str) -> str | None:
        # Cache-aside: try Redis first, fall back to Postgres, then populate the cache.
        cached = self.redis.get(f"link:{code}")
        if cached:
            return cached
        with self.pool.connection() as conn:
            row = conn.execute("SELECT url FROM links WHERE code = %s", (code,)).fetchone()
        if row is None:
            return None
        self.redis.set(f"link:{code}", row[0], ex=CACHE_TTL_SECONDS)
        return row[0]

    def get_stats(self, code: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT code, url, clicks, created_at FROM links WHERE code = %s", (code,)).fetchone()
        if row is None:
            return None
        return {"code": row[0], "url": row[1], "clicks": row[2], "created_at": row[3].isoformat()}

    def record_click(self, code: str) -> None:
        # Don't write to Postgres on the hot redirect path: queue it, the worker counts it.
        self.redis.lpush(CLICK_QUEUE, json.dumps({"code": code, "ts": time.time()}))

    def ping(self) -> None:
        self.redis.ping()
        with self.pool.connection() as conn:
            conn.execute("SELECT 1")

    def close(self) -> None:
        self.pool.close()
        self.redis.close()
