import asyncio

import pytest

from app import db, google, monitor
from helpers import day, make_trip, make_watch


def test_reminders_are_sent_once_per_stage(user):
    make_trip(user, start_date=day(2), end_date=day(4))
    asyncio.run(monitor.remind())
    asyncio.run(monitor.remind())
    alerts = db.rows("SELECT * FROM alerts")
    assert len(alerts) == 1 and "in 2 days" in alerts[0]["title"] and "Passport" in alerts[0]["body"]


@pytest.fixture
def gmail(user, monkeypatch):
    """Gmail reminders switched on, with a stand-in for sending. Set box.down to make it fail."""
    class Box(list):
        down = False
    box = Box()

    async def send(uid, subject, body):
        if box.down:
            raise google.GoogleError("busy")
        box.append((subject, body))
    db.update("users", user, refresh_token="x", scopes=google.FEATURES["email_alerts"])
    monkeypatch.setattr(google, "send_to_self", send)
    monitor._mail_wait.clear()
    return box


def test_each_watch_chooses_app_or_gmail(web, user, gmail):
    new = lambda **kw: web.post("/api/watches", json={"origin": "HKG", "destination": "Osaka", "depart_date": day(60),
                                                      "return_date": day(65), "adults": 2, "target_price": 999999} | kw).json()["id"]
    both = new()
    alert = web.get("/api/alerts").json()[0]
    assert alert["watch_id"] == both and alert["emailed"] == 1 and len(gmail) == 1
    subject, body = gmail[0]
    assert "HKG to KIX" in subject and "reached your target" in body and "total for 2 adults" in body
    assert f"back {day(65)}" in body and body.endswith("http://localhost:8000/#/fares")
    app_only = new(by_email=False)
    assert web.get("/api/alerts").json()[0]["emailed"] == 0 and len(gmail) == 1
    assert monitor.reminders(user, app_only) == "in the app only" and "Gmail" in monitor.reminders(user, both)
    web.patch(f"/api/watches/{app_only}", json={"by_email": True, "target_price": 999998})
    web.post(f"/api/watches/{app_only}/check")
    assert len(gmail) == 2
    web.patch(f"/api/watches/{app_only}", json={"by_email": None})
    assert monitor.owned_watch(user, app_only)["by_email"] == 1


def test_failed_reminder_email_is_sent_later_and_only_once(web, user, gmail, monkeypatch):
    gmail.down = True
    asyncio.run(monitor.raise_alert(user, "target", "Cheap", "b"))
    assert web.get("/api/alerts").json()[0]["emailed"] == -1  # already in the app
    gmail.down = False
    asyncio.run(monitor.retry_emails())
    assert not gmail  # waits before trying again
    monitor._mail_wait.clear()
    asyncio.run(monitor.retry_emails())
    asyncio.run(monitor.retry_emails())
    assert [m[0] for m in gmail] == ["Cheap"] and web.get("/api/alerts").json()[0]["emailed"] == 1
    db.insert("alerts", user_id=user, kind="target", title="Old", body="b", emailed=-1, created_at=day(-3))
    asyncio.run(monitor.retry_emails())
    assert len(gmail) == 1  # a fare from days ago isn't worth an email


def test_open_page_hears_about_new_alerts(web, user, gmail):
    assert web.get("/api/alerts/news").json() == {"unread": 0, "newest": None}
    asyncio.run(monitor.raise_alert(user, "target", "Cheap", "b"))
    assert web.get("/api/alerts/news").json()["newest"]["title"] == "Cheap" and web.get("/api/me").json()["unread"] == 1
    assert web.post("/api/alerts/test").status_code == 200 and "Test" in gmail[-1][0]


def test_older_database_gains_the_reminder_choice(user):
    w = make_watch(user)
    db.run("ALTER TABLE watches DROP COLUMN by_email")
    db.init()
    db.init()
    assert monitor.owned_watch(user, w)["by_email"] == 1
