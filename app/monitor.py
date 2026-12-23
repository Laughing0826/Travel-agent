"""The fare monitor: checks live fares, scans Hong Kong sites and decides what's worth an alert."""
import asyncio
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median

from . import ai, config, db, flights, google, i18n, trips
from .i18n import tr
from .models import WatchChange, WatchIn

log = logging.getLogger(__name__)
_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def speak_for(user_id: int) -> None:
    """Write what follows in this user's language, also when no request is running."""
    i18n.use(db.one("SELECT lang FROM users WHERE id=?", user_id)["lang"])


def owned_watch(user_id: int, watch_id: int) -> dict:
    w = db.one("SELECT * FROM watches WHERE id=? AND user_id=?", watch_id, user_id)
    if not w:
        raise trips.NotFound(tr("That fare watch doesn't exist."))
    return w


def create_watch(user_id: int, data: WatchIn) -> int:
    if data.trip_id is not None:
        trips.owned_trip(user_id, data.trip_id)
    if data.depart_date < trips.today().isoformat():
        raise ValueError(tr("The departure date has passed."))
    values = data.model_dump()
    values["currency"] = values["currency"] or config.CURRENCY
    return db.insert("watches", user_id=user_id, created_at=db.now(), next_check=db.now(),
                     next_scan=db.now(), **values)


def change_watch(user_id: int, watch_id: int, data: WatchChange) -> None:
    owned_watch(user_id, watch_id)
    values = data.model_dump(exclude_unset=True)
    if values.get("trip_id") is not None:
        trips.owned_trip(user_id, values["trip_id"])
    if values.get("active", True) is None:
        del values["active"]
    if "target_price" in values or "paid_price" in values:
        values["last_alert_price"] = None  # a new goal may alert again
    db.update("watches", watch_id, **values)


def price_log(watch_id: int) -> list[dict]:
    return db.rows("SELECT * FROM prices WHERE watch_id=? ORDER BY checked_at, id", watch_id)


def stats(watch: dict, prices: list[dict]) -> dict | None:
    """The plain-arithmetic view of a fare. The AI adds to this; it never replaces it."""
    if not prices:
        return None
    last, values = prices[-1], [p["price"] for p in prices]
    days = (date.fromisoformat(watch["depart_date"]) - trips.today()).days
    low, high, mid = min(values), max(values), median(values)
    now, reasons = last["price"], []
    if watch["paid_price"]:
        gap = watch["paid_price"] - now
        verdict = "either"
        amount = f"{watch['currency']} {abs(gap):,.0f}"
        reasons.append(tr("Now {amount} below what you paid.", amount=amount) if gap > 0
                       else tr("Now {amount} above what you paid.", amount=amount))
    elif watch["target_price"] and now <= watch["target_price"]:
        verdict = "book"
        reasons.append(tr("At or below your target."))
    elif last["level"] == "low" or (last["typical_low"] and now <= last["typical_low"]):
        verdict = "book"
        reasons.append(tr("Below the usual range for this route."))
    elif len(values) >= 8 and high > low * 1.05 and now <= low * 1.02:
        verdict = "book"
        reasons.append(tr("Within 2% of the lowest fare on record."))
    elif 0 <= days <= 21:
        verdict = "book"
        reasons.append(tr("Three weeks or less to go, when fares more often rise than fall."))
    elif last["level"] == "high" and days > 45:
        verdict = "wait"
        reasons.append(tr("Above the usual range, with time to wait."))
    else:
        verdict = "either"
        reasons.append(tr("Around its usual price."))
    return {"current": now, "low": low, "high": high, "median": mid, "checks": len(values),
            "days_left": days, "verdict": verdict, "reasons": reasons,
            "simulated": last["source"] == "simulated"}


def view(watch: dict, *, full: bool = False) -> dict:
    prices = price_log(watch["id"])
    out = {k: v for k, v in watch.items() if k not in ("user_id", "last_alert_price")}
    out["latest"] = prices[-1] if prices else None
    out["stats"] = stats(watch, prices)
    out["points"] = [[p["checked_at"], p["price"]] for p in prices]
    out["links"] = flights.site_links(watch)
    if full:
        out["deals"] = db.rows("SELECT * FROM deals WHERE watch_id=? ORDER BY price IS NULL, price", watch["id"])
    return out


