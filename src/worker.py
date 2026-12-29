"""Completion worker: pops task ids off a Redis list and marks them done in Postgres.

Session 4, Step 4.1, with the TC 4.1 retry counter: a message that fails is retried
MAX_ATTEMPTS times in total, then moved to the dead-letter list. A message that cannot
even be parsed goes straight to the dead-letter list, because retrying it can never work.
"""

import json
import logging
import os
import time

import psycopg2
import redis

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
log = logging.getLogger("worker")

QUEUE = "tasks:complete"
DEAD = "tasks:dead"
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))

r = redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))


def process(payload: dict) -> None:
    dsn = os.environ["DATABASE_URL"]
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("UPDATE tasks SET done = true WHERE id = %s", (payload["id"],))
    conn.close()  # the with-block commits but does not close the connection
    log.info(json.dumps({"event": "task_completed", "id": payload["id"]}))


def handle(raw: bytes) -> str:
    """Process one message. Returns what happened: done, retried or dead."""
    try:
        msg = json.loads(raw)
    except ValueError:
        msg = None
    if not isinstance(msg, dict) or "id" not in msg:
        r.rpush(DEAD, raw)  # dead-letter, never silently drop
        log.error(json.dumps({"event": "task_dead", "reason": "malformed message"}))
        return "dead"
    try:
        process(msg)
        return "done"
    except Exception as exc:
        attempts = int(msg.get("attempts", 0)) + 1
        error = str(exc)[:200]
        if attempts < MAX_ATTEMPTS:
            r.rpush(QUEUE, json.dumps({**msg, "attempts": attempts}))
            log.warning(
                json.dumps(
                    {"event": "task_retry", "attempts": attempts, "error": error}
                )
            )
            return "retried"
        r.rpush(DEAD, raw)
        log.error(
            json.dumps({"event": "task_dead", "attempts": attempts, "error": error})
        )
        return "dead"


def main() -> None:
    log.info(json.dumps({"event": "worker_started"}))
    while True:
        try:
            item = r.blpop(QUEUE, timeout=5)  # bounded wait, not a busy loop
        except redis.ConnectionError as exc:
            # Redis restarting or being rescheduled (a node drain): wait and retry
            # instead of crashing, which would put the worker in CrashLoopBackOff.
            log.warning(
                json.dumps({"event": "redis_unavailable", "error": str(exc)[:200]})
            )
            time.sleep(2)
            continue
        if item:
            handle(item[1])


if __name__ == "__main__":
    main()
