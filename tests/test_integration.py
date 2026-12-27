"""Integration tests against a real Postgres and a real Redis, started by Testcontainers.

Session 4, Step 4.4, plus two worker tests for TC 4.1 (poison message, retry counter).
"""

import importlib
import json

import pytest
import redis
from fastapi.testclient import TestClient
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer


@pytest.fixture(scope="session")
def stack():
    with PostgresContainer("postgres:16-alpine") as pg, RedisContainer(
        "redis:7-alpine"
    ) as rd:
        dsn = pg.get_connection_url().replace("postgresql+psycopg2", "postgresql")
        redis_url = (
            f"redis://{rd.get_container_host_ip()}:{rd.get_exposed_port(6379)}/0"
        )
        yield dsn, redis_url


@pytest.fixture
def client(stack, monkeypatch):
    dsn, redis_url = stack
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("REDIS_URL", redis_url)
    import src.main as m

    importlib.reload(m)  # re-read DATABASE_URL and REDIS_URL at import time
    with TestClient(m.app) as c:
        yield c


@pytest.fixture
def worker(stack, monkeypatch, client):
    """The worker module pointed at the same containers, with empty queues."""
    dsn, redis_url = stack
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("REDIS_URL", redis_url)
    import src.worker as w

    importlib.reload(w)
    w.r.delete(w.QUEUE, w.DEAD)
    return w


def test_create_and_list_round_trip(client):
    created = client.post("/tasks", json={"title": "integration"}).json()
    listed = client.get("/tasks").json()
    assert any(t["id"] == created["id"] for t in listed)


def test_completion_is_enqueued(client, stack):
    created = client.post("/tasks", json={"title": "queue me"}).json()
    assert client.post(f"/tasks/{created['id']}/complete").status_code == 202
    queued = redis.Redis.from_url(stack[1]).lrange("tasks:complete", 0, -1)
    assert json.dumps({"id": created["id"]}).encode() in queued


def test_worker_completes_a_queued_task(client, worker):
    created = client.post("/tasks", json={"title": "finish me"}).json()
    client.post(f"/tasks/{created['id']}/complete")
    _, raw = worker.r.blpop(worker.QUEUE, timeout=2)
    assert worker.handle(raw) == "done"
    task = next(t for t in client.get("/tasks").json() if t["id"] == created["id"])
    assert task["done"] is True


def test_poison_message_is_dead_lettered_not_retried(worker):
    assert worker.handle(b"{not json") == "dead"
    assert worker.r.lrange(worker.DEAD, 0, -1) == [b"{not json"]
    assert worker.r.llen(worker.QUEUE) == 0


def test_failing_message_is_retried_then_dead_lettered(worker):
    worker.r.rpush(worker.QUEUE, json.dumps({"id": "not-a-number"}))  # the UPDATE fails
    outcomes = []
    while (item := worker.r.lpop(worker.QUEUE)) is not None:
        outcomes.append(worker.handle(item))
    assert outcomes == ["retried", "retried", "dead"]
    assert worker.r.llen(worker.DEAD) == 1
