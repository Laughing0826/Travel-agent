"""Google sign-in, Calendar, Gmail and Drive.

Sign-in asks only for name and email. Each extra permission is asked for separately,
when the user turns that feature on.
"""
import base64
import hashlib
import html
import re
import secrets
import time
from datetime import date, timedelta
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from . import config, db, trips
from .i18n import tr

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
DRIVE = "https://www.googleapis.com/drive/v3/files"

LOGIN_SCOPE = "openid email profile"
FEATURES = {
    "calendar": "https://www.googleapis.com/auth/calendar.events",
    "email_alerts": "https://www.googleapis.com/auth/gmail.send",
    "drive_save": "https://www.googleapis.com/auth/drive.file",  # only files this app made
    "drive": "https://www.googleapis.com/auth/drive.readonly",
    "gmail": "https://www.googleapis.com/auth/gmail.readonly",
}
MAX_FILE = 80 * 1024 * 1024
_access: dict[int, tuple[str, float]] = {}


class GoogleError(Exception):
    pass


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"tokens:" + config.SECRET_KEY.encode()).digest()))


def auth_request(scope: str, *, offline: bool, email: str | None) -> tuple[str, dict]:
    """The URL to send the browser to, and what to remember until it comes back."""
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": f"{config.BASE_URL}/auth/callback",
        "response_type": "code", "scope": scope, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if offline:
        params |= {"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"}
    if email:
        params["login_hint"] = email
    return f"{AUTH_URL}?{urlencode(params)}", {"state": state, "verifier": verifier}


