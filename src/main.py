import os
import time
import json
import logging
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from psycopg2.pool import SimpleConnectionPool
import redis

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s"
)  # structured output only
log = logging.getLogger("taskflow")
DSN = os.environ.get(
    "DATABASE_URL", "postgresql://taskflow:taskflow@localhost:5432/taskflow"
)
VERSION = os.getenv("APP_VERSION", "dev")
app = FastAPI(title="TaskFlow", version=VERSION)
pool: SimpleConnectionPool | None = None
rq = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))


class Task(BaseModel):
    title: str
    done: bool = False


@contextmanager
def cursor():
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    finally:
        pool.putconn(conn)  # returning the connection matters


@app.on_event("startup")
def startup() -> None:
    global pool
    for attempt in range(10):
        try:
            pool = SimpleConnectionPool(1, 10, DSN)
            with cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS tasks ("
                    "id SERIAL PRIMARY KEY, title TEXT NOT NULL, "
                    "done BOOLEAN NOT NULL DEFAULT false)"
                )
            log.info(json.dumps({"event": "db_connected", "attempt": attempt}))
            return
        except Exception as exc:
            log.warning(
                json.dumps(
                    {"event": "db_retry", "attempt": attempt, "error": str(exc)[:200]}
                )
            )
            time.sleep(min(2**attempt, 10))
    raise RuntimeError("database unreachable after 10 attempts")


@app.get("/healthz")
def healthz():
    """Liveness: is THIS process wedged? Must not touch dependencies."""
    return {"status": "ok", "version": VERSION}


@app.get("/readyz")
def readyz():
    """Readiness: can this instance serve traffic right now?"""
    try:
        with cursor() as cur:
            cur.execute("SELECT 1")
        return {"status": "ready"}
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")


@app.get("/tasks")
def list_tasks(done: bool | None = Query(default=None)):
    sql = "SELECT id, title, done FROM tasks"
    params: tuple = ()
    if done is not None:
        sql += " WHERE done = %s"
        params = (done,)
    sql += " ORDER BY id DESC"
    with cursor() as cur:
        cur.execute(sql, params)
        return [{"id": r[0], "title": r[1], "done": r[2]} for r in cur.fetchall()]


@app.post("/tasks", status_code=201)
def create_task(task: Task):
    with cursor() as cur:
        cur.execute(
            "INSERT INTO tasks (title, done) VALUES (%s, %s) RETURNING id",
            (task.title, task.done),
        )
        task_id = cur.fetchone()[0]
    return {"id": task_id, **task.model_dump()}


@app.post("/tasks/{task_id}/complete", status_code=202)
def complete_task(task_id: int):
    """Hand the work to the worker: answer at once, finish asynchronously."""
    rq.rpush("tasks:complete", json.dumps({"id": task_id}))
    return {"status": "queued", "id": task_id}
