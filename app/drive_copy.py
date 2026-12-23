"""Keeps a copy of every trip in the user's Google Drive.

One folder per trip, holding a Google Sheet and the receipt photos. The copy goes one way: the app never reads it
back. The permission only covers files this app made, so it can't see anything else in the Drive.
"""
import asyncio
import hashlib
import json
import logging
import secrets
import time
from collections import defaultdict

from . import db, google, monitor, trips, workbook
from .google import DRIVE
from .i18n import tr

log = logging.getLogger(__name__)
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
SHEET = "application/vnd.google-apps.spreadsheet"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EVERY, WAIT = 20, 600  # seconds between looks for changes, and after a problem
_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
_retry: dict[int, float] = {}


# ---------- what's been saved ----------

def _state(user_id: int) -> dict:
    return json.loads(db.kv_get(f"drive:{user_id}") or "{}")


def _note(user_id: int, **changes) -> None:
    db.kv_set(f"drive:{user_id}", json.dumps(_state(user_id) | changes))


def status(user_id: int) -> dict:
    root = db.one("SELECT file_id FROM drive_files WHERE user_id=? AND kind='root'", user_id)
    s = _state(user_id)
    return {"saved": s.get("saved"), "error": s.get("error"),
            "url": f"https://drive.google.com/drive/folders/{root['file_id']}" if root else None}


def trip_url(user_id: int, trip_id: int) -> str | None:
    r = db.one("SELECT file_id FROM drive_files WHERE user_id=? AND kind='sheet' AND ref=?", user_id, trip_id)
    return f"https://docs.google.com/spreadsheets/d/{r['file_id']}/edit" if r else None


def _known(user_id: int, kind: str, ref: int) -> dict | None:
    return db.one("SELECT * FROM drive_files WHERE user_id=? AND kind=? AND ref=?", user_id, kind, ref)


def _remember(user_id: int, trip_id: int | None, kind: str, ref: int, file_id: str, digest: str) -> None:
    db.run("INSERT INTO drive_files(user_id,trip_id,kind,ref,file_id,digest) VALUES(?,?,?,?,?,?) "
           "ON CONFLICT(user_id,kind,ref) DO UPDATE SET file_id=excluded.file_id, digest=excluded.digest, "
           "trip_id=excluded.trip_id", user_id, trip_id, kind, ref, file_id, digest)


# ---------- talking to Drive ----------

async def _meta(user_id: int, method: str, url: str, **kw) -> dict | None:
    """The file's details, or None when it's gone or in the bin."""
    r = await google._call(user_id, "drive_save", method, url, ok=(200, 404),
                           params={"fields": "id,trashed"}, **kw)
    body = r.json() if r.status_code == 200 else {"trashed": True}
    return None if body.get("trashed") else body


async def _upload(user_id: int, meta: dict, media: str, data: bytes, file_id: str | None = None) -> str | None:
    edge = secrets.token_hex(16)
    body = (f"--{edge}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{edge}\r\nContent-Type: {media}\r\n\r\n").encode() + data + f"\r\n--{edge}--\r\n".encode()
    r = await google._call(
        user_id, "drive_save", "PATCH" if file_id else "POST", f"{UPLOAD}/{file_id}" if file_id else UPLOAD,
        ok=(200, 404) if file_id else (200,), params={"uploadType": "multipart", "fields": "id,trashed"},
        headers={"Content-Type": f"multipart/related; boundary={edge}"}, content=body)
    body = r.json() if r.status_code == 200 else {"trashed": True}
    return None if body.get("trashed") else body["id"]


async def _folder(user_id: int, kind: str, trip_id: int | None, name: str, parent: str | None) -> str:
    """The folder's id. If the user deleted it, what was in it is forgotten and a new one is made."""
    ref = trip_id or 0
    old = _known(user_id, kind, ref)
    if old:
        renamed = old["digest"] != name
        found = await _meta(user_id, "PATCH" if renamed else "GET", f"{DRIVE}/{old['file_id']}",
                            **({"json": {"name": name}} if renamed else {}))
        if found:
            _remember(user_id, trip_id, kind, ref, old["file_id"], name)
            return old["file_id"]
        if trip_id:
            db.run("DELETE FROM drive_files WHERE user_id=? AND trip_id=?", user_id, trip_id)
        else:
            db.run("DELETE FROM drive_files WHERE user_id=?", user_id)
    made = await _meta(user_id, "POST", DRIVE, json={
        "name": name, "mimeType": FOLDER, **({"parents": [parent]} if parent else {})})
    if not made:
        raise google.GoogleError(tr("Google Drive didn't create the folder. Try again."))
    _remember(user_id, trip_id, kind, ref, made["id"], name)
    return made["id"]


# ---------- saving ----------

