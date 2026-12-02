from unittest.mock import MagicMock
from fastapi.testclient import TestClient
import src.main as main


def test_healthz_does_not_touch_the_database():
    main.pool = MagicMock()
    main.pool.getconn.side_effect = AssertionError("liveness must not use the DB")
    assert TestClient(main.app).get("/healthz").status_code == 200


def test_readyz_fails_closed_when_db_unavailable():
    main.pool = MagicMock()
    main.pool.getconn.side_effect = Exception("connection refused")
    assert TestClient(main.app).get("/readyz").status_code == 503
