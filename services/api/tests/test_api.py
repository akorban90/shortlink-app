"""API tests against an in-memory store: fast, no Postgres/Redis needed.

The real database path is covered by the integration job (docker compose + smoke test).
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


class FakeStore:
    def __init__(self):
        self.links: dict[str, dict] = {}
        self.clicks: list[str] = []
        self.healthy = True

    def create_link(self, code, url):
        if code in self.links:
            return False
        self.links[code] = {"code": code, "url": url, "clicks": 0, "created_at": datetime.now(UTC).isoformat()}
        return True

    def get_url(self, code):
        link = self.links.get(code)
        return link["url"] if link else None

    def get_stats(self, code):
        return self.links.get(code)

    def record_click(self, code):
        self.clicks.append(code)

    def ping(self):
        if not self.healthy:
            raise ConnectionError("db down")


@pytest.fixture
def store():
    return FakeStore()


@pytest.fixture
def client(store):
    with TestClient(create_app(store)) as c:
        yield c


def test_liveness(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readiness_reports_dependency_failure(client, store):
    assert client.get("/readyz").status_code == 200
    store.healthy = False
    assert client.get("/readyz").status_code == 503


def test_create_and_follow_link(client, store):
    resp = client.post("/api/links", json={"url": "https://example.com/page"})
    assert resp.status_code == 201
    code = resp.json()["code"]
    assert resp.json()["short_url"].endswith(f"/r/{code}")

    redirect = client.get(f"/r/{code}", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "https://example.com/page"
    assert store.clicks == [code]


def test_create_rejects_bad_url(client):
    assert client.post("/api/links", json={"url": "javascript:alert(1)"}).status_code == 422


def test_unknown_code_is_404(client, store):
    assert client.get("/r/nope123", follow_redirects=False).status_code == 404
    assert client.get("/api/links/nope123").status_code == 404
    assert store.clicks == []


def test_stats(client):
    code = client.post("/api/links", json={"url": "https://example.com"}).json()["code"]
    body = client.get(f"/api/links/{code}").json()
    assert body["url"] == "https://example.com"
    assert body["clicks"] == 0


def test_metrics_exposed(client):
    client.get("/healthz")
    assert "http_requests_total" in client.get("/metrics/").text
