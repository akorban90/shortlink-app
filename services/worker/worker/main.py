"""Click worker: drains the Redis `clicks` queue and updates counters in Postgres.

Why a worker? Redirects must be fast. Writing to Postgres on every click would put
the database on the hot path; queueing in Redis and batching here decouples the two.
"""

import json
import logging
import os
import signal
import time
from collections import Counter as Tally

import psycopg
import redis
from prometheus_client import Counter, Gauge, start_http_server

from .logging_setup import configure_logging

QUEUE = "clicks"
BATCH_SIZE = 100

PROCESSED = Counter("worker_clicks_processed_total", "Click events written to Postgres")
FAILED = Counter("worker_batches_failed_total", "Batches that failed and were re-queued")
QUEUE_DEPTH = Gauge("worker_queue_depth", "Events waiting in the Redis queue")

log = logging.getLogger("worker")


def aggregate(events: list[str]) -> dict[str, int]:
    """Turn raw JSON events into {code: count}. Malformed events are skipped."""
    tally: Tally[str] = Tally()
    for raw in events:
        try:
            tally[json.loads(raw)["code"]] += 1
        except (ValueError, KeyError, TypeError):
            log.warning("dropping malformed event", extra={"event": raw[:200]})
    return dict(tally)


def write_counts(conn: psycopg.Connection, counts: dict[str, int]) -> None:
    with conn.transaction():
        conn.cursor().executemany(
            "UPDATE links SET clicks = clicks + %s WHERE code = %s",
            [(n, code) for code, n in counts.items()],
        )


class Worker:
    def __init__(self, r: redis.Redis, database_url: str):
        self.r = r
        self.database_url = database_url
        self.running = True

    def stop(self, *_):
        # Kubernetes sends SIGTERM on rollout; finish the current batch, then exit.
        log.info("shutdown requested")
        self.running = False

    def take_batch(self) -> list[str]:
        first = self.r.brpop([QUEUE], timeout=2)
        if first is None:
            return []
        batch = [first[1]]
        rest = self.r.rpop(QUEUE, BATCH_SIZE - 1) or []
        return batch + rest

    def run(self) -> None:
        conn = psycopg.connect(self.database_url, autocommit=True)
        while self.running:
            QUEUE_DEPTH.set(self.r.llen(QUEUE))
            events = self.take_batch()
            if not events:
                continue
            try:
                write_counts(conn, aggregate(events))
                PROCESSED.inc(len(events))
            except psycopg.Error:
                # Put events back so nothing is lost, reconnect, and back off.
                FAILED.inc()
                log.exception("batch failed, re-queueing", extra={"events": len(events)})
                self.r.rpush(QUEUE, *events)
                time.sleep(2)
                conn = psycopg.connect(self.database_url, autocommit=True)
        conn.close()
        log.info("worker stopped")


def main() -> None:
    configure_logging()
    start_http_server(int(os.getenv("METRICS_PORT", "9100")))
    worker = Worker(redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True), os.environ["DATABASE_URL"])
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    log.info("worker started", extra={"version": os.getenv("APP_VERSION", "dev")})
    worker.run()


if __name__ == "__main__":
    main()
