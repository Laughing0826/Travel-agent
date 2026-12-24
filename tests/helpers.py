from datetime import timedelta

from app import monitor, trips
from app.models import TripIn, WatchIn


def day(n):
    return (trips.today() + timedelta(days=n)).isoformat()


def make_trip(uid, **kw):
    return trips.create_trip(uid, TripIn(**{"title": "Tokyo", "start_date": day(60), "end_date": day(63),
                                            "timezone": "Asia/Tokyo"} | kw))


def make_watch(uid, **kw):
    return monitor.create_watch(uid, WatchIn(**{"origin": "hkg", "destination": "NRT", "depart_date": day(60),
                                                "return_date": day(65)} | kw))


def _group(web, **trip):
    t = web.post("/api/trips", json={"title": "北海道", "currency": "JPY"} | trip).json()["id"]
    alex = web.post(f"/api/trips/{t}/people", json={"name": "Alex"}).json()["id"]
    me = next(p["id"] for p in web.get(f"/api/trips/{t}/spending").json()["people"] if p["is_me"])

    def add(**e):
        body = {"title": "x", "day": "2026-08-04", "payer_id": me, "shares": {me: 1, alex: 1}} | e
        return web.post(f"/api/trips/{t}/expenses", json=body)
    return t, me, alex, add, lambda: web.get(f"/api/trips/{t}/spending").json()


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200
