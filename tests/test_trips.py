import pytest

from app import calendar_file, db, google, trips
from app.models import ItemIn
from helpers import day, make_trip


def test_checks_find_clashes_missing_nights_and_overspend(user):
    t = make_trip(user, budget=1000)
    trips.add_item(user, t, ItemIn(kind="hotel", title="Inn", day=day(60), end_day=day(62), cost=1500))
    trips.add_item(user, t, ItemIn(title="Museum", day=day(61), start_time="10:00", end_time="12:00"))
    trips.add_item(user, t, ItemIn(title="Lunch", day=day(61), start_time="11:30", end_time="13:00"))
    trips.add_item(user, t, ItemIn(title="Tour", day=day(70), cost=50, currency="usd"))
    text = " ".join(c["text"] for c in trips.get_trip(user, t)["checks"])
    assert "“Lunch” starts before “Museum” ends" in text
    assert "No place to stay for the night of" in text
    assert "500 over budget" in text
    assert "outside the trip dates" in text
    assert "USD 50" in text


def test_times_across_zones_do_not_clash(user):
    t = make_trip(user)
    trips.add_item(user, t, ItemIn(kind="flight", title="Out", day=day(60), start_time="09:00", end_time="14:00",
                                   tz="Asia/Hong_Kong", end_tz="Asia/Tokyo"))
    trips.add_item(user, t, ItemIn(title="Train", day=day(60), start_time="14:30", end_time="15:30"))
    assert not any("starts before" in c["text"] for c in trips.get_trip(user, t)["checks"])


def test_calendar_events(user):
    t = make_trip(user)
    trips.add_item(user, t, ItemIn(kind="hotel", title="Inn; east", day=day(60), end_day=day(62)))
    trips.add_item(user, t, ItemIn(title="Late show", day=day(61), start_time="23:30", end_time="01:00"))
    trip, items = trips.owned_trip(user, t), trips.trip_items(t)
    hotel, show = (google.event_body(i, trip) for i in items)
    assert hotel["end"]["date"] == day(62)
    assert show["end"]["dateTime"].startswith(day(62) + "T01:00")
    ics = calendar_file.build(trip, items, db.now())
    assert "SUMMARY:Inn\\; east" in ics and f"{day(61).replace('-', '')}T143000Z" in ics


@pytest.mark.parametrize("text, zone", [
    ("Tokyo", "Asia/Tokyo"), ("asia/tokyo", "Asia/Tokyo"), ("Osaka and Kyoto, Japan", "Asia/Tokyo"), ("Japan", "Asia/Tokyo"),
    ("大阪、京都", "Asia/Tokyo"), ("New York", "America/New_York"), ("Tokyo and Seoul", None), ("female", None), ("", None)])
def test_time_zone_from_a_place(text, zone):
    from app import places
    assert places.zone(text) == zone


def test_trip_takes_its_time_zone_from_the_destination(web, user):
    make = lambda **kw: web.post("/api/trips", json={"title": "T"} | kw).json()["id"]
    tz = lambda t: web.get(f"/api/trips/{t}").json()["timezone"]
    t = make(destination="Osaka")
    assert tz(t) == "Asia/Tokyo" and web.get(f"/api/trips/{t}").json()["airports"] == "KIX"
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "London", "timezone": "Asia/Tokyo"})
    assert tz(t) == "Europe/London"  # it was only ever a guess, so it follows the destination
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "London", "timezone": "Paris"})
    assert tz(t) == "Europe/Paris"  # chosen by hand, so it stays
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "Leeds", "timezone": "Europe/Paris"})
    assert tz(t) == "Europe/Paris"
    t = make(destination="Atlantis")
    web.post(f"/api/trips/{t}/items", json={"title": "x", "day": "2026-08-01", "start_time": "09:00"})
    assert any("no time zone" in c["text"] for c in web.get(f"/api/trips/{t}").json()["checks"])
    assert web.post("/api/trips", json={"title": "T", "timezone": "nowhere"}).status_code == 422
