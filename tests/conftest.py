import os
import tempfile

os.environ.update(DEMO_MODE="1", BASE_URL="http://localhost:8000", DATA_DIR=tempfile.mkdtemp(),
                  SECRET_KEY="test-" * 10, ANTHROPIC_API_KEY="", SERPAPI_KEY="", ALLOWED_EMAILS="me@example.com",
                  GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="secret")

import pytest
from fastapi.testclient import TestClient

from app import config, db, main
from app.routes.account import account


@pytest.fixture
def user(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init()
    return account("demo@localhost", "Demo")


@pytest.fixture
def web(user):
    client = TestClient(main.app, headers={"x-travel-agent": "1"})  # no `with`: the monitor loop stays off
    client.get("/auth/login")
    return client
