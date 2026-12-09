"""Tests for /tasks against a real Postgres (DATABASE_URL, or the local tf-db).

Entering `with TestClient(app)` runs the startup hook, which connects to the
database. Every task a test creates is deleted afterwards, so running the
suite doesn't change the data you use by hand.
"""

import pytest
from fastapi.testclient import TestClient

import src.main as main


@pytest.fixture
def api():
    created = []
    with TestClient(main.app) as client:

        def make(title, done=False):
            r = client.post("/tasks", json={"title": title, "done": done})
            assert r.status_code == 201
            created.append(r.json()["id"])
            return r.json()

        yield client, make
        with main.cursor() as cur:
            cur.execute("DELETE FROM tasks WHERE id = ANY(%s)", (created,))


def test_readyz_is_ready_with_a_database(api):
    client, _ = api
    assert client.get("/readyz").json() == {"status": "ready"}


def test_create_returns_the_new_task(api):
    _, make = api
    task = make("write the CI pipeline")
    assert task["title"] == "write the CI pipeline"
    assert task["done"] is False
    assert isinstance(task["id"], int)


def test_list_is_newest_first(api):
    client, make = api
    older = make("older")
    newer = make("newer")
    ids = [t["id"] for t in client.get("/tasks").json()]
    assert ids.index(newer["id"]) < ids.index(older["id"])


def test_filter_by_done(api):
    client, make = api
    finished = make("finished", done=True)
    pending = make("pending", done=False)
    open_tasks = client.get("/tasks", params={"done": "false"}).json()
    open_ids = {t["id"] for t in open_tasks}
    assert pending["id"] in open_ids
    assert finished["id"] not in open_ids
    assert all(t["done"] is False for t in open_tasks)


def test_create_rejects_a_task_without_a_title():
    # Validation fails before the handler runs, so no database is needed.
    assert TestClient(main.app).post("/tasks", json={}).status_code == 422
