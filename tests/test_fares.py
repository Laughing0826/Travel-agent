import asyncio
from datetime import timedelta

import pytest

from app import ai, config, db, flights, monitor
from app.models import WatchIn
from helpers import make_watch


GOOGLE = {
    "best_flights": [{"price": 2400, "total_duration": 260, "flights": [
        {"airline": "Cathay Pacific", "departure_airport": {"id": "HKG", "time": "2027-03-01 09:00"}}]}],
    "other_flights": [{"price": 1980, "total_duration": 400, "flights": [
        {"airline": "HK Express", "departure_airport": {"time": "x"}}, {"airline": "HK Express"}]}, {"flights": []}],
    "price_insights": {"price_level": "low", "typical_price_range": [2100, 3300], "price_history": [[1790000000, 2500]]},
    "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"}}


def test_google_fares_use_the_hong_kong_edition(user):
    p = flights.params_for(db.one("SELECT * FROM watches WHERE id=?", make_watch(user, max_stops=0)))
    assert (p["gl"], p["currency"], p["type"], p["stops"], p["departure_id"]) == ("hk", "HKD", 1, 1, "HKG")
    q = flights.parse_google(GOOGLE)
    assert (q.price, q.airline, q.stops, q.level, q.typical_low) == (1980, "HK Express", 1, "low", 2100)
    with pytest.raises(flights.NoFares):
        flights.parse_google({"error": "Google Flights hasn't returned any results for this query."})


def test_network_errors_never_show_the_key(user, monkeypatch):
    import httpx
    monkeypatch.setattr(config, "SERPAPI_KEY", "TOPSECRET")

    async def boom(self, url, **kw):
        raise httpx.ConnectError(f"failed {url}?{kw['params']}")
    monkeypatch.setattr(httpx.AsyncClient, "get", boom)
    w = make_watch(user)
    asyncio.run(monitor.check(w))
    saved = db.one("SELECT last_error FROM watches WHERE id=?", w)["last_error"]
    assert saved and "TOPSECRET" not in saved


def base(**kw):
    return {"currency": "HKD", "target_price": None, "paid_price": None, "last_alert_price": None} | kw


@pytest.mark.parametrize("watch,earlier,price,level,last,expected", [
    (base(target_price=2000), [], 1900, None, None, "target"),
    (base(target_price=2000), [2500], 1990, None, None, "target"),
    (base(target_price=2000, last_alert_price=1900), [1900], 1890, None, None, None),   # already told
    (base(target_price=2000, last_alert_price=1900), [2300], 1950, None, None, "target"),  # rose, then fell again
    (base(), [2500, 2400], 2000, None, None, None),                                      # too few checks
    (base(), [2500, 2400, 2450], 2300, None, None, "new_low"),
    (base(), [2500, 2400, 2450], 2390, None, None, None),                                # 0.4% isn't news
    (base(), [2500], 2450, "low", "typical", "good_price"),
    (base(), [2000], 2400, None, None, "rising"),
    (base(paid_price=3000), [3000], 2700, "low", "high", "below_paid"),
    (base(paid_price=3000), [2000], 2950, None, None, None),
])
def test_alert_rules(watch, earlier, price, level, last, expected):
    hit = monitor.decide(watch, earlier, flights.Quote(price=price, source="t", level=level), last)
    assert (hit[0] if hit else None) == expected


def test_check_logs_prices_and_alerts_once(user):
    w = make_watch(user, target_price=999999)
    asyncio.run(monitor.check(w))
    asyncio.run(monitor.check(w))
    alerts = db.rows("SELECT * FROM alerts")
    assert len(alerts) == 1 and alerts[0]["title"].startswith("[Simulated]")
    assert monitor.view(monitor.owned_watch(user, w))["stats"]["simulated"]


def test_monthly_limit_stops_lookups(user, monkeypatch):
    assert [flights.take_quota("fares", 2) for _ in range(3)] == [True, True, False]
    monkeypatch.setattr(config, "SERPAPI_KEY", "k")
    monkeypatch.setattr(config, "MONTHLY_SEARCH_LIMIT", 100)
    for _ in range(5):
        make_watch(user)
    assert monitor.check_interval() > timedelta(hours=40)


def deal(url, **kw):
    return ai.FoundDeal(**{"title": "Sale", "url": url, "price_per_adult": 1500, "currency": "HKD",
                           "trip_type": "return", "dates_match": "yes", "travel_period": None, "book_by": None} | kw)


def test_scan_keeps_only_real_results_from_hk_sites():
    good = "https://www.hkexpress.com/zh-hk/sale"
    scan = ai.Scan(note="", deals=[
        deal(good), deal("https://hk.trip.com/made-up"), deal("https://evil.com/hkexpress.com"),
        deal("https://nothkexpress.com/x"), deal(good, book_by="2020-01-01")])
    seen = {good, "https://evil.com/hkexpress.com", "https://nothkexpress.com/x"}
    assert [d["url"] for d in ai.grounded(scan, seen)] == [good]


def test_deal_alerts_once_and_only_when_it_beats_the_goal(user, monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    found = ai.grounded(ai.Scan(note="ok", deals=[deal("https://hk.trip.com/a")]), {"https://hk.trip.com/a"})

    async def fake(_):
        return found, "One offer."
    monkeypatch.setattr(ai, "scan_sites", fake)
    w = make_watch(user, target_price=3000, adults=2)
    asyncio.run(monitor.scan(w))
    asyncio.run(monitor.scan(w))
    assert [a["kind"] for a in db.rows("SELECT kind FROM alerts")] == ["hk_deal"]
    watch = monitor.owned_watch(user, w)
    assert not monitor.deal_beats(watch | {"target_price": 2900}, found[0], None)      # 2 x 1500 is over
    assert not monitor.deal_beats(watch, found[0] | {"trip_type": "one_way"}, None)
    assert not monitor.deal_beats(watch, found[0] | {"dates_match": "no"}, None)
    assert not monitor.deal_beats(watch, found[0] | {"currency": "TWD"}, None)


def test_links_open_hong_kong_sites(user):
    for link in flights.site_links(monitor.owned_watch(user, make_watch(user)))[1:]:
        assert ai.on_hk_site(link["url"])


def test_fare_watch_accepts_city_names():
    w = lambda d: WatchIn(origin="香港", destination=d, depart_date="2027-01-01")
    assert (w("Osaka").origin, w("Osaka").destination, w("東京、kix").destination) == ("HKG", "KIX", "NRT,HND,KIX")
    with pytest.raises(ValueError):
        w("Atlantis")
