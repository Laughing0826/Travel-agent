import pytest
from fastapi.testclient import TestClient

from app import config, db, main, trips
from app.models import ItemIn
from app.routes.account import account
from helpers import day, make_trip, make_watch


def test_api_needs_sign_in_and_header(web):
    assert TestClient(main.app).get("/api/trips").status_code == 401
    assert web.post("/api/trips", json={"title": "x"}, headers={"x-travel-agent": ""}).status_code == 403


def test_users_cannot_reach_each_others_data(web, user):
    other = account("other@example.com", "Other")
    t, w = make_trip(other), make_watch(other)
    i = trips.add_item(other, t, ItemIn(title="Private"))
    c = db.one("SELECT id FROM checklist WHERE trip_id=?", t)["id"]
    calls = [("get", f"/api/trips/{t}", None), ("put", f"/api/trips/{t}", {"title": "x"}),
             ("delete", f"/api/trips/{t}", None), ("post", f"/api/trips/{t}/items", {"title": "x"}),
             ("put", f"/api/items/{i}", {"title": "x"}), ("delete", f"/api/items/{i}", None),
             ("put", f"/api/checklist/{c}", {"done": True}), ("delete", f"/api/checklist/{c}", None),
             ("get", f"/api/trips/{t}/trip.ics", None), ("patch", f"/api/watches/{w}", {"active": False}),
             ("delete", f"/api/watches/{w}", None), ("post", f"/api/watches/{w}/check", None),
             ("post", f"/api/watches/{w}/scan", None), ("post", f"/api/watches/{w}/advice", None),
             ("post", "/api/watches", {"origin": "HKG", "destination": "NRT", "depart_date": day(9), "trip_id": t}),
             ("post", "/api/import/save", {"draft": {"trip": {"title": "x"}}, "trip_id": t})]
    for method, url, body in calls:
        r = web.request(method, url, json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    mine = make_watch(user)
    assert web.patch(f"/api/watches/{mine}", json={"trip_id": t}).status_code == 404


def test_unsafe_settings_stop_the_app(monkeypatch):
    monkeypatch.setattr(config, "BASE_URL", "https://trips.example.com")
    assert config.problems()
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "ALLOWED_EMAILS", set())
    assert any("ALLOWED_EMAILS" in p for p in config.problems())


@pytest.mark.parametrize("env, expected", [
    ({"RENDER_EXTERNAL_URL": "https://x.onrender.com"}, "https://x.onrender.com"),
    ({"RENDER_EXTERNAL_URL": "https://x.onrender.com", "BASE_URL": "https://trips.example/"}, "https://trips.example"),
    ({"BASE_URL": ""}, "http://localhost:8000")])
def test_address_comes_from_the_host(env, expected):
    import os
    import subprocess
    import sys
    clean = {k: v for k, v in os.environ.items() if k not in ("BASE_URL", "RENDER_EXTERNAL_URL")}
    out = subprocess.run([sys.executable, "-c", "from app import config; print(config.BASE_URL)"],
                         env=clean | {"BASE_URL": ""} | env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == expected


@pytest.mark.parametrize("typed, key", [("later", ""), (" Later ", ""), ("", ""), (" abc123 ", "abc123")])
def test_a_key_can_be_left_for_later(monkeypatch, typed, key):
    monkeypatch.setenv("SERPAPI_KEY", typed)
    assert config._secret("SERPAPI_KEY") == key
