import asyncio
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import config, db, drive_copy, google, main, monitor


@pytest.fixture
def real(user, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(config, "DEMO_MODE", False)
    return TestClient(main.app, headers={"x-travel-agent": "1"}, follow_redirects=False)


def sign_in(client, monkeypatch, email, *, path="/auth/login", verified=True, tokens=None):
    async def exchange(code, verifier):
        return tokens or {"access_token": "a"}, {"email": email, "email_verified": verified, "name": "N"}
    monkeypatch.setattr(google, "exchange", exchange)
    ask = parse_qs(urlparse(client.get(path).headers["location"]).query)
    return ask, client.get(f"/auth/callback?code=c&state={ask['state'][0]}").headers["location"]


def test_only_listed_google_accounts_get_in(real, monkeypatch):
    ask, _ = sign_in(real, monkeypatch, "stranger@example.com")
    assert ask["scope"] == ["openid email profile"] and ask["code_challenge_method"] == ["S256"]
    assert real.get("/api/me").status_code == 401
    sign_in(real, monkeypatch, "me@example.com", verified=False)
    assert real.get("/api/me").status_code == 401
    sign_in(real, monkeypatch, "Me@Example.com")
    assert real.get("/api/me").json()["email"] == "me@example.com"
    monkeypatch.setattr(config, "ALLOWED_EMAILS", {"someone@example.com"})
    assert real.get("/api/me").status_code == 401


def test_forged_callback_is_refused(real):
    real.get("/auth/login")
    assert real.get("/auth/callback?code=c&state=wrong").headers["location"] == "/?notice=expired"


def test_google_token_is_encrypted_and_other_accounts_cannot_connect(real, monkeypatch):
    sign_in(real, monkeypatch, "me@example.com")
    grant = {"access_token": "a", "refresh_token": "REFRESH", "scope": google.FEATURES["calendar"]}
    monkeypatch.setattr(config, "ALLOWED_EMAILS", {"me@example.com", "you@example.com"})
    _, where = sign_in(real, monkeypatch, "you@example.com", path="/auth/connect/calendar", tokens=grant)
    assert where == "/?notice=other_account"
    sign_in(real, monkeypatch, "me@example.com", path="/auth/connect/calendar", tokens=grant)
    assert real.get("/api/me").json()["features"] == {
        "calendar": True, "email_alerts": False, "drive_save": False, "drive": False, "gmail": False}
    assert "REFRESH" not in db.one("SELECT refresh_token FROM users WHERE email='me@example.com'")["refresh_token"]


def test_signing_out_ends_the_session_for_good(web):
    copied = dict(web.cookies)
    assert web.post("/auth/logout").status_code == 200 and web.get("/api/me").status_code == 401
    thief = TestClient(main.app, headers={"x-travel-agent": "1"}, cookies=copied)
    assert thief.get("/api/me").status_code == 401
    web.get("/auth/login")
    assert web.get("/api/me").status_code == 200


def test_mail_only_goes_to_the_user_and_html_is_stripped():
    assert google.strip_html("<style>x</style><p>CX&nbsp;520</p><script>bad()</script>") == "CX 520"


def test_losing_the_google_connection_is_said_once_in_the_app(web, user, monkeypatch):
    import httpx
    db.update("users", user, refresh_token=google._box().encrypt(b"r").decode(),
              scopes=" ".join(google.FEATURES[f] for f in ("email_alerts", "drive_save")))
    google._access.pop(user, None)
    drive_copy._retry.clear()
    real = httpx.AsyncClient
    answer = {"r": httpx.ConnectError("offline")}

    def post(request):
        if isinstance(answer["r"], Exception):
            raise answer["r"]
        return answer["r"]
    monkeypatch.setattr(google.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(post), **kw))
    web.post("/api/trips", json={"title": "One"})
    asyncio.run(monitor.raise_alert(user, "target", "T", "b"))  # a lost network must not lose the reminder
    assert [a["emailed"] for a in web.get("/api/alerts").json()] == [-1]
    answer["r"] = httpx.Response(400, json={"error": "invalid_grant"})
    asyncio.run(drive_copy.tick())
    asyncio.run(drive_copy.tick())
    lost = web.get("/api/alerts").json()[0]
    assert lost["kind"] == "google" and "Gmail reminders, saving to Google Drive." in lost["body"]
    assert len(web.get("/api/alerts").json()) == 2 and web.post("/api/drive/save").status_code == 502
