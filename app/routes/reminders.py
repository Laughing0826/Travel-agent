"""Alerts in the app, and the test email."""
from fastapi import APIRouter

from .. import config, db, google
from ..i18n import tr
from ..web import User

router = APIRouter()


def news(user_id: int) -> dict:
    return {"unread": db.one("SELECT COUNT(*) AS n FROM alerts WHERE user_id=? AND read=0", user_id)["n"],
            "newest": db.one("SELECT id, title FROM alerts WHERE user_id=? ORDER BY id DESC LIMIT 1", user_id)}


@router.get("/api/alerts")
async def alerts(user: User):
    return db.rows("SELECT * FROM alerts WHERE user_id=? ORDER BY id DESC LIMIT 100", user["id"])


@router.get("/api/alerts/news")
async def alert_news(user: User):
    """Asked every minute by an open page, so it stays small."""
    return news(user["id"])


@router.post("/api/alerts/test")
async def test_email(user: User):
    await google.send_to_self(user["id"], tr("Test from your travel app"), tr(
        "Gmail reminders are working. Did your phone show a notification for this email? If not, open the Gmail app's "
        "notification settings and choose all new mail.") + "\n\n" + tr("Open the app: {url}", url=config.BASE_URL))
    return {}


@router.post("/api/alerts/read")
async def read_alerts(user: User):
    db.run("UPDATE alerts SET read=1 WHERE user_id=?", user["id"])
    return {}