def list_watches(user_id: int) -> list[dict]:
    return [view(w, full=True) for w in db.rows(
        "SELECT * FROM watches WHERE user_id=? ORDER BY active DESC, depart_date", user_id)]


# ---------- alert rules ----------

def decide(watch: dict, earlier: list[float], quote: flights.Quote, last_level: str | None) -> tuple[str, str] | None:
    """At most one alert per check, the most useful one. Returns (kind, sentence)."""
    price, cur, target = quote.price, watch["currency"], watch["target_price"]
    told = watch["last_alert_price"]
    clearly_lower = told is None or price <= told * 0.97

    if watch["paid_price"]:
        saved = watch["paid_price"] - price
        if saved >= watch["paid_price"] * 0.05 and clearly_lower:
            return "below_paid", tr("The fare is {amount} less than you paid. Check your ticket's change and "
                                    "refund rules before you rebook.", amount=f"{cur} {saved:,.0f}")
        return None
    previous = earlier[-1] if earlier else None
    if target and price <= target and (previous is None or previous > target or clearly_lower):
        return "target", tr("The fare has reached your target of {amount}.", amount=f"{cur} {target:,.0f}")
    if len(earlier) >= 3 and price <= min(earlier) * 0.97 and clearly_lower:
        return "new_low", tr("This is the lowest fare on record, down from {amount}.",
                             amount=f"{cur} {min(earlier):,.0f}")
    if quote.level == "low" and last_level in ("typical", "high"):
        return "good_price", tr("The fare has dropped below the usual range for this route.")
    if previous and price >= previous * 1.15:
        return "rising", tr("The fare rose {percent} since the last check, from {amount}.",
                            percent=f"{price / previous - 1:.0%}", amount=f"{cur} {previous:,.0f}")
    return None


async def raise_alert(user_id: int, kind: str, title: str, body: str, *,
                      watch_id: int | None = None, trip_id: int | None = None) -> None:
    alert_id = db.insert("alerts", user_id=user_id, watch_id=watch_id, trip_id=trip_id, kind=kind,
                         title=title, body=body, created_at=db.now())
    user = db.one("SELECT * FROM users WHERE id=?", user_id)
    if google.features(user)["email_alerts"]:
        try:
            await google.send_to_self(user_id, title, f"{body}\n\n" + tr("Open the app: {url}", url=config.BASE_URL))
            db.update("alerts", alert_id, emailed=1)
        except google.GoogleError as e:
            log.warning("Alert %s wasn't emailed: %s", alert_id, e)


def route(watch: dict) -> str:
    return tr("{o} to {d}, {day}", o=watch["origin"], d=watch["destination"], day=watch["depart_date"])


def facts(watch: dict) -> str:
    prices = price_log(watch["id"])
    s = stats(watch, prices)
    last = prices[-1]
    lines = [
        f"Route: {route(watch)}, return {watch['return_date'] or 'none (one way)'}",
        f"Adults: {watch['adults']}, cabin: {watch['cabin']}. All prices are the {watch['currency']} total for all adults.",
        f"Current: {s['current']:,.0f} ({last['airline'] or 'airline unknown'}, stops: {last['stops']})",
        f"Google's rating: {last['level'] or 'none'}, typical range {last['typical_low']} to {last['typical_high']}",
        f"On record: low {s['low']:,.0f}, median {s['median']:,.0f}, high {s['high']:,.0f} over {s['checks']} points",
        "Recent: " + ", ".join(f"{p['checked_at'][:10]} {p['price']:,.0f}" for p in prices[-20:]),
        f"Days until departure: {s['days_left']}. Today: {trips.today()}",
        f"Target: {watch['target_price'] or 'none'}. Already paid: {watch['paid_price'] or 'not booked'}",
    ]
    if s["simulated"]:
        lines.append("These prices are SIMULATED demo data, not real fares.")
    for d in db.rows("SELECT * FROM deals WHERE watch_id=? LIMIT 8", watch["id"]):
        lines.append(f"Offer on {d['site']}: {d['title']}; {d['currency']} {d['price']} per adult, {d['trip_type']}, "
                     f"covers these dates: {d['dates_match']}")
    if watch["trip_id"]:
        trip = db.one("SELECT * FROM trips WHERE id=?", watch["trip_id"])
        lines.append(f"Trip: {trip['title']}, {trip['start_date']} to {trip['end_date']}, "
                     f"budget {trip['currency']} {trip['budget'] or 'not set'}")
    return "\n".join(lines)


