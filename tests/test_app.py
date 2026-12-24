import asyncio
import io
import json

import pytest
from fastapi.testclient import TestClient

from app import config, db, drive_copy, google, main, trips
from app.models import ItemIn
from app.routes.account import account
from helpers import JPEG, _group, day, make_trip, make_watch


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


def _book(data):
    from openpyxl import load_workbook
    return load_workbook(io.BytesIO(data))


def test_trip_downloads_as_excel(web):
    t, me, alex, add, now = _group(web, title="日本 / 行")
    web.post(f"/api/trips/{t}/items", json={"title": '=HYPERLINK("http://x","y")', "day": "2026-08-04", "cost": 5, "details": "a\x0bb"})
    add(amount=101, title="Ramen")
    r = web.get(f"/api/trips/{t}/trip.xlsx")
    assert "filename*=UTF-8''%E6%97%A5%E6%9C%AC%20%2F%20" in r.headers["content-disposition"]
    book = _book(r.content)
    assert book.sheetnames == ["Trip", "Plan", "Spending", "Who owes whom", "Checklist"]
    plan = book["Plan"]
    assert plan["F2"].data_type == "s" and plan["F2"].value.startswith("=HYPERLINK")  # words, not a formula
    assert plan["A2"].value.date().isoformat() == "2026-08-04" and plan["L2"].value == "ab"
    row = [c.value for c in book["Spending"][2]]
    assert row[2] == "Ramen" and row[4] == 101 and sum(row[-2:]) == row[7]


class FakeDrive:
    """Google's side of the Drive calls, strict about their format."""

    def __init__(self, monkeypatch):
        import httpx
        self.files, self.calls, self.down = {}, [], None
        real = httpx.AsyncClient
        monkeypatch.setattr(google.httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(self.answer), **kw))

    def binned(self, f):
        return f["trashed"] or any(self.binned(self.files[p]) for p in f["parents"])

    def answer(self, request):
        import email
        import httpx
        assert request.headers["authorization"] == "Bearer tok"
        path, up = request.url.path, "/upload" in request.url.path
        self.calls.append((request.method, path))
        if self.down:
            return httpx.Response(self.down, json={"error": {"message": "nope"}})
        fid = path.split("/files/")[1] if "/files/" in path else None
        meta, data = {}, None
        if up:
            assert request.url.params["uploadType"] == "multipart"
            raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.content
            first, second = email.message_from_bytes(raw).get_payload()
            meta, data = json.loads(first.get_payload(decode=True)), second.get_payload(decode=True)
        elif request.content:
            meta = json.loads(request.content)
        if fid and fid not in self.files:
            return httpx.Response(404, json={"error": {"message": "File not found"}})
        if not fid:
            fid = f"id{len(self.files)}"
            self.files[fid] = {"parents": [], "trashed": False}
        else:
            assert "parents" not in meta  # Drive refuses this on an update
        self.files[fid] |= meta | ({"data": data} if up else {})
        return httpx.Response(200, json={"id": fid, "trashed": self.binned(self.files[fid])})

    def shown(self):
        return {f["name"]: f for f in self.files.values() if not self.binned(f)}


@pytest.fixture
def drive(user, monkeypatch):
    db.update("users", user, refresh_token="x", scopes=google.FEATURES["drive_save"])
    monkeypatch.setitem(google._access, user, ("tok", float("inf")))
    drive_copy._retry.clear()
    return FakeDrive(monkeypatch)


def test_everything_entered_is_copied_to_drive(web, user, drive):
    save = lambda: asyncio.run(drive_copy.tick())
    t, me, alex, add, now = _group(web, title="Osaka")
    photo = web.post(f"/api/trips/{t}/receipts", files={"file": ("r.jpg", JPEG, "image/jpeg")}).json()["id"]
    e = add(amount=900, title="Ramen", receipt_id=photo).json()["id"]
    save()
    top, sheet, pic = drive.shown()["Travel agent"], None, drive.shown()["2026-08-04 Ramen.jpg"]
    sheet = next(f for f in drive.files.values() if f.get("mimeType") == drive_copy.SHEET)
    assert _book(sheet["data"])["Spending"]["C2"].value == "Ramen" and pic["data"] == JPEG
    folder = drive.files[sheet["parents"][0]]
    assert folder["name"] == "Osaka" and pic["parents"] == sheet["parents"] and drive.files[folder["parents"][0]] is top
    assert web.get("/api/me").json()["drive"]["saved"] and "docs.google.com" in web.get(f"/api/trips/{t}").json()["drive_url"]

    n = len(drive.calls)
    save()
    assert len(drive.calls) == n  # nothing changed, so Google isn't called
    made = len(drive.files)
    web.put(f"/api/expenses/{e}", json={"title": "Udon", "day": "2026-08-04", "amount": 800, "payer_id": me,
                                        "shares": {me: 1}, "receipt_id": photo})
    save()
    assert len(drive.files) == made and "2026-08-04 Udon.jpg" in drive.shown()  # updated in place
    assert _book(sheet["data"])["Spending"]["C2"].value == "Udon"
    web.delete(f"/api/expenses/{e}")
    save()
    assert pic["trashed"] and not db.rows("SELECT * FROM drive_files WHERE kind='photo'")


def test_drive_copy_survives_deletions_on_either_side(web, user, drive):
    save = lambda: asyncio.run(drive_copy.tick())
    t = web.post("/api/trips", json={"title": "One"}).json()["id"]
    save()
    next(f for f in drive.files.values() if f["name"] == "Travel agent")["trashed"] = True  # deleted in Drive
    web.post(f"/api/trips/{t}/checklist", json={"text": "Socks"})
    save()
    assert sorted(f["name"] for f in drive.files.values() if not drive.binned(f)) == ["One", "One", "Travel agent"]
    web.delete(f"/api/trips/{t}")  # deleted in the app: the copy stays, and a new trip never overwrites it
    kept = [f for f in drive.files.values() if not drive.binned(f)]
    assert web.post("/api/trips", json={"title": "Two"}).json()["id"] == t
    save()
    assert [f["name"] for f in kept] == ["Travel agent", "One", "One"] and "Two" in drive.shown()


def test_drive_problems_are_shown_and_retried(web, user, drive, monkeypatch):
    save = lambda: asyncio.run(drive_copy.tick())
    web.post("/api/trips", json={"title": "One"})
    drive.down = 500
    save()
    n = len(drive.calls)
    save()
    assert len(drive.calls) == n and "nope" in web.get("/api/me").json()["drive"]["error"]  # waits before trying again
    drive.down = None
    assert web.post("/api/drive/save").json()["error"] is None and "One" in drive.shown()


def test_switching_drive_off_on_purpose_raises_no_alert(web, user, drive, monkeypatch):
    asyncio.run(drive_copy.tick())
    db.update("users", user, refresh_token="unreadable")
    web.delete("/api/google")
    asyncio.run(drive_copy.tick())
    assert web.get("/api/alerts").json() == []


def test_one_persons_drive_problem_does_not_stop_the_others(web, user, drive, monkeypatch):
    first = db.insert("users", email="o@example.com", name="O", refresh_token="x", scopes=google.FEATURES["drive_save"])
    seen = []

    async def save_all(uid, **kw):
        seen.append(uid)
        raise RuntimeError("odd")
    monkeypatch.setattr(drive_copy, "save_all", save_all)
    asyncio.run(drive_copy.tick())
    assert sorted(seen) == sorted([user, first])