async def exchange(code: str, verifier: str) -> tuple[dict, dict]:
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.post(TOKEN_URL, data={
            "code": code, "client_id": config.GOOGLE_CLIENT_ID, "client_secret": config.GOOGLE_CLIENT_SECRET,
            "redirect_uri": f"{config.BASE_URL}/auth/callback", "grant_type": "authorization_code",
            "code_verifier": verifier})
        if r.status_code != 200:
            raise GoogleError(tr("Google didn't accept the sign-in. Try again."))
        tokens = r.json()
        who = await http.get(USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        if who.status_code != 200:
            raise GoogleError(tr("Google didn't return your profile. Try again."))
    return tokens, who.json()


def store_grant(user_id: int, tokens: dict) -> None:
    if tokens.get("refresh_token"):
        db.run("UPDATE users SET refresh_token=?, scopes=? WHERE id=?",
               _box().encrypt(tokens["refresh_token"].encode()).decode(), tokens.get("scope", ""), user_id)
        _access.pop(user_id, None)


def features(user: dict) -> dict[str, bool]:
    granted = set((user["scopes"] or "").split()) if user["refresh_token"] else set()
    return {name: scope in granted for name, scope in FEATURES.items()}


def _lost(user: dict) -> None:
    """The connection has ended without the user asking for it. Say so in the app, since email can't."""
    names = {"email_alerts": tr("Gmail reminders"), "drive_save": tr("saving to Google Drive"),
             "calendar": tr("Google Calendar"), "drive": tr("importing from Google Drive"),
             "gmail": tr("importing from Gmail")}
    stopped = [names[k] for k, on in features(user).items() if on]
    db.run("UPDATE users SET refresh_token=NULL, scopes='' WHERE id=?", user["id"])
    _access.pop(user["id"], None)
    db.insert("alerts", user_id=user["id"], kind="google", title=tr("Google has disconnected"), created_at=db.now(),
              body=tr("These have stopped: {names}. Turn them on again in Settings. Fares are still being watched, "
                      "and reminders still show in the app.", names=tr(", ").join(stopped)))


async def _token(user_id: int, feature: str) -> str:
    user = db.one("SELECT * FROM users WHERE id=?", user_id)
    if not user or not features(user)[feature]:
        raise GoogleError(tr("Connect this Google feature in Settings first."))
    cached = _access.get(user_id)
    if cached and cached[1] > time.time():
        return cached[0]
    try:
        refresh = _box().decrypt(user["refresh_token"].encode()).decode()
    except InvalidToken:
        _lost(user)
        raise GoogleError(tr("The saved Google connection can't be read. Reconnect it in Settings.")) from None
    try:
        async with httpx.AsyncClient(timeout=20) as http:
            r = await http.post(TOKEN_URL, data={
                "refresh_token": refresh, "client_id": config.GOOGLE_CLIENT_ID,
                "client_secret": config.GOOGLE_CLIENT_SECRET, "grant_type": "refresh_token"})
    except httpx.HTTPError:
        raise GoogleError(tr("Couldn't reach Google. Try again.")) from None
    if r.status_code == 400 and "invalid_grant" in r.text:
        _lost(user)
        raise GoogleError(tr("Google ended the connection. Reconnect it in Settings."))
    if r.status_code != 200:
        raise GoogleError(tr("Google sign-in is not answering. Try again in a few minutes."))
    body = r.json()
    _access[user_id] = (body["access_token"], time.time() + body.get("expires_in", 3600) - 120)
    return body["access_token"]


async def _call(user_id: int, feature: str, method: str, url: str, *, ok=(200, 204), headers=None, **kw) -> httpx.Response:
    token = await _token(user_id, feature)
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as http:
            r = await http.request(method, url, headers={"Authorization": f"Bearer {token}"} | (headers or {}), **kw)
    except httpx.HTTPError:
        raise GoogleError(tr("Couldn't reach Google. Try again.")) from None
    if r.status_code not in ok:
        try:
            reason = r.json()["error"]["message"]
        except Exception:
            reason = f"status {r.status_code}"
        raise GoogleError(tr("Google refused the request: {reason}", reason=reason))
    return r


async def disconnect(user_id: int) -> None:
    user = db.one("SELECT refresh_token FROM users WHERE id=?", user_id)
    if user and user["refresh_token"]:
        try:
            token = _box().decrypt(user["refresh_token"].encode()).decode()
            async with httpx.AsyncClient(timeout=20) as http:
                await http.post("https://oauth2.googleapis.com/revoke", data={"token": token})
        except (InvalidToken, httpx.HTTPError):
            pass  # the local copy is deleted either way
    db.run("UPDATE users SET refresh_token=NULL, scopes='' WHERE id=?", user_id)
    db.run("DELETE FROM kv WHERE key=?", f"drive:{user_id}")  # what was last saved
    _access.pop(user_id, None)


# ---------- Calendar ----------

def event_body(item: dict, trip: dict) -> dict | None:
    if not item["day"]:
        return None
    lines = [item["details"], tr("Booking reference: {ref}", ref=item["confirmation"]) if item["confirmation"] else None,
             tr("Trip: {title}", title=trip["title"])]
    body = {"summary": item["title"], "location": item["location"] or "",
            "description": "\n".join(x for x in lines if x)}
    start, end = trips.moments(item, trip)
    if start and item["kind"] != "hotel":
        end = end or start + timedelta(hours=1)
        body["start"] = {"dateTime": start.isoformat(), "timeZone": start.tzinfo.key, "date": None}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": end.tzinfo.key, "date": None}
    else:
        last = item["end_day"] or item["day"]
        if item["kind"] != "hotel" or last == item["day"]:  # all-day events end the day after
            last = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
        body["start"] = {"date": item["day"], "dateTime": None, "timeZone": None}
        body["end"] = {"date": last, "dateTime": None, "timeZone": None}
        if item["kind"] == "hotel":
            body["transparency"] = "transparent"
    return body


async def sync_trip(user_id: int, trip_id: int) -> dict:
    trip = trips.owned_trip(user_id, trip_id)
    created = updated = skipped = 0
    for item in trips.trip_items(trip_id):
        body = event_body(item, trip)
        if not body:
            skipped += 1
            continue
        if item["calendar_event_id"]:
            r = await _call(user_id, "calendar", "PATCH", f"{CAL}/{item['calendar_event_id']}",
                            json=body, ok=(200, 404, 410))
            if r.status_code == 200 and r.json().get("status") != "cancelled":
                updated += 1
                continue
        r = await _call(user_id, "calendar", "POST", CAL, json=body)
        db.update("items", item["id"], calendar_event_id=r.json()["id"])
        created += 1
    return {"created": created, "updated": updated, "skipped": skipped}


async def remove_event(user_id: int, event_id: str) -> None:
    await _call(user_id, "calendar", "DELETE", f"{CAL}/{event_id}", ok=(200, 204, 404, 410))


# ---------- Gmail ----------

async def send_to_self(user_id: int, subject: str, body: str) -> None:
    """The only email this app can send: to the signed-in user, from themselves."""
    user = db.one("SELECT email FROM users WHERE id=?", user_id)
    msg = EmailMessage()
    msg["To"] = msg["From"] = user["email"]
    msg["Subject"] = re.sub(r"[\r\n]+", " ", subject)
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    await _call(user_id, "email_alerts", "POST", f"{GMAIL}/send", json={"raw": raw})


BOOKING_QUERY = ('newer_than:1y -category:promotions -from:me '
                 '{subject:itinerary subject:"e-ticket" subject:"booking confirmation" subject:"booking confirmed" '
                 'subject:"reservation confirmed" subject:行程 subject:電子機票 subject:訂單 subject:預訂確認}')


def _header(message: dict, name: str) -> str:
    return next((h["value"] for h in message["payload"].get("headers", []) if h["name"].lower() == name), "")


async def booking_emails(user_id: int) -> list[dict]:
    r = await _call(user_id, "gmail", "GET", GMAIL, params={"q": BOOKING_QUERY, "maxResults": 20})
    out = []
    for m in r.json().get("messages", []):
        d = (await _call(user_id, "gmail", "GET", f"{GMAIL}/{m['id']}",
                         params=[("format", "metadata"), ("metadataHeaders", "Subject"),
                                 ("metadataHeaders", "From"), ("metadataHeaders", "Date")])).json()
        out.append({"id": m["id"], "name": _header(d, "subject") or tr("(no subject)"),
                    "note": f"{_header(d, 'from')}, {_header(d, 'date')}"})
    return out


def strip_html(markup: str) -> str:
    markup = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", markup)
    markup = re.sub(r"(?i)<(br|/p|/tr|/div|/li|/h\d)\b[^>]*>", "\n", markup)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", markup))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\xa0]+", " ", text)).strip()


