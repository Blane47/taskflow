"""Worker resilience without containers: a Redis outage must not crash the loop."""

import pytest
import redis

import src.worker as worker


def test_worker_waits_out_a_redis_outage(monkeypatch):
    calls = []

    def blpop(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise redis.ConnectionError("Error 111 connecting to redis:6379.")
        raise SystemExit  # second call: stop the infinite loop

    monkeypatch.setattr(worker.r, "blpop", blpop)
    monkeypatch.setattr(worker.time, "sleep", lambda seconds: None)
    with pytest.raises(SystemExit):
        worker.main()
    assert len(calls) == 2  # it retried instead of raising ConnectionError