# ---------- checking ----------

def check_interval() -> timedelta:
    """Slow down as watches are added, so a month's lookups last the month."""
    active = db.one("SELECT COUNT(*) AS n FROM watches WHERE active=1")["n"]
    hours = config.CHECK_HOURS
    if flights.source() == "google_flights" and config.MONTHLY_SEARCH_LIMIT:
        hours = max(hours, active * 31 * 24 / (config.MONTHLY_SEARCH_LIMIT * 0.9))
    return timedelta(hours=hours)


def _later(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat(timespec="seconds")


async def check(watch_id: int) -> None:
    """Look up one fare, log it and alert if it matters. Problems are saved on the watch."""
    async with _locks[watch_id]:
        watch = db.one("SELECT * FROM watches WHERE id=?", watch_id)
        if not watch:
            return
        speak_for(watch["user_id"])
        prices = price_log(watch_id)
        own = [p for p in prices if not p["source"].endswith("_history")]
        db.update("watches", watch_id, next_check=_later(check_interval()))
        try:
            quote = await flights.fetch(watch, len(own))
        except flights.FareError as e:
            db.update("watches", watch_id, last_error=str(e), last_checked=db.now())
            return
        if not prices:
            for when, price in quote.history:
                db.insert("prices", watch_id=watch_id, checked_at=when, price=price,
                          source=f"{quote.source}_history")
        # Google's history can hold a different itinerary mix, so alerts compare only this app's own checks.
        hit = decide(watch, [p["price"] for p in own], quote, own[-1]["level"] if own else None)
        db.insert("prices", watch_id=watch_id, checked_at=db.now(), price=quote.price, airline=quote.airline,
                  stops=quote.stops, duration_min=quote.duration_min, departs=quote.departs, level=quote.level,
                  typical_low=quote.typical_low, typical_high=quote.typical_high, source=quote.source, url=quote.url)
        db.update("watches", watch_id, last_error=None, last_checked=db.now())
        if not hit:
            return
        kind, sentence = hit
        if kind != "rising":
            db.update("watches", watch_id, last_alert_price=quote.price)
        body = sentence
        if ai.enabled():
            try:
                advice = await ai.advise(facts(db.one("SELECT * FROM watches WHERE id=?", watch_id)))
                body += f"\n\n{advice.summary}"
            except ai.AIError as e:
                log.warning("No AI note on the alert: %s", e)
        tag = tr("[Simulated] ") if quote.source == "simulated" else ""
        await raise_alert(watch["user_id"], kind, f"{tag}{watch['currency']} {quote.price:,.0f}: {route(watch)}",
                          body, watch_id=watch_id)


def deal_beats(watch: dict, deal: dict, live: float | None) -> bool:
    """An offer is worth an alert only when it's the same kind of trip and clearly a good price."""
    if deal["price"] is None or deal["currency"] != watch["currency"] or deal["dates_match"] == "no":
        return False
    if deal["trip_type"] != ("return" if watch["return_date"] else "one_way"):
        return False
    total = deal["price"] * watch["adults"]
    if watch["paid_price"]:
        return False
    return bool((watch["target_price"] and total <= watch["target_price"]) or (live and total <= live * 0.9))


async def scan(watch_id: int) -> None:
    """Ask Claude to look through Hong Kong travel sites for offers on this route."""
    async with _locks[watch_id]:
        watch = db.one("SELECT * FROM watches WHERE id=?", watch_id)
        if not watch:
            return
        speak_for(watch["user_id"])
        db.update("watches", watch_id, next_scan=_later(timedelta(hours=config.SCAN_HOURS)))
        if not ai.enabled():
            db.update("watches", watch_id, scan_note=tr("Add ANTHROPIC_API_KEY to scan Hong Kong sites."))
            return
        if not flights.take_quota("scans", config.MONTHLY_SCAN_LIMIT):
            db.update("watches", watch_id,
                      scan_note=tr("This month's limit of {n} site scans is used up.", n=config.MONTHLY_SCAN_LIMIT))
            return
        try:
            deals, note = await ai.scan_sites(watch)
        except ai.AIError as e:
            db.update("watches", watch_id, scan_note=str(e))
            return
        db.run("DELETE FROM deals WHERE watch_id=?", watch_id)
        for d in deals:
            db.insert("deals", watch_id=watch_id, found_at=db.now(), **d)
        db.update("watches", watch_id, last_scan=db.now(), scan_note=note[:500])
        prices = price_log(watch_id)
        live = prices[-1]["price"] if prices and prices[-1]["source"] != "simulated" else None
        for d in deals:
            if not deal_beats(watch, d, live):
                continue
            told = db.one("SELECT price FROM deal_alerts WHERE watch_id=? AND url=?", watch_id, d["url"])
            if told and d["price"] > told["price"] * 0.97:
                continue
            db.run("INSERT INTO deal_alerts VALUES(?,?,?) ON CONFLICT(watch_id,url) DO UPDATE SET price=excluded.price",
                   watch_id, d["url"], d["price"])
            fit = [] if d["dates_match"] == "yes" else [tr("The page doesn't say whether your dates are included.")]
            await raise_alert(
                watch["user_id"], "hk_deal", tr("{price} on {site}: {route}", site=d["site"], route=route(watch),
                                                price=f"{d['currency']} {d['price']:,.0f}"),
                "\n".join([d["title"], d["url"], tr("Price is per adult."), *fit,
                           tr("Confirm the price and conditions on the site.")]),
                watch_id=watch_id)
            break  # one per scan; the rest are listed in the app


async def remind() -> None:
    """Send a reminder about two weeks and three days before each trip, listing what is still open."""
    today = trips.today()
    for trip in db.rows("SELECT * FROM trips WHERE start_date BETWEEN ? AND ?",
                        today.isoformat(), (today + timedelta(days=14)).isoformat()):
        left = (date.fromisoformat(trip["start_date"]) - today).days
        speak_for(trip["user_id"])
        kind = "trip_3" if left <= 3 else "trip_14"
        if db.one("SELECT 1 AS x FROM alerts WHERE trip_id=? AND kind=?", trip["id"], kind):
            continue
        issues = [c["text"] for c in trips.checks(trip, trips.trip_items(trip["id"])) if c["level"] == "warning"]
        todo = [c["text"] for c in db.rows("SELECT text FROM checklist WHERE trip_id=? AND done=0", trip["id"])]
        body = "\n".join([tr("To fix:")] + [f"- {x}" for x in issues] if issues else [])
        body += "\n".join([("\n\n" if body else "") + tr("Still on your checklist:")]
                          + [f"- {x}" for x in todo]) if todo else ""
        title = ("{title} starts today" if left == 0 else "{title} starts tomorrow" if left == 1
                 else "{title} starts in {n} days")
        await raise_alert(trip["user_id"], kind, tr(title, title=trip["title"], n=left),
                          body or tr("Everything is ticked off. Have a good trip."), trip_id=trip["id"])


async def tick() -> None:
    db.run("UPDATE watches SET active=0 WHERE active=1 AND depart_date<?", trips.today().isoformat())
    if flights.source():
        for w in db.rows("SELECT id FROM watches WHERE active=1 AND next_check<=? ORDER BY next_check", db.now()):
            await check(w["id"])
    if ai.enabled():
        for w in db.rows("SELECT id FROM watches WHERE active=1 AND paid_price IS NULL AND next_scan<=? "
                         "ORDER BY next_scan", db.now()):
            await scan(w["id"])
    await remind()


async def run_forever() -> None:
    while True:
        try:
            await tick()
        except Exception:
            log.exception("The monitor hit a problem and will try again")
        await asyncio.sleep(60)