def _parts(part: dict):
    yield part
    for p in part.get("parts", []):
        yield from _parts(p)


async def email_text(user_id: int, message_id: str) -> tuple[str, bytes]:
    if not re.fullmatch(r"[0-9a-zA-Z]+", message_id):
        raise GoogleError(tr("That isn't a Gmail message."))
    m = (await _call(user_id, "gmail", "GET", f"{GMAIL}/{message_id}", params={"format": "full"})).json()
    found: dict[str, str] = {}
    for p in _parts(m["payload"]):
        data = p.get("body", {}).get("data")
        if data and p.get("mimeType") in ("text/plain", "text/html"):
            text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            found.setdefault(p["mimeType"], text)
    # Airlines often send an empty or useless plain-text part, so take the longer one.
    body = max(found.get("text/plain", "").strip(), strip_html(found.get("text/html", "")), key=len)
    if not body:
        raise GoogleError(tr("That email has no readable text."))
    subject = _header(m, "subject")
    return "email.txt", f"Subject: {subject}\nDate: {_header(m, 'date')}\n\n{body}".encode()


# ---------- Drive ----------

EXPORTS = {
    "application/vnd.google-apps.document": ("text/plain", ".txt"),
    "application/vnd.google-apps.spreadsheet":
        ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
}


async def drive_files(user_id: int, search: str) -> list[dict]:
    clause = "trashed=false and mimeType!='application/vnd.google-apps.folder'"
    terms = [search] if search.strip() else ["itinerary", "trip", "travel", "行程", "旅行"]
    names = " or ".join("name contains '" + t.replace("\\", "\\\\").replace("'", "\\'") + "'" for t in terms)
    r = await _call(user_id, "drive", "GET", DRIVE, params={
        "q": f"{clause} and ({names})", "orderBy": "modifiedTime desc", "pageSize": 25,
        "fields": "files(id,name,modifiedTime,size)"})
    return [{"id": f["id"], "name": f["name"], "note": tr("Changed {day}", day=f["modifiedTime"][:10])}
            for f in r.json().get("files", [])]


async def drive_download(user_id: int, file_id: str) -> tuple[str, bytes]:
    if not re.fullmatch(r"[\w-]+", file_id):
        raise GoogleError(tr("That isn't a Drive file."))
    meta = (await _call(user_id, "drive", "GET", f"{DRIVE}/{file_id}",
                        params={"fields": "name,mimeType,size"})).json()
    if int(meta.get("size", 0)) > MAX_FILE:
        raise GoogleError(tr("“{name}” is over 80 MB. Compress it, or upload only the itinerary pages.", name=meta["name"]))
    if meta["mimeType"] == "application/vnd.google-apps.map":
        raise GoogleError(tr("Google doesn't let apps read a My Maps map from Drive. In My Maps, open the map's menu, "
                             "choose “Export to KML/KMZ”, and import that file."))
    export = EXPORTS.get(meta["mimeType"])
    if export:
        r = await _call(user_id, "drive", "GET", f"{DRIVE}/{file_id}/export", params={"mimeType": export[0]})
        return meta["name"] + export[1], r.content
    r = await _call(user_id, "drive", "GET", f"{DRIVE}/{file_id}", params={"alt": "media"})
    return meta["name"], r.content
