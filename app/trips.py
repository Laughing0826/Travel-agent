"""Trips, plan items and the checks that catch gaps in a plan."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, db, places
from .i18n import short_date, tr
from .models import Draft, ItemIn, TripIn

STARTER_CHECKLIST = [
    "Passport valid for 6+ months after the return date",
    "Entry rules and visa checked on the official site",
    "Travel insurance",
    "Mobile data (eSIM or roaming)",
    "Online check-in",
    "Bookings saved offline",
]


class NotFound(Exception):
    pass


def today() -> date:
    return datetime.now(ZoneInfo(config.TIMEZONE)).date()


def owned_trip(user_id: int, trip_id: int) -> dict:
    trip = db.one("SELECT * FROM trips WHERE id=? AND user_id=?", trip_id, user_id)
    if not trip:
        raise NotFound(tr("That trip doesn't exist."))
    return trip


def owned_item(user_id: int, item_id: int) -> dict:
    item = db.one("SELECT i.* FROM items i JOIN trips t ON t.id=i.trip_id WHERE i.id=? AND t.user_id=?",
                  item_id, user_id)
    if not item:
        raise NotFound(tr("That plan item doesn't exist."))
    return item


def list_trips(user_id: int) -> list[dict]:
    return db.rows(
        "SELECT t.*, (SELECT COUNT(*) FROM items WHERE trip_id=t.id) AS item_count FROM trips t "
        "WHERE user_id=? ORDER BY COALESCE(end_date, '9999') < ?, COALESCE(start_date, '9999')",
        user_id, today().isoformat())


def trip_items(trip_id: int) -> list[dict]:
    return db.rows("SELECT * FROM items WHERE trip_id=? "
                   "ORDER BY day IS NULL, day, start_time IS NULL, start_time, id", trip_id)


def get_trip(user_id: int, trip_id: int) -> dict:
    trip = owned_trip(user_id, trip_id)
    trip["items"] = trip_items(trip_id)
    trip["checklist"] = db.rows("SELECT id,text,done FROM checklist WHERE trip_id=? ORDER BY id", trip_id)
    trip["watch_ids"] = [r["id"] for r in db.rows("SELECT id FROM watches WHERE trip_id=?", trip_id)]
    trip["spend"] = spend(trip, trip["items"])
    trip["checks"] = checks(trip, trip["items"])
    trip["airports"] = places.airports_in(trip["destination"] or trip["title"])
    return trip


def create_trip(user_id: int, data: TripIn, checklist: list[str] | None = None) -> int:
    values = data.model_dump()
    values["currency"] = values["currency"] or config.CURRENCY
    values["timezone"] = values["timezone"] or places.zone(values["destination"] or "")
    trip_id = db.insert("trips", user_id=user_id, created_at=db.now(), **values)
    seen = set()
    for text in [tr(x) for x in STARTER_CHECKLIST] + (checklist or []):
        text = text.strip()[:300]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            db.insert("checklist", trip_id=trip_id, text=text)
    return trip_id


def update_trip(user_id: int, trip_id: int, data: TripIn) -> None:
    old = owned_trip(user_id, trip_id)
    values = data.model_dump()
    values["currency"] = values["currency"] or config.CURRENCY
    guessed = old["timezone"] and old["timezone"] == places.zone(old["destination"] or "")
    if not values["timezone"] or (guessed and values["timezone"] == old["timezone"]):
        values["timezone"] = places.zone(values["destination"] or "") or values["timezone"]
    if values["currency"] != old["currency"] and db.one("SELECT 1 AS x FROM expenses WHERE trip_id=?", trip_id):
        raise ValueError(tr("This trip already has expenses added up in {cur}, so its currency can't change.",
                            cur=old["currency"]))
    db.update("trips", trip_id, **values)


def add_item(user_id: int, trip_id: int, data: ItemIn) -> int:
    owned_trip(user_id, trip_id)
    fields = data.model_dump()
    lat, lon = fields.pop("lat", None), fields.pop("lon", None)
    item_id = db.insert("items", trip_id=trip_id, **fields)
    if lat is not None and lon is not None:
        db.run("INSERT INTO pins VALUES(?,?,?,?)", item_id, lat, lon, (data.location or "").strip())
    return item_id


def update_item(user_id: int, item_id: int, data: ItemIn) -> None:
    owned_item(user_id, item_id)
    db.update("items", item_id, **data.model_dump())


def merge_item(user_id: int, item_id: int, changes: dict) -> None:
    """Change some fields and re-validate the whole item."""
    current = owned_item(user_id, item_id)
    merged = {k: current[k] for k in ItemIn.model_fields} | changes
    update_item(user_id, item_id, ItemIn(**merged))


def save_draft(user_id: int, draft: Draft, trip_id: int | None) -> tuple[int, int, int]:
    """Store an approved draft. Returns the trip, items added, and duplicates left out."""
    if trip_id is None:
        trip_id = create_trip(user_id, draft.trip, draft.checklist)
    else:
        owned_trip(user_id, trip_id)
    seen = {(i["day"], i["start_time"], i["title"].casefold()) for i in trip_items(trip_id)}
    added = skipped = 0
    for item in draft.items:
        key = (item.day, item.start_time, item.title.casefold())
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        add_item(user_id, trip_id, item)
        added += 1
    return trip_id, added, skipped


# ---------- money and gaps ----------

def spend(trip: dict, items: list[dict]) -> dict:
    totals: dict[str, float] = defaultdict(float)
    booked = 0.0
    for i in items:
        if i["cost"]:
            cur = i["currency"] or trip["currency"]
            totals[cur] += i["cost"]
            if cur == trip["currency"] and i["booked"]:
                booked += i["cost"]
    planned = totals.pop(trip["currency"], 0.0)
    return {"currency": trip["currency"], "planned": planned, "booked": booked,
            "budget": trip["budget"], "other": dict(totals)}


def moments(item: dict, trip: dict) -> tuple[datetime | None, datetime | None]:
    """Start and end of a timed item, as real instants across time zones."""
    if not (item["day"] and item["start_time"]):
        return None, None
    tz = item["tz"] or trip["timezone"] or config.TIMEZONE
    start = datetime.fromisoformat(f"{item['day']}T{item['start_time']}").replace(tzinfo=ZoneInfo(tz))
    if not item["end_time"]:
        return start, None
    end = datetime.fromisoformat(f"{item['end_day'] or item['day']}T{item['end_time']}")
    end = end.replace(tzinfo=ZoneInfo(item["end_tz"] or tz))
    if end <= start and not item["end_day"]:
        end += timedelta(days=1)  # "23:30 to 01:00"
    return start, (end if end > start else None)


def _ranges(days: list[date]) -> str:
    groups: list[list[date]] = []
    for d in days:
        if groups and d - groups[-1][-1] == timedelta(days=1):
            groups[-1].append(d)
        else:
            groups.append([d])
    return tr(", ").join(short_date(g[0]) if len(g) == 1 else
                     tr("{a} to {b}", a=short_date(g[0]), b=short_date(g[-1])) for g in groups)


def checks(trip: dict, items: list[dict]) -> list[dict]:
    out: list[dict] = []
    warn = lambda text: out.append({"level": "warning", "text": text})
    info = lambda text: out.append({"level": "info", "text": text})

    timed = []
    for i in items:
        if i["kind"] != "hotel":
            start, end = moments(i, trip)
            if start and end:
                timed.append((start, end, i))
    timed.sort(key=lambda t: t[0])
    latest = None
    for t in timed:
        if latest and t[0] < latest[1]:
            warn(tr("“{b}” starts before “{a}” ends on {day}.", a=latest[2]["title"], b=t[2]["title"],
                    day=short_date(date.fromisoformat(t[2]["day"]))))
        if latest is None or t[1] > latest[1]:
            latest = t

    if trip["start_date"] and trip["end_date"]:
        first, last = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
        for i in items:
            if i["day"] and not (trip["start_date"] <= i["day"] <= trip["end_date"]):
                warn(tr("“{title}” is on {day}, outside the trip dates.", title=i["title"],
                        day=short_date(date.fromisoformat(i["day"]))))
        if items and (last - first).days <= 90:
            days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
            nights, empty = [], []
            for d in days:
                iso = d.isoformat()
                covered = any(
                    i["day"] and i["day"] <= iso and (iso < i["end_day"] if i["end_day"] else i["day"] == iso)
                    for i in items if i["kind"] == "hotel")
                in_transit = any(i["day"] and i["end_day"] and i["day"] <= iso < i["end_day"]
                                 for i in items if i["kind"] in ("flight", "transport"))
                if d != last and not covered and not in_transit:
                    nights.append(d)
                if not any(i["day"] == iso for i in items) and not in_transit:
                    empty.append(d)
            if nights:
                warn(tr("No place to stay for the night of {days}.", days=_ranges(nights)))
            if empty:
                info(tr("Nothing planned on {days}.", days=_ranges(empty)))

        left = (first - today()).days
        loose = [i["title"] for i in items if i["kind"] in ("flight", "hotel") and not i["booked"]]
        if loose and 0 <= left <= 30:
            names = ", ".join(loose[:4])
            if len(loose) > 4:
                warn(tr("{n} days to go and not marked as booked: {items} and {more} more.",
                        n=left, items=names, more=len(loose) - 4))
            else:
                warn(tr("{n} days to go and not marked as booked: {items}.", n=left, items=names))

    if trip["destination"] and not trip["timezone"] and any(i["start_time"] and not i["tz"] for i in items):
        info(tr("This trip has no time zone, so times count as {zone} time. Add one under Edit trip.",
                zone=config.TIMEZONE.rsplit("/", 1)[-1].replace("_", " ")))
    undated = sum(1 for i in items if not i["day"])
    if undated:
        info(tr("{n} item(s) with no date yet.", n=undated))
    s = spend(trip, items)
    if s["budget"] and s["planned"] > s["budget"]:
        warn(tr("Planned costs are {amount} over budget.", amount=f"{s['currency']} {s['planned'] - s['budget']:,.0f}"))
    if s["other"]:
        info(tr("Not counted in the total: {amounts}. Costs in other currencies aren't converted.",
                amounts=", ".join(f"{c} {v:,.0f}" for c, v in s["other"].items())))
    return out