async def _save_trip(user_id: int, trip: dict, force: bool) -> bool:
    content = workbook.tabs(user_id, trip["id"])
    digest = hashlib.sha256(json.dumps([trip["title"], content], ensure_ascii=False).encode()).hexdigest()
    photos = {}
    for p in db.rows("SELECT r.id, r.media, r.created_at, LENGTH(r.data) AS size, e.day, e.title FROM receipts r "
                     "JOIN expenses e ON e.id=r.expense_id WHERE r.trip_id=?", trip["id"]):
        name = f"{p['day']} {p['title']}.{p['media'].split('/')[1].replace('jpeg', 'jpg')}"
        photos[p["id"]] = {"name": name, "media": p["media"], "same": f"{p['created_at']} {p['size']}"}
    saved = lambda: {r["ref"]: r for r in db.rows(
        "SELECT * FROM drive_files WHERE user_id=? AND trip_id=? AND kind='photo'", user_id, trip["id"])}
    mark = lambda p: f"{p['same']}\n{p['name']}"
    sheet, before = _known(user_id, "sheet", trip["id"]), saved()
    if not force and sheet and sheet["digest"] == digest and before.keys() == photos.keys() \
            and all(before[k]["digest"] == mark(p) for k, p in photos.items()):
        return False

    root = await _folder(user_id, "root", None, tr("Travel agent"), None)
    folder = await _folder(user_id, "folder", trip["id"], trip["title"], root)
    sheet, before = _known(user_id, "sheet", trip["id"]), saved()  # forgotten if the folder was deleted
    if force or not sheet or sheet["digest"] != digest:
        data = await asyncio.to_thread(workbook.build, content)
        file_id = await _upload(user_id, {"name": trip["title"]}, XLSX, data, sheet["file_id"]) if sheet else None
        if not file_id:
            file_id = await _upload(user_id, {"name": trip["title"], "mimeType": SHEET, "parents": [folder]}, XLSX, data)
        _remember(user_id, trip["id"], "sheet", trip["id"], file_id, digest)

    for key, p in photos.items():
        old = before.get(key)
        if old and old["digest"] == mark(p) and not force:
            continue
        file_id = None
        if old and old["digest"].split("\n")[0] == p["same"]:  # the same photo, so only its name can be out of date
            found = await _meta(user_id, "PATCH", f"{DRIVE}/{old['file_id']}", json={"name": p["name"]})
            file_id = found and found["id"]
        if not file_id:
            photo = db.one("SELECT data FROM receipts WHERE id=?", key)
            if not photo:
                continue
            if old:
                await _meta(user_id, "PATCH", f"{DRIVE}/{old['file_id']}", json={"trashed": True})
            file_id = await _upload(user_id, {"name": p["name"], "parents": [folder]}, p["media"], photo["data"])
        _remember(user_id, trip["id"], "photo", key, file_id, mark(p))
    for key in before.keys() - photos.keys():  # removed in the app, so moved to the Drive bin
        await _meta(user_id, "PATCH", f"{DRIVE}/{before[key]['file_id']}", json={"trashed": True})
        db.run("DELETE FROM drive_files WHERE user_id=? AND kind='photo' AND ref=?", user_id, key)
    return True


async def save_all(user_id: int, *, force: bool = False) -> None:
    """Save whatever has changed. A deleted trip's copy is left alone: it may be the only one."""
    async with _locks[user_id]:
        monitor.speak_for(user_id)
        try:
            changed = False
            for trip in trips.list_trips(user_id):
                changed |= await _save_trip(user_id, trip, force)
        except google.GoogleError as e:
            _retry[user_id] = time.monotonic() + WAIT
            _note(user_id, on=True, error=str(e))
            raise
        _retry.pop(user_id, None)
        if changed or force or _state(user_id).get("error") or not _state(user_id).get("on"):
            _note(user_id, on=True, error=None, **({"saved": db.now()} if changed or force else {}))


async def tick() -> None:
    for user in db.rows("SELECT * FROM users"):
        uid = user["id"]
        if google.features(user)["drive_save"]:
            if _retry.get(uid, 0) > time.monotonic():
                continue
            try:
                await save_all(uid)
            except google.GoogleError as e:
                log.warning("The Drive copy for user %s wasn't updated: %s", uid, e)
            except Exception:  # such as a trip deleted halfway through; other people's copies still go ahead
                _retry[uid] = time.monotonic() + EVERY * 3
                log.exception("The Drive copy for user %s will be tried again", uid)
        elif _state(uid).get("on"):  # Google ended the connection; the user didn't switch it off
            _note(uid, on=False)
            monitor.speak_for(uid)
            await monitor.raise_alert(uid, "drive", tr("Saving to Google Drive has stopped"),
                                      tr("Google ended the connection. Turn it on again in Settings to keep the copy "
                                         "in your Drive up to date. Your trips are still safe in the app."))


async def run_forever() -> None:
    while True:
        try:
            await tick()
        except Exception:
            log.exception("The Drive copy hit a problem and will try again")
        await asyncio.sleep(EVERY)
