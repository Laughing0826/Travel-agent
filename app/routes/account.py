"""Signing in with Google, permissions and who is using the app."""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import ai, config, db, drive_copy, flights, google, monitor
from ..i18n import tr
from .reminders import news
from ..web import User

router = APIRouter()


def account(email: str, name: str | None) -> int:
    db.run("INSERT INTO users(email,name) VALUES(?,?) ON CONFLICT(email) DO UPDATE SET name=excluded.name",
           email, name)
    return db.one("SELECT id FROM users WHERE email=?", email)["id"]


def begin(request: Request, user_id: int) -> None:
    request.session.update(uid=user_id, sid=secrets.token_urlsafe(16))


@router.get("/auth/login")
async def login(request: Request):
    if config.DEMO_MODE:
        begin(request, account("demo@localhost", "Demo traveller"))
        return RedirectResponse("/", 303)
    url, pending = google.auth_request(google.LOGIN_SCOPE, offline=False, email=None)
    request.session["oauth"] = pending
    return RedirectResponse(url, 303)


@router.get("/auth/connect/{feature}")
async def connect(feature: str, request: Request, user: User):
    if feature not in google.FEATURES or config.DEMO_MODE:
        raise HTTPException(404, tr("Google features need a real Google sign-in."))
    url, pending = google.auth_request(f"{google.LOGIN_SCOPE} {google.FEATURES[feature]}",
                                       offline=True, email=user["email"])
    request.session["oauth"] = pending | {"uid": user["id"]}
    return RedirectResponse(url, 303)


@router.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    pending = request.session.pop("oauth", None)
    if error:
        return RedirectResponse("/?notice=cancelled", 303)
    if not pending or not code or not secrets.compare_digest(pending["state"], state):
        return RedirectResponse("/?notice=expired", 303)
    try:
        tokens, who = await google.exchange(code, pending["verifier"])
    except google.GoogleError:
        return RedirectResponse("/?notice=google", 303)
    email = str(who.get("email", "")).lower()
    if not who.get("email_verified") or email not in config.ALLOWED_EMAILS:
        request.session.clear()
        return RedirectResponse("/?notice=not_allowed", 303)
    uid = account(email, who.get("name"))
    if "uid" in pending:
        if pending["uid"] != uid:
            return RedirectResponse("/?notice=other_account", 303)
        google.store_grant(uid, tokens)
    begin(request, uid)
    return RedirectResponse("/", 303)


@router.post("/auth/logout")
async def logout(request: Request):
    # The cookie holds the session, so remember which ones have ended: a copy of the cookie must stop working too.
    if sid := request.session.get("sid"):
        db.run("INSERT OR IGNORE INTO ended_sessions VALUES(?,?)", sid, db.now())
    month_ago = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds")
    db.run("DELETE FROM ended_sessions WHERE at<?", month_ago)  # cookies last 30 days
    request.session.clear()
    return {}


@router.get("/api/me")
async def me(user: User):
    return {
        "name": user["name"], "email": user["email"], "lang": user["lang"], "demo": config.DEMO_MODE, "ai": ai.enabled(),
        "fares": flights.source(), "features": google.features(user),
        "drive": drive_copy.status(user["id"]), "find_places": bool(user["find_places"]),
        "home": config.HOME_AIRPORT, "currency": config.CURRENCY, "sites": config.HK_SITES,
        "check_hours": round(monitor.check_interval().total_seconds() / 3600, 1), "scan_hours": config.SCAN_HOURS,
        "lookups": [flights.used_quota("fares"), config.MONTHLY_SEARCH_LIMIT],
        "scans": [flights.used_quota("scans"), config.MONTHLY_SCAN_LIMIT],
    } | news(user["id"])


@router.delete("/api/google")
async def disconnect_google(user: User):
    await google.disconnect(user["id"])
    return {}
